"""Unit tests for Alpha Factory costs, fills, rules, and gates."""

from src.factory.config import CostModel, FactoryConfig, GateThresholds
from src.factory.engine import (
    aggregate_signals,
    apply_fill,
    evaluate_research_gates,
    max_shares_for_ticker,
    rules_portfolio_decide,
    signed_fill_price,
)


def test_buys_pay_more_than_the_raw_open():
    price, slip = signed_fill_price("buy", 100.0, CostModel(half_spread_bps=10, slippage_bps=10))
    assert price == 100.2
    assert slip == 0.2


def test_sells_receive_less_than_the_raw_open():
    price, _ = signed_fill_price("sell", 100.0, CostModel(half_spread_bps=10, slippage_bps=10))
    assert price == 99.8


def test_fill_is_on_the_next_session_not_the_signal_close():
    fill = apply_fill(
        ticker="AAPL",
        action="buy",
        quantity=10,
        decision_date="2024-01-02",
        fill_date="2024-01-03",
        signal_price=100.0,
        raw_fill_price=102.0,
        cost_model=CostModel(half_spread_bps=0, slippage_bps=0, commission_per_share=0.01, min_commission=0),
    )
    assert fill.fill_date == "2024-01-03"
    assert fill.fill_price == 102.0
    assert fill.signal_price == 100.0
    assert fill.commission == 0.1


def test_aggregate_signals_clips_and_weights():
    aggregated = aggregate_signals(
        {
            "warren_buffett_agent": {"signal": "bullish", "confidence": 150},
            "ben_graham_agent": {"signal": "bearish", "confidence": 50},
            "risk_management_agent": {"signal": "bullish", "confidence": 100},
        }
    )
    assert aggregated["bullish"] == 1
    assert aggregated["bearish"] == 1
    assert -1.0 <= aggregated["score"] <= 1.0
    # 100 bull vs 50 bear -> positive but not 1.0
    assert aggregated["score"] > 0


def test_rules_buy_respects_cash_and_name_cap():
    config = FactoryConfig()
    portfolio = {
        "cash": 10_000.0,
        "positions": {"AAPL": {"long": 0, "short": 0, "long_cost_basis": 0.0, "short_cost_basis": 0.0}},
    }
    price = 100.0
    max_shares = max_shares_for_ticker(ticker="AAPL", price=price, portfolio=portfolio, gates=config.gates)
    order = rules_portfolio_decide(
        ticker="AAPL",
        aggregated={"score": 1.0, "bullish": 4, "bearish": 0},
        price=price,
        portfolio=portfolio,
        max_shares=max_shares,
        config=config,
        decision_date="2024-01-02",
    )
    assert order.action == "buy"
    assert order.quantity * price <= 10_000.0
    assert order.quantity * price <= 10_000.0 * config.gates.max_position_weight + price


def test_rules_never_short_when_shorts_disabled():
    config = FactoryConfig(shorts_enabled=False)
    order = rules_portfolio_decide(
        ticker="AAPL",
        aggregated={"score": -1.0, "bullish": 0, "bearish": 6},
        price=100.0,
        portfolio={"cash": 10_000.0, "positions": {"AAPL": {"long": 0, "short": 0}}},
        max_shares=50,
        config=config,
        decision_date="2024-01-02",
    )
    assert order.action != "short"


def test_rules_sell_when_long_and_bearish():
    config = FactoryConfig()
    order = rules_portfolio_decide(
        ticker="AAPL",
        aggregated={"score": -0.8, "bullish": 0, "bearish": 5},
        price=100.0,
        portfolio={"cash": 1_000.0, "positions": {"AAPL": {"long": 40, "short": 0}}},
        max_shares=0,
        config=config,
        decision_date="2024-01-02",
    )
    assert order.action == "sell"
    assert order.quantity == 40


def test_research_gates_block_without_enough_days():
    result = evaluate_research_gates(
        equity_curve=[100_000, 101_000],
        daily_returns=[0.01],
        benchmark_returns=[0.0],
        trading_days=10,
        gates=GateThresholds(),
        shorts_used=False,
    )
    assert result["status"] == "blocked"


def test_research_gates_fail_weak_sharpe_on_full_sample():
    equity = [100_000.0]
    returns = []
    value = 100_000.0
    for _ in range(252):
        value *= 1.0001
        equity.append(value)
        returns.append(0.0001)
    result = evaluate_research_gates(
        equity_curve=equity,
        daily_returns=returns,
        benchmark_returns=[0.001] * 252,
        trading_days=252,
        gates=GateThresholds(min_sharpe_after_costs=0.5, min_excess_return_vs_benchmark=0.0),
        shorts_used=False,
    )
    assert result["status"] == "fail"
