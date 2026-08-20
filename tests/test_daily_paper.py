"""Deployable daily paper loop: broker persistence, fills, ledger accumulation."""

import json

from src.factory.broker import LiveBroker, LiveBrokerLocked, PaperBroker
from src.factory.config import CostModel, FactoryConfig
from src.factory.daily import run_daily_session

import pytest


def _prices(day_prices):
    def price_fn(ticker: str, date: str) -> dict:
        return day_prices[date][ticker]

    return price_fn


def _bullish(tickers, as_of):
    return {t: {"warren_buffett_agent": {"signal": "bullish", "confidence": 90}} for t in tickers}


def _bearish(tickers, as_of):
    return {t: {"warren_buffett_agent": {"signal": "bearish", "confidence": 90}} for t in tickers}


def test_two_sessions_fill_at_next_open_and_accumulate_ledger(tmp_path):
    broker_state = tmp_path / "broker.json"
    ledger = tmp_path / "ledger.jsonl"
    config = FactoryConfig(
        tickers=["AAPL"],
        initial_capital=10_000.0,
        paper_ledger_path=str(ledger),
        cost_model=CostModel(half_spread_bps=0, slippage_bps=0, commission_per_share=0.0, min_commission=0.0),
    )
    prices = _prices(
        {
            "2026-01-05": {"AAPL": {"open": 100.0, "close": 100.0}, "SPY": {"open": 500.0, "close": 500.0}},
            "2026-01-06": {"AAPL": {"open": 110.0, "close": 111.0}, "SPY": {"open": 501.0, "close": 502.0}},
        }
    )

    day1 = run_daily_session(
        config=config,
        session_date="2026-01-05",
        signal_fn=_bullish,
        price_fn=prices,
        broker_state_path=str(broker_state),
    )
    assert day1["fills"] == 0  # nothing pending yet
    assert day1["queued"] == 1  # buy queued for tomorrow
    assert day1["sessions"] == 1

    day2 = run_daily_session(
        config=config,
        session_date="2026-01-06",
        signal_fn=_bullish,
        price_fn=prices,
        broker_state_path=str(broker_state),
    )
    assert day2["fills"] == 1  # filled at today's open (110), not yesterday's close
    assert day2["sessions"] == 2

    state = json.loads(broker_state.read_text())
    assert state["positions"]["AAPL"]["shares"] > 0
    assert abs(state["positions"]["AAPL"]["cost_basis"] - 110.0) < 1e-9

    lines = [json.loads(line) for line in ledger.read_text().splitlines()]
    assert len(lines) == 2
    assert lines[1]["fills"][0]["fill_price"] == 110.0
    assert lines[1]["nav"] > 0


def test_same_session_is_idempotent(tmp_path):
    config = FactoryConfig(tickers=["AAPL"], paper_ledger_path=str(tmp_path / "l.jsonl"))
    prices = _prices({"2026-01-05": {"AAPL": {"open": 100.0, "close": 100.0}, "SPY": {"open": 1.0, "close": 1.0}}})
    path = str(tmp_path / "b.json")
    first = run_daily_session(
        config=config, session_date="2026-01-05", signal_fn=_bullish, price_fn=prices, broker_state_path=path
    )
    second = run_daily_session(
        config=config, session_date="2026-01-05", signal_fn=_bullish, price_fn=prices, broker_state_path=path
    )
    assert first["skipped"] is False
    assert second["skipped"] is True


def test_bearish_signal_sells_position_next_open(tmp_path):
    broker_state = tmp_path / "broker.json"
    config = FactoryConfig(
        tickers=["AAPL"],
        initial_capital=10_000.0,
        paper_ledger_path=str(tmp_path / "l.jsonl"),
        cost_model=CostModel(half_spread_bps=0, slippage_bps=0, commission_per_share=0.0, min_commission=0.0),
    )
    prices = _prices(
        {
            "2026-01-05": {"AAPL": {"open": 100.0, "close": 100.0}, "SPY": {"open": 1.0, "close": 1.0}},
            "2026-01-06": {"AAPL": {"open": 100.0, "close": 100.0}, "SPY": {"open": 1.0, "close": 1.0}},
            "2026-01-07": {"AAPL": {"open": 95.0, "close": 94.0}, "SPY": {"open": 1.0, "close": 1.0}},
        }
    )
    run_daily_session(config=config, session_date="2026-01-05", signal_fn=_bullish, price_fn=prices, broker_state_path=str(broker_state))
    run_daily_session(config=config, session_date="2026-01-06", signal_fn=_bearish, price_fn=prices, broker_state_path=str(broker_state))
    day3 = run_daily_session(config=config, session_date="2026-01-07", signal_fn=_bearish, price_fn=prices, broker_state_path=str(broker_state))
    assert day3["fills"] == 1  # the sell executed at 95 open
    state = json.loads(broker_state.read_text())
    assert state["positions"]["AAPL"]["shares"] == 0
    assert state["cash"] > 0


def test_paper_broker_never_overspends(tmp_path):
    broker = PaperBroker(str(tmp_path / "b.json"), cost_model=CostModel(), initial_capital=500.0)
    from src.factory.engine import Order

    broker.queue_orders(
        [Order("AAPL", "buy", 1000, "2026-01-05", 100.0, "greedy", 90.0)], "2026-01-05"
    )
    fills = broker.fill_pending({"AAPL": 100.0}, "2026-01-06")
    assert fills
    assert fills[0].quantity <= 4  # 500 cash cannot buy 1000 shares
    assert broker.state["cash"] >= 0


def test_live_broker_is_locked():
    with pytest.raises(LiveBrokerLocked):
        LiveBroker()
