"""AUD micro fund: IBKR Australia adapter, options/shorts risk, HIVE bus."""

import json
import os
from pathlib import Path

import pytest

from src.factory.config import FactoryConfig, GateThresholds
from src.factory.ibkr import IbkrProbe, live_adapter_present
from src.factory.ibkr_live import FakeIBClient, IbkrAustraliaBroker
from src.factory.inference import CloudInferenceBlocked, assert_local_inference
from src.factory.live_gate import evaluate_live_gate
from src.factory.risk import BookRisk, RiskRejected, check_ticket
from src.factory.strategies import plan_covered_call, plan_long_call, plan_short_equity
from src.factory.system import run_system, system_mermaid
from src.factory.venue import classify_symbol
from src.hive.bus import HiveBus


def _prices(day_prices):
    def price_fn(ticker: str, date: str) -> dict:
        return day_prices[date][ticker]

    return price_fn


def _bullish(tickers, as_of):
    return {t: {"warren_buffett_agent": {"signal": "bullish", "confidence": 90}} for t in tickers}


def test_asx_is_cash_only_and_us_allows_options():
    asx = classify_symbol("VAS.AX")
    us = classify_symbol("F")
    assert asx["exchange"] == "ASX" and asx["currency"] == "AUD" and asx["options_allowed"] is False
    assert us["exchange"] == "SMART" and us["options_allowed"] is True and us["option_multiplier"] == 100


def test_naked_short_call_is_rejected():
    with pytest.raises(RiskRejected, match="long shares"):
        plan_covered_call(
            ticker="F",
            long_shares=0,
            spot=12.0,
            call_premium=0.40,
            expiry="20260918",
            strike=13.0,
            risk=BookRisk(),
        )


def test_covered_call_requires_one_hundred_us_shares():
    tickets = plan_covered_call(
        ticker="F",
        long_shares=100,
        spot=12.0,
        call_premium=0.40,
        expiry="20260918",
        strike=13.0,
        risk=BookRisk(),
    )
    assert tickets[0]["action"] == "sell_call"
    assert tickets[0]["quantity"] == 1


def test_asx_covered_call_blocked():
    with pytest.raises(RiskRejected):
        plan_covered_call(
            ticker="BHP",
            long_shares=1000,
            spot=40.0,
            call_premium=1.0,
            expiry="20260918",
            strike=42.0,
            risk=BookRisk(),
        )


def test_long_call_premium_cap():
    with pytest.raises(RiskRejected, match="premium"):
        plan_long_call(
            ticker="INTC",
            premium=5.0,
            expiry="20260918",
            strike=25.0,
            risk=BookRisk(max_option_premium_aud=250.0),
        )
    tickets = plan_long_call(
        ticker="INTC",
        premium=1.0,
        expiry="20260918",
        strike=25.0,
        risk=BookRisk(max_option_premium_aud=250.0),
    )
    assert tickets[0]["action"] == "buy_call"


def test_short_equity_cap():
    with pytest.raises(RiskRejected, match="Short notional"):
        plan_short_equity(ticker="F", shares=150, price=12.0, risk=BookRisk(max_short_notional_aud=2_000.0))
    tickets = plan_short_equity(ticker="F", shares=20, price=12.0, risk=BookRisk())
    assert tickets[0]["action"] == "short"


def test_check_ticket_daily_kill():
    with pytest.raises(RiskRejected, match="Daily kill"):
        check_ticket(
            {"ticker": "F", "action": "buy", "quantity": 1, "signal_price": 12.0},
            risk=BookRisk(),
            positions={},
            used_notional_aud=0.0,
            daily_loss_pct=-2.0,
        )


def test_local_inference_refuses_openrouter():
    assert assert_local_inference("ollama") == "ollama"
    with pytest.raises(CloudInferenceBlocked):
        assert_local_inference("openrouter")
    os.environ["OPENROUTER_API_KEY"] = "sk-test"
    try:
        with pytest.raises(CloudInferenceBlocked):
            assert_local_inference("openai")
    finally:
        os.environ.pop("OPENROUTER_API_KEY", None)


def test_hive_bus_roundtrip(tmp_path):
    bus = HiveBus(tmp_path)
    inbound = tmp_path / "inbound" / "note.json"
    inbound.write_text(json.dumps({"payload": {"features": {"F": {"signal": "bullish", "confidence": 80}}}}))
    bus.publish("fill", {"nav": 5000, "currency": "AUD"})
    assert bus.hive_features()["F"]["hive_agent"]["signal"] == "bullish"
    assert (tmp_path / "outbound" / "events.jsonl").exists()
    handshake = json.loads((tmp_path / "handshake.json").read_text())
    assert handshake["peer"] == "HIVE"
    assert handshake["currency"] == "AUD"


