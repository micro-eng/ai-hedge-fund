"""Factory graph: stages halt; they do not invent a passing alpha claim."""

from src.factory.config import FactoryConfig
from src.factory.graph import run_factory
from src.factory.run import main


def _stage_map(report):
    return {row["stage_id"]: row for row in report["stages"]}


def test_default_run_passes_plumbing_and_blocks_on_missing_research():
    state = run_factory(FactoryConfig())
    report = state["report"]
    stages = _stage_map(report)
    assert stages["S0"]["status"] == "pass"
    assert stages["S1"]["status"] == "pass"
    assert stages["S2"]["status"] == "pass"
    assert stages["S3"]["status"] == "pass"
    assert stages["S4"]["status"] == "blocked"
    assert report["halted"] is True
    assert report["final_stage"] == "S4"
    assert "S5" not in stages
    assert report.get("critic")
    assert report.get("playbook")
    assert any("CRITIC" == row["stage_id"] or row["stage_id"] == "RESEARCH" for row in report["stages"])


def test_live_trading_is_killed_at_charter():
    state = run_factory(FactoryConfig(live_trading=True))
    report = state["report"]
    stages = _stage_map(report)
    assert stages["S0"]["status"] == "kill"
    assert "S1" not in stages
    assert report["halted"] is True


def test_llm_portfolio_mode_fails_charter():
    state = run_factory(FactoryConfig(portfolio_mode="llm"))
    assert state["report"]["stages"][0]["status"] == "fail"


def test_same_bar_fills_fail_charter():
    state = run_factory(FactoryConfig(fill_model="same_bar_close"))
    assert state["report"]["stages"][0]["status"] == "fail"


def test_research_evidence_can_fail_s4_without_opening_later_stages():
    evidence = {
        "research": {
            "equity_curve": [100_000.0, 90_000.0],
            "daily_returns": [-0.02] * 252,
            "benchmark_returns": [0.0005] * 252,
            "trading_days": 252,
            "shorts_used": False,
        }
    }
    state = run_factory(FactoryConfig(), evidence=evidence)
    report = state["report"]
    assert report["final_stage"] == "S4"
    assert report["final_status"] == "fail"
    assert "S5" not in _stage_map(report)


def test_passing_s4_still_blocks_without_walk_forward():
    equity = [100_000.0]
    returns = []
    bench = []
    value = 100_000.0
    for i in range(252):
        daily = 0.003 + 0.002 * ((i % 5) - 2) / 2.0
        value *= 1.0 + daily
        equity.append(value)
        returns.append(daily)
        bench.append(0.0002)
    evidence = {
        "research": {
            "equity_curve": equity,
            "daily_returns": returns,
            "benchmark_returns": bench,
            "trading_days": 252,
            "shorts_used": False,
            "deflated_sharpe": 0.4,
            "n_trials": 8,
            "cost_stress_multiple": 2.0,
            "spy_beta_residualized": True,
        },
        "alternatives": [
            {"id": "deflated_sharpe", "claim": "Sharpe is selected.", "test": "Report DSR."},
            {"id": "cost_fantasy", "claim": "Costs too low.", "test": "2x costs."},
            {"id": "benchmark_contamination", "claim": "It is beta.", "test": "Residualize SPY."},
        ],
    }
    state = run_factory(FactoryConfig(), evidence=evidence)
    report = state["report"]
    stages = _stage_map(report)
    assert stages["S4"]["status"] == "pass"
    assert stages["S5"]["status"] == "blocked"
    assert "S6" not in stages


def test_critic_rejects_pretty_s4_without_alternative_tests():
    equity = [100_000.0]
    returns = []
    bench = []
    value = 100_000.0
    for i in range(252):
        daily = 0.003 + 0.002 * ((i % 5) - 2) / 2.0
        value *= 1.0 + daily
        equity.append(value)
        returns.append(daily)
        bench.append(0.0002)
    evidence = {
        "research": {
            "equity_curve": equity,
            "daily_returns": returns,
            "benchmark_returns": bench,
            "trading_days": 252,
            "shorts_used": False,
        }
    }
    state = run_factory(FactoryConfig(), evidence=evidence)
    report = state["report"]
    assert report["final_stage"] == "S4"
    assert report["final_status"] == "fail"
    assert report["critic_verdict"] == "reject"
    assert "S5" not in _stage_map(report)


def test_cli_show_graph_prints_mermaid(capsys):
    assert main(["--show-graph"]) == 0
    captured = capsys.readouterr().out
    assert "flowchart TD" in captured
    assert "S4 Realistic simulation" in captured
    assert "Harsh critic" in captured
    assert "Idle research" in captured


def test_cli_default_exit_blocked():
    assert main(["--tickers", "AAPL", "--offline"]) == 2
