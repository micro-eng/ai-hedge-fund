"""Harsh critic unit tests."""

from src.factory.config import FactoryConfig
from src.factory.critic import critique_stage
from src.factory.playbook import harvest_playbook


def test_plumbing_pass_is_accepted_with_dissent():
    review = critique_stage(
        stage_id="S0",
        stage_result={"status": "pass"},
        config=FactoryConfig(),
        evidence={},
    )
    assert review["verdict"] == "accept"
    assert any("not a compliment" in line.lower() or "PASS is not" in line for line in review["dissent"])
    assert len(review["forced_reasoning"]) >= 3


def test_s4_pass_without_alternatives_is_rejected():
    review = critique_stage(
        stage_id="S4",
        stage_result={"status": "pass"},
        config=FactoryConfig(),
        evidence={"research": {"equity_curve": [1, 2], "trading_days": 252}},
    )
    assert review["verdict"] == "reject"
    assert any("single story" in line.lower() or "deflated" in line.lower() for line in review["reasons"])


def test_s4_pass_with_competing_tests_can_be_accepted():
    evidence = {
        "alternatives": [
            {"id": "deflated_sharpe", "claim": "Sharpe is selected.", "test": "Report DSR."},
            {"id": "cost_fantasy", "claim": "Costs too low.", "test": "2x costs."},
            {"id": "benchmark_contamination", "claim": "It is beta.", "test": "Residualize SPY."},
        ],
        "research": {
            "deflated_sharpe": 0.2,
            "n_trials": 12,
            "cost_stress_multiple": 2.0,
            "spy_beta_residualized": True,
        },
    }
    review = critique_stage(
        stage_id="S4",
        stage_result={"status": "pass"},
        config=FactoryConfig(),
        evidence=evidence,
    )
    assert review["verdict"] == "accept"


def test_blocked_stage_gets_forced_alternatives_not_a_fake_pass():
    review = critique_stage(
        stage_id="S4",
        stage_result={"status": "blocked"},
        config=FactoryConfig(),
        evidence={},
    )
    assert review["verdict"] == "accept"
    assert any("honest output" in line.lower() for line in review["dissent"])
    assert len(review["alternatives"]) >= 3


def test_offline_harvest_uses_seed_library():
    harvest = harvest_playbook(stage_id="S4", halt_reason="no evidence", online=False)
    assert harvest["online"] is False
    assert harvest["entries"]
    assert any("Sharpe" in (item.get("title") or "") for item in harvest["entries"])
