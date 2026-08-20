"""Unified system graph: one LangGraph, four modes, IBKR stays locked."""

import inspect
import json

from src.factory.config import CostModel, FactoryConfig
from src.factory.ibkr import IbkrProbe, live_adapter_present
from src.factory.live_gate import evaluate_live_gate
from src.factory.system import build_system_graph, main, run_system, system_mermaid


def _prices(day_prices):
    def price_fn(ticker: str, date: str) -> dict:
        return day_prices[date][ticker]

    return price_fn


def _bullish(tickers, as_of):
    return {t: {"warren_buffett_agent": {"signal": "bullish", "confidence": 90}} for t in tickers}


def test_system_mermaid_is_one_graph():
    text = system_mermaid()
    assert "ENTRY" in text
    assert "HEARTBEAT" in text
    assert "PAPER_LEDGER" in text
    assert "LIVE_BROKER" in text
    assert "CRITIC" in text
    assert "live_probe" in text


def test_compiled_graph_contains_ops_and_research_nodes():
    nodes = set(build_system_graph().get_graph().nodes)
    for name in (
        "ENTRY",
        "HEARTBEAT",
        "PAPER_FILL_OPEN",
        "SIGNALS",
        "RULES_PM",
        "QUEUE_ORDERS",
        "MARK_NAV",
        "PAPER_LEDGER",
        "LIVE_BROKER",
        "BOOT",
        "S0",
        "S6",
        "CRITIC",
        "REVISE",
        "HANDOVER",
        "emit_report",
    ):
        assert name in nodes


def test_research_tick_matches_one_factory_tick(tmp_path):
    state = run_system(FactoryConfig(persist_memory=False, memory_dir=str(tmp_path)), mode="research_tick")
    report = state["report"]
    stages = {row["stage_id"]: row for row in report["stages"]}
    assert report["mode"] == "research_tick"
    assert stages["S0"]["status"] == "pass"
    assert "S1" not in stages
    assert report["ralph_status"] == "continue"
    assert report["live_gate"]["unlocked"] is False


def test_paper_session_writes_ledger_through_the_graph(tmp_path):
    config = FactoryConfig(
        tickers=["AAPL"],
        initial_capital=10_000.0,
        persist_memory=False,
        paper_ledger_path=str(tmp_path / "ledger.jsonl"),
        broker_state_path=str(tmp_path / "broker.json"),
        heartbeat_path=str(tmp_path / "hb.json"),
        cost_model=CostModel(half_spread_bps=0, slippage_bps=0, commission_per_share=0.0, min_commission=0.0),
    )
    prices = _prices(
        {
            "2026-01-05": {"AAPL": {"open": 100.0, "close": 100.0}, "SPY": {"open": 500.0, "close": 500.0}},
            "2026-01-06": {"AAPL": {"open": 110.0, "close": 111.0}, "SPY": {"open": 501.0, "close": 502.0}},
        }
    )
    day1 = run_system(
        config,
        mode="paper_session",
        session_date="2026-01-05",
        follow_research_tick=False,
        price_fn=prices,
        signal_fn=_bullish,
        fleet_hosts=[],
    )
    assert day1["session_result"]["queued"] == 1
    assert day1["session_result"]["fills"] == 0
    day2 = run_system(
        config,
        mode="paper_session",
        session_date="2026-01-06",
        follow_research_tick=False,
        price_fn=prices,
        signal_fn=_bullish,
        fleet_hosts=[],
    )
    assert day2["session_result"]["fills"] == 1
    lines = [json.loads(line) for line in (tmp_path / "ledger.jsonl").read_text().splitlines()]
    assert len(lines) == 2
    assert lines[1]["fills"][0]["fill_price"] == 110.0


