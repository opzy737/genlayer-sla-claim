"""
Reproducible validation for SLAClaim.

Requires the GenLayer testing suite:
    pip install genlayer-test

Run against a local GenVM simulator (starts automatically) with:
    gltest --network localnet tests/test_sla_claim.py

This test proves the full lifecycle loads and executes under the
declared SDK version: funding, filing a claim, submitting a provider
response, and resolving with a real payout transfer.
"""

from pathlib import Path
from gltest import get_contract_factory
from gltest.assertions import tx_execution_succeeded

CONTRACTS_DIR = Path(__file__).parent.parent / "contracts"


def deploy_contract():
    factory = get_contract_factory(
        contract_file_path=CONTRACTS_DIR / "sla_claim.py"
    )
    return factory.deploy(
        args=[
            "0xProviderAddressPlaceholder000000000001",
            "0xClientAddressPlaceholder0000000000001",
            "99.9% uptime guaranteed, measured monthly",
            1000,   # penalty_amount
            48,     # response_deadline_hours
        ]
    )


def test_full_claim_lifecycle_loads_under_sdk():
    contract = deploy_contract()

    state = contract.get_state(args=[]).call()
    assert state["status"] == "pending_funds"
    assert state["penalty_amount"] == 1000

    fund_tx = contract.fund_penalty(args=[], value=1000).transact()
    assert tx_execution_succeeded(fund_tx)

    state = contract.get_state(args=[]).call()
    assert state["status"] == "active"
    assert state["deposited_amount"] == 1000

    claim_tx = contract.file_claim(
        args=["Uptime dropped below the agreed threshold",
              "https://status.example.com/incidents/latest"]
    ).transact()
    assert tx_execution_succeeded(claim_tx)

    state = contract.get_state(args=[]).call()
    assert state["status"] == "claimed"

    response_tx = contract.submit_provider_response(
        args=["Incident was a scheduled maintenance window, not a breach",
              "https://status.example.com/maintenance-log"]
    ).transact()
    assert tx_execution_succeeded(response_tx)

    resolve_tx = contract.resolve_claim(args=[]).transact()
    assert tx_execution_succeeded(resolve_tx)

    state = contract.get_state(args=[]).call()
    assert state["status"] == "resolved"
    assert state["verdict"] in ("breach", "no_breach")
    assert state["deposited_amount"] == 0
