# { "Depends": "py-genlayer:1jb45aa8ynh2a9c9xn3b7qqh8sm5q93hwfp7jqmwsfhh8jpz09h6" }
from genlayer import *
import json
import typing
from datetime import datetime


class SLAClaim(gl.Contract):
    """
    SLA / warranty claim contract.

    A service provider escrows a penalty amount up front. If the client
    believes the provider breached the agreed SLA (e.g. an uptime or
    response-time guarantee), the client files a claim citing a live,
    verifiable source (a status page, monitoring dashboard, or incident
    log URL). The provider gets a response window to submit a counter
    source. The contract then fetches the cited source(s) directly and
    has validators reach consensus, via GenLayer's Equivalence Principle,
    on whether the fetched content actually shows a breach — claims are
    never taken on the claimant's word alone. The escrowed penalty is
    paid to the client on a confirmed breach, or refunded to the
    provider if the claim is rejected.
    """

    provider: str
    client: str
    sla_terms: str
    penalty_amount: u256
    deposited_amount: u256
    status: str  # "pending_funds" | "active" | "claimed" | "resolved" | "cancelled"

    claim_description: str
    claim_source_url: str
    provider_response: str
    provider_response_url: str

    response_deadline_hours: u256
    claim_filed_at: str  # ISO timestamp, set when claim is filed

    verdict: str          # "breach" | "no_breach" | ""
    verdict_reason: str

    def __init__(self, provider: str, client: str, sla_terms: str,
                 penalty_amount: u256, response_deadline_hours: u256 = u256(48)):
        self.provider = provider
        self.client = client
        self.sla_terms = sla_terms
        self.penalty_amount = penalty_amount
        self.deposited_amount = 0
        self.status = "pending_funds"

        self.claim_description = ""
        self.claim_source_url = ""
        self.provider_response = ""
        self.provider_response_url = ""

        self.response_deadline_hours = response_deadline_hours
        self.claim_filed_at = ""

        self.verdict = ""
        self.verdict_reason = ""

    @gl.public.write.payable
    def fund_penalty(self) -> None:
        assert self.status == "pending_funds", "Contract is not accepting a penalty deposit"
        assert str(gl.message.sender_address) == self.provider, "Only the provider can fund the penalty"
        assert gl.message.value >= self.penalty_amount, "Deposit is less than the agreed penalty"
        self.deposited_amount = gl.message.value
        self.status = "active"

    def _now_iso(self) -> str:
        def get_now() -> str:
            page = gl.get_webpage("https://worldtimeapi.org/api/timezone/Etc/UTC", mode="text")
            return json.loads(page)["utc_datetime"]

        return gl.eq_principle.strict_eq(get_now)

    @gl.public.write
    def file_claim(self, description: str, source_url: str) -> None:
        assert self.status == "active", "No active agreement to file a claim against"
        assert str(gl.message.sender_address) == self.client, "Only the client can file a claim"
        assert source_url, "A verifiable source URL is required to file a claim"

        self.claim_description = description
        self.claim_source_url = source_url
        self.claim_filed_at = self._now_iso()
        self.status = "claimed"

    @gl.public.write
    def submit_provider_response(self, response: str, response_url: str = "") -> None:
        assert self.status == "claimed", "No open claim to respond to"
        assert str(gl.message.sender_address) == self.provider, "Only the provider can respond to a claim"
        self.provider_response = response
        self.provider_response_url = response_url

    @gl.public.write
    def resolve_claim(self) -> typing.Any:
        assert self.status == "claimed", "No open claim to resolve"

        has_provider_response = bool(self.provider_response)

        if not has_provider_response:
            claim_start = self.claim_filed_at
            window_hours = self.response_deadline_hours

            def check_deadline() -> str:
                page = gl.get_webpage("https://worldtimeapi.org/api/timezone/Etc/UTC", mode="text")
                now = datetime.fromisoformat(json.loads(page)["utc_datetime"].replace("Z", "+00:00"))
                start = datetime.fromisoformat(claim_start.replace("Z", "+00:00"))
                elapsed_hours = (now - start).total_seconds() / 3600
                return json.dumps({"deadline_passed": elapsed_hours >= window_hours})

            deadline_passed = json.loads(gl.eq_principle.strict_eq(check_deadline))["deadline_passed"]
            assert deadline_passed, (
                "The provider must respond, or the response deadline must "
                "pass, before this claim can be resolved"
            )

        sla_terms = self.sla_terms
        claim_description = self.claim_description
        claim_source_url = self.claim_source_url
        provider_response = self.provider_response or "(no response submitted)"
        provider_response_url = self.provider_response_url

        def get_verdict() -> str:
            # Anchor the claim: fetch the actual cited sources instead of
            # trusting either party's description of what they show.
            claim_source_content = "(no source URL provided)"
            if claim_source_url:
                try:
                    claim_source_content = gl.get_webpage(claim_source_url, mode="text")[:3000]
                except Exception:
                    claim_source_content = "(source URL could not be retrieved)"

            provider_source_content = "(no source URL provided)"
            if provider_response_url:
                try:
                    provider_source_content = gl.get_webpage(provider_response_url, mode="text")[:3000]
                except Exception:
                    provider_source_content = "(source URL could not be retrieved)"

            prompt = f"""
You are an impartial arbitrator evaluating an SLA (service level
agreement) breach claim. Base your decision only on the agreed SLA
terms and the actual fetched source content below — not on either
party's unverified description of what a source shows.

AGREED SLA TERMS:
{sla_terms}

CLIENT'S CLAIM:
{claim_description}
CLIENT'S CITED SOURCE CONTENT (fetched from their URL):
{claim_source_content}

PROVIDER'S RESPONSE:
{provider_response}
PROVIDER'S CITED SOURCE CONTENT (fetched from their URL, if any):
{provider_source_content}

Decide whether the fetched source content actually demonstrates a
breach of the agreed SLA terms. The "verdict" field MUST be exactly
the string "breach" or exactly the string "no_breach" — no other value
is valid. Respond ONLY with compact JSON in this exact shape, no extra
text:
{{"verdict": "breach" or "no_breach", "reason": "one sentence explanation citing the specific source evidence"}}
"""
            result = gl.exec_prompt(prompt)
            result = result.replace("```json", "").replace("```", "").strip()
            parsed = json.loads(result)
            assert parsed.get("verdict") in ("breach", "no_breach"), "Invalid verdict value from arbitrator"
            return json.dumps(parsed, sort_keys=True)

        raw = gl.eq_principle.strict_eq(get_verdict)
        parsed = json.loads(raw)

        # Explicit, deterministic validation before any payout.
        assert parsed["verdict"] in ("breach", "no_breach"), "Resolution produced an invalid verdict"

        self.verdict = parsed["verdict"]
        self.verdict_reason = parsed["reason"]

        payout_amount = self.deposited_amount
        payout_to = self.client if self.verdict == "breach" else self.provider

        self.deposited_amount = 0
        self.status = "resolved"

        gl.evm.emit_transfer(Address(payout_to), payout_amount)

        return parsed

    @gl.public.write
    def cancel_before_claim(self) -> None:
        """Lets the provider reclaim the penalty if no claim is ever filed."""
        assert self.status == "active", "Can only cancel an active, unclaimed agreement"
        assert str(gl.message.sender_address) == self.provider, "Only the provider can cancel"

        refund_amount = self.deposited_amount
        self.deposited_amount = 0
        self.status = "cancelled"

        gl.evm.emit_transfer(Address(self.provider), refund_amount)

    @gl.public.view
    def get_state(self) -> dict:
        return {
            "provider": self.provider,
            "client": self.client,
            "sla_terms": self.sla_terms,
            "penalty_amount": self.penalty_amount,
            "deposited_amount": self.deposited_amount,
            "status": self.status,
            "claim_description": self.claim_description,
            "claim_source_url": self.claim_source_url,
            "provider_response": self.provider_response,
            "provider_response_url": self.provider_response_url,
            "response_deadline_hours": self.response_deadline_hours,
            "claim_filed_at": self.claim_filed_at,
            "verdict": self.verdict,
            "verdict_reason": self.verdict_reason,
        }## Running tests

pip install genlayer-test
gltest --network localnet tests/test_sla_claim.py
