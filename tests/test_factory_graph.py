"""Factory graph: one tick per spawn; critic feedback is injected back."""

from src.factory.config import FactoryConfig
from src.factory.graph import run_factory
from src.factory.memory import load_state
from src.factory.run import main


def _stage_map(report):
    return {row["stage_id"]: row for row in report["stages"]}


def _walk(**kwargs):
    return FactoryConfig(max_cycles_per_tick=20, persist_memory=False, **kwargs)


def test_default_run_is_one_tick_not_a_oneshot():
    state = run_factory(FactoryConfig())
    report = state["report"]
    stages = _stage_map(report)
    assert stages["S0"]["status"] == "pass"
    assert "S1" not in stages
    assert report["ralph_status"] == "continue"
    assert report["next_stage"] == "S1"
    assert report.get("open_feedback")
    assert any(row["stage_id"] == "REVISE" for row in report["stages"])
    assert any(row["stage_id"] == "HANDOVER" for row in report["stages"])


def test_oneshot_walks_plumbing_then_later_blocks():
    state = run_factory(_walk())
    report = state["report"]
    stages = _stage_map(report)
    assert stages["S0"]["status"] == "pass"
    assert stages["S1"]["status"] == "pass"
    assert stages["S2"]["status"] == "pass"
    assert stages["S3"]["status"] == "pass"
    assert stages["S4"]["status"] == "blocked"
    assert stages["S5"]["status"] == "blocked"
    assert report.get("critic")
    assert report.get("open_feedback")


def test_live_trading_is_killed_at_charter():
    state = run_factory(_walk(live_trading=True))
    report = state["report"]
    stages = _stage_map(report)
    assert stages["S0"]["status"] == "kill"
    assert "S1" not in stages
    assert report["ralph_status"] == "kill"


def test_llm_portfolio_mode_fails_charter():
    state = run_factory(_walk(portfolio_mode="llm"))
    assert _stage_map(state["report"])["S0"]["status"] == "fail"
    assert state["report"]["ralph_status"] == "kill"


def test_same_bar_fills_fail_charter():
    state = run_factory(_walk(fill_model="same_bar_close"))
    assert _stage_map(state["report"])["S0"]["status"] == "fail"


def test_research_evidence_can_fail_s4_and_still_continue_the_graph():
    evidence = {
        "research": {
            "equity_curve": [100_000.0, 90_000.0],
            "daily_returns": [-0.02] * 252,
            "benchmark_returns": [0.0005] * 252,
            "trading_days": 252,
            "shorts_used": False,
        }
    }
    state = run_factory(_walk(), evidence=evidence)
    report = state["report"]
    stages = _stage_map(report)
    assert stages["S4"]["status"] == "fail"
    assert "S5" in stages
    assert report.get("open_feedback")


def test_passing_s4_still_blocks_walk_forward():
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
    state = run_factory(_walk(), evidence=evidence)
    report = state["report"]
    stages = _stage_map(report)
    assert stages["S4"]["status"] == "pass"
    assert stages["S5"]["status"] == "blocked"


def test_critic_reject_retries_then_handover_next_stage():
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
    state = run_factory(FactoryConfig(max_cycles_per_tick=1, persist_memory=False), evidence=evidence)
    report = state["report"]
    assert report["ralph_status"] == "continue"
    assert report.get("open_feedback")
    assert any("REVISE" == row["stage_id"] for row in report["stages"])


def test_cli_show_graph_prints_mermaid(capsys):
    assert main(["--show-graph"]) == 0
    captured = capsys.readouterr().out
    assert "flowchart TD" in captured
    assert "Harsh critic" in captured
    assert "Send feedback back" in captured
    assert "Ralph loop" in captured


def test_cli_default_exit_blocked(tmp_path):
    assert main(["--tickers", "AAPL", "--offline", "--memory-dir", str(tmp_path)]) == 2


def test_ralph_second_spawn_starts_at_s1(tmp_path):
    config = FactoryConfig(persist_memory=True, memory_dir=str(tmp_path), max_cycles_per_tick=1)
    first = run_factory(config)
    assert first["report"]["next_stage"] == "S1"
    snapshot = load_state(str(tmp_path))
    assert snapshot["next_stage"] == "S1"
    second = run_factory(config)
    stages = _stage_map(second["report"])
    assert "S1" in stages
    assert (tmp_path / "HANDOVER.md").exists()
    assert (tmp_path / "PROJECT.md").exists()
    handover = (tmp_path / "HANDOVER.md").read_text(encoding="utf-8")
    assert "fresh" in handover.lower() or "Fresh" in handover
