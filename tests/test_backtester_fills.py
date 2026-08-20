"""Backtester next-open fill path, without brokers or LLMs."""

from src.backtester import Backtester
from src.factory.config import CostModel


def _dummy_agent(**kwargs):
    return {"decisions": {}, "analyst_signals": {}}


def test_pending_buy_fills_at_next_open_not_signal_close():
    bt = Backtester(
        agent=_dummy_agent,
        tickers=["AAPL"],
        start_date="2024-01-02",
        end_date="2024-01-10",
        initial_capital=10_000.0,
        fill_model="next_open",
        portfolio_mode="rules",
        cost_model=CostModel(half_spread_bps=10, slippage_bps=0, commission_per_share=0.0, min_commission=0.0),
    )
    bt.pending_orders = [
        {
            "ticker": "AAPL",
            "action": "buy",
            "quantity": 10,
            "decision_date": "2024-01-02",
            "signal_price": 100.0,
        }
    ]
    executed = bt._fill_pending_orders({"AAPL": 50.0}, "2024-01-03")
    assert executed["AAPL"] == 10
    assert bt.portfolio["positions"]["AAPL"]["long"] == 10
    # 10 bps of 50 = 0.05 adverse; pay 50.05 not the 100 signal close
    assert abs(bt.portfolio["positions"]["AAPL"]["long_cost_basis"] - 50.05) < 1e-6
    assert bt.pending_orders == []