def test_ibkr_paper_session_submits_on_fake_client(tmp_path):
    client = FakeIBClient(nav_aud=5_000.0)
    config = FactoryConfig(
        tickers=["F"],
        benchmark="STW",
        persist_memory=False,
        memory_dir=str(tmp_path),
        heartbeat_path=str(tmp_path / "hb.json"),
        paper_ledger_path=str(tmp_path / "ledger.jsonl"),
        hive_bus_path=str(tmp_path / "hive"),
        shorts_enabled=True,
    )
    (tmp_path / "hive").mkdir()
    prices = _prices({"2026-08-20": {"F": {"open": 12.0, "close": 12.0}, "STW": {"open": 70.0, "close": 70.0}}})
    state = run_system(
        config,
        mode="ibkr_paper",
        session_date="2026-08-20",
        follow_research_tick=False,
        price_fn=prices,
        signal_fn=_bullish,
        fleet_hosts=[],
        ibkr_client=client,
        ibkr_transmit=True,
    )
    assert state["live_gate"]["unlocked"] is True
    assert state["probe_result"]["locked"] is False
    assert state["session_result"]["submitted"] >= 1
    assert client.submitted
    assert client.submitted[0]["action"] == "buy"


def test_ibkr_live_blocked_without_approval(tmp_path):
    config = FactoryConfig(
        tickers=["F"],
        persist_memory=False,
        memory_dir=str(tmp_path),
        heartbeat_path=str(tmp_path / "hb.json"),
        paper_ledger_path=str(tmp_path / "ledger.jsonl"),
    )
    state = run_system(
        config,
        mode="ibkr_live",
        session_date="2026-08-20",
        price_fn=lambda t, d: {"open": 12.0, "close": 12.0},
        signal_fn=_bullish,
        fleet_hosts=[],
        ibkr_client=FakeIBClient(),
        ibkr_transmit=True,
    )
    assert state["live_gate"]["unlocked"] is False
    assert state["probe_result"]["locked"] is True
    assert state["session_result"].get("submitted") is None


def test_ibkr_live_submits_after_approval(tmp_path):
    (tmp_path / "LIVE_APPROVAL.md").write_text(
        "I accept total loss of the AUD notional micro book.\n", encoding="utf-8"
    )
    client = FakeIBClient()
    config = FactoryConfig(
        tickers=["F"],
        persist_memory=False,
        memory_dir=str(tmp_path),
        heartbeat_path=str(tmp_path / "hb.json"),
        paper_ledger_path=str(tmp_path / "ledger.jsonl"),
        hive_bus_path=str(tmp_path / "hive"),
        shorts_enabled=True,
        gates=GateThresholds(live_micro_max_notional=5_000.0),
    )
    (tmp_path / "hive").mkdir()
    state = run_system(
        config,
        mode="ibkr_live",
        session_date="2026-08-20",
        price_fn=lambda t, d: {"open": 12.0, "close": 12.0},
        signal_fn=_bullish,
        fleet_hosts=[],
        ibkr_client=client,
        ibkr_transmit=True,
    )
    assert state["live_gate"]["live_ready"] is True
    assert state["live_gate"]["unlocked"] is True
    assert client.submitted
    events = list((tmp_path / "hive" / "outbound").glob("*.json"))
    assert events


def test_live_probe_still_has_no_orders(tmp_path):
    config = FactoryConfig(
        tickers=["F"],
        persist_memory=False,
        memory_dir=str(tmp_path),
        heartbeat_path=str(tmp_path / "hb.json"),
    )
    state = run_system(
        config,
        mode="live_probe",
        session_date="2026-08-20",
        price_fn=lambda t, d: {"open": 1.0, "close": 1.0},
        fleet_hosts=[],
        ibkr_client=FakeIBClient(),
        ibkr_transmit=True,
    )
    probe = state["probe_result"]
    assert probe["locked"] is True
    assert probe["orders"] is None
    assert live_adapter_present() is True
    assert not hasattr(IbkrProbe, "place_order")


def test_system_mermaid_includes_ibkr_modes():
    text = system_mermaid()
    assert "ibkr_paper" in text
    assert "ibkr_live" in text
    assert "IBKR Australia" in text


def test_live_gate_paper_vs_live(tmp_path):
    paper = evaluate_live_gate(memory_dir=str(tmp_path), mode="ibkr_paper")
    assert paper["reviewed_adapter"] is True
    assert paper["unlocked"] is True
    live = evaluate_live_gate(memory_dir=str(tmp_path), mode="ibkr_live")
    assert live["unlocked"] is False
    (tmp_path / "LIVE_APPROVAL.md").write_text("I accept total loss of AUD notional.\n")
    live2 = evaluate_live_gate(memory_dir=str(tmp_path), mode="ibkr_live")
    assert live2["unlocked"] is True
    probe = evaluate_live_gate(memory_dir=str(tmp_path), mode="live_probe")
    assert probe["unlocked"] is False


def test_ibkr_broker_records_transmit_flag():
    client = FakeIBClient()
    broker = IbkrAustraliaBroker(paper=False, client=client, transmit=False)
    broker.connect()
    broker.place_ticket({"ticker": "F", "action": "buy", "quantity": 10, "signal_price": 12.0, "sec_type": "STK"})
    assert client.submitted[0]["transmit"] is False
