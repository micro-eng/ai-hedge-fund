"""Tests for the rules portfolio manager path."""

from src.agents.portfolio_manager import generate_rules_trading_decision
from src.graph.state import AgentState


def test_rules_manager_emits_buy_from_bullish_agents():
    state: AgentState = {
        "messages": [],
        "data": {"end_date": "2024-06-03", "tickers": ["AAPL"], "portfolio": {}, "analyst_signals": {}},
        "metadata": {"portfolio_mode": "rules", "shorts_enabled": False, "show_reasoning": False},
    }
    result = generate_rules_trading_decision(
        tickers=["AAPL"],
        signals_by_ticker={
            "AAPL": {
                "warren_buffett_agent": {"signal": "bullish", "confidence": 80},
                "ben_graham_agent": {"signal": "bullish", "confidence": 70},
            }
        },
        current_prices={"AAPL": 100.0},
        max_shares={"AAPL": 20},
        portfolio={"cash": 10_000.0, "positions": {"AAPL": {"long": 0, "short": 0}}},
        state=state,
    )
    decision = result.decisions["AAPL"]
    assert decision.action == "buy"
    assert 0 < decision.quantity <= 20