def test_red_heartbeat_never_reaches_paper_or_ibkr(tmp_path):
    config = FactoryConfig(
        tickers=["AAPL"],
        persist_memory=False,
        paper_ledger_path=str(tmp_path / "ledger.jsonl"),
        broker_state_path=str(tmp_path / "broker.json"),
        heartbeat_path=str(tmp_path / "hb.json"),
    )

    def broken(ticker, date):
        raise RuntimeError("vendor down")

    state = run_system(
        config,
        mode="paper_session",
        session_date="2026-01-05",
        follow_research_tick=False,
        price_fn=broken,
        signal_fn=_bullish,
        fleet_hosts=[],
    )
    assert state["trade_allowed"] is False
    assert not (tmp_path / "ledger.jsonl").exists()
    assert "LIVE_BROKER" not in (state.get("stage_results") or {})
    probe = run_system(
        config,
        mode="live_probe",
        session_date="2026-01-05",
        price_fn=broken,
        fleet_hosts=[],
    )
    assert not (probe.get("probe_result") or {}).get("connect")


def test_live_probe_is_locked_and_has_no_orders(tmp_path):
    config = FactoryConfig(
        tickers=["AAPL"],
        persist_memory=False,
        memory_dir=str(tmp_path),
        heartbeat_path=str(tmp_path / "hb.json"),
        paper_ledger_path=str(tmp_path / "ledger.jsonl"),
    )
    state = run_system(
        config,
        mode="live_probe",
        session_date="2026-01-05",
        price_fn=lambda t, d: {"open": 1.0, "close": 1.0},
        fleet_hosts=[],
    )
    probe = state["probe_result"]
    gate = state["live_gate"]
    assert probe["locked"] is True
    assert probe["orders"] is None
    assert "place_order" not in json.dumps({k: v for k, v in probe.items() if k != "orders"})
    assert gate["unlocked"] is False
    assert gate["reviewed_adapter"] is True
    assert "does not send orders" in probe["lock_reason"]
    stages = {row["stage_id"]: row for row in state["report"]["stages"]}
    assert stages["LIVE_BROKER"]["status"] == "blocked"


def test_ibkr_probe_has_no_order_methods():
    assert not hasattr(IbkrProbe, "place_order")
    assert not hasattr(IbkrProbe, "submit")
    assert not hasattr(IbkrProbe, "cancel")
    names = {name for name, _ in inspect.getmembers(IbkrProbe, predicate=inspect.isfunction)}
    assert "place_order" not in names
    assert live_adapter_present() is True


def test_live_gate_requires_all_four_conditions(tmp_path):
    ledger = tmp_path / "ledger.jsonl"
    rows = []
    nav = 100.0
    spy = 100.0
    for i in range(90):
        nav *= 1.01
        spy *= 1.001
        rows.append({"date": f"2026-01-{(i % 28) + 1:02d}", "nav": nav, "benchmark_close": spy, "sessions": i + 1})
    ledger.write_text("\n".join(json.dumps(row) for row in rows) + "\n")
    (tmp_path / "LIVE_APPROVAL.md").write_text(
        "I accept total loss of the $1000 notional micro account.\n", encoding="utf-8"
    )
    gate = evaluate_live_gate(
        memory_dir=str(tmp_path),
        paper_ledger_path=str(ledger),
        stage_results={"S6": {"status": "pass", "metrics": {"paper_sessions": 90}}},
    )
    assert gate["s6_pass"] is True
    assert gate["loss_acceptance"] is True
    assert gate["notional_cap"] is True
    assert gate["reviewed_adapter"] is True
    assert gate["unlocked"] is False
    live = evaluate_live_gate(
        memory_dir=str(tmp_path),
        paper_ledger_path=str(ledger),
        stage_results={"S6": {"status": "pass", "metrics": {"paper_sessions": 90}}},
        mode="ibkr_live",
    )
    assert live["unlocked"] is True


def test_cli_show_graph(capsys):
    assert main(["--show-graph"]) == 0
    out = capsys.readouterr().out
    assert "LIVE_BROKER" in out
    assert "ENTRY" in out
    assert "ibkr_live" in out
