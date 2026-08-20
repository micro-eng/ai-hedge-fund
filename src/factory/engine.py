"""Deterministic execution primitives: costs, fills, signals, orders, gates."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Literal

from src.factory.config import CostModel, FactoryConfig, GateStatus, GateThresholds

Action = Literal["buy", "sell", "short", "cover", "hold"]


@dataclass(frozen=True)
class Fill:
    ticker: str
    action: Action
    quantity: int
    decision_date: str
    fill_date: str
    signal_price: float
    fill_price: float
    commission: float
    slippage_dollars: float
    notional: float


@dataclass(frozen=True)
class Order:
    ticker: str
    action: Action
    quantity: int
    decision_date: str
    signal_price: float
    reasoning: str
    confidence: float


def signed_fill_price(action: Action, raw_price: float, cost_model: CostModel) -> tuple[float, float]:
    """Return (adverse_price, slippage_dollars_per_share).

    Buys and covers pay up; sells and shorts receive less. Same-bar mid prices
    are never used as the economic fill.
    """
    friction_bps = cost_model.half_spread_bps + cost_model.slippage_bps
    slip_per_share = raw_price * (friction_bps / 10_000.0)
    if action in ("buy", "cover"):
        return raw_price + slip_per_share, slip_per_share
    if action in ("sell", "short"):
        return raw_price - slip_per_share, slip_per_share
    return raw_price, 0.0


def commission_for(quantity: int, cost_model: CostModel) -> float:
    if quantity <= 0:
        return 0.0
    return max(cost_model.min_commission, abs(quantity) * cost_model.commission_per_share)


def apply_fill(
    *,
    ticker: str,
    action: Action,
    quantity: int,
    decision_date: str,
    fill_date: str,
    signal_price: float,
    raw_fill_price: float,
    cost_model: CostModel,
) -> Fill | None:
    if action == "hold" or quantity <= 0:
        return None
    fill_price, slip = signed_fill_price(action, raw_fill_price, cost_model)
    commission = commission_for(quantity, cost_model)
    return Fill(
        ticker=ticker,
        action=action,
        quantity=int(quantity),
        decision_date=decision_date,
        fill_date=fill_date,
        signal_price=signal_price,
        fill_price=fill_price,
        commission=commission,
        slippage_dollars=slip * quantity,
        notional=fill_price * quantity,
    )


def aggregate_signals(signals_by_agent: dict[str, dict]) -> dict:
    """Collapse persona outputs into one numeric score in [-1, 1].

    Missing or malformed agent output is treated as neutral. Confidence is
    clipped to [0, 100]. This is a feature, not an order.
    """
    weighted = 0.0
    weight_sum = 0.0
    bullish = bearish = neutral = 0
    reasons: list[str] = []

    for agent, payload in signals_by_agent.items():
        if agent == "risk_management_agent" or not isinstance(payload, dict):
            continue
        raw_signal = str(payload.get("signal", "neutral")).lower()
        try:
            confidence = float(payload.get("confidence", 0.0) or 0.0)
        except (TypeError, ValueError):
            confidence = 0.0
        confidence = min(max(confidence, 0.0), 100.0)
        direction = 1.0 if raw_signal == "bullish" else -1.0 if raw_signal == "bearish" else 0.0
        if direction > 0:
            bullish += 1
        elif direction < 0:
            bearish += 1
        else:
            neutral += 1
        weighted += direction * confidence
        weight_sum += confidence
        if payload.get("reasoning"):
            reasons.append(f"{agent}: {payload.get('reasoning')}")

    score = (weighted / weight_sum) if weight_sum else 0.0
    score = min(max(score, -1.0), 1.0)
    return {
        "score": score,
        "bullish": bullish,
        "bearish": bearish,
        "neutral": neutral,
        "agents": bullish + bearish + neutral,
        "reasoning": " | ".join(reasons[:6]),
    }


def _position_shares(portfolio: dict, ticker: str) -> tuple[int, int, float]:
    pos = portfolio.get("positions", {}).get(ticker, {})
    long_shares = int(pos.get("long", 0) or 0)
    short_shares = int(pos.get("short", 0) or 0)
    cash = float(portfolio.get("cash", 0.0) or 0.0)
    return long_shares, short_shares, cash


def rules_portfolio_decide(
    *,
    ticker: str,
    aggregated: dict,
    price: float,
    portfolio: dict,
    max_shares: int,
    config: FactoryConfig,
    decision_date: str,
) -> Order:
    """Map a cleaned score to a single order. Quantity is never LLM-chosen."""
    long_shares, short_shares, cash = _position_shares(portfolio, ticker)
    score = float(aggregated.get("score", 0.0) or 0.0)
    buy_threshold = 0.25
    sell_threshold = -0.10
    enter_short_threshold = -0.60

    if price <= 0 or max_shares < 0:
        return Order(ticker, "hold", 0, decision_date, price, "Invalid price or limits", 0.0)

    # Flatten shorts first if shorts are disabled or score is no longer deeply bearish.
    if short_shares > 0 and (not config.shorts_enabled or score > enter_short_threshold + 0.10):
        return Order(
            ticker=ticker,
            action="cover",
            quantity=short_shares,
            decision_date=decision_date,
            signal_price=price,
            reasoning="Cover short: shorts disabled or score no longer deeply bearish",
            confidence=abs(score) * 100,
        )

    if score >= buy_threshold:
        budget_shares = int(cash / price) if price else 0
        quantity = max(0, min(max_shares, budget_shares))
        if quantity <= 0:
            return Order(ticker, "hold", 0, decision_date, price, "Bullish but no cash or room", score * 100)
        return Order(
            ticker=ticker,
            action="buy",
            quantity=quantity,
            decision_date=decision_date,
            signal_price=price,
            reasoning=f"Rules buy: score={score:.2f} ({aggregated.get('bullish')} bull / {aggregated.get('bearish')} bear)",
            confidence=score * 100,
        )

    if score <= sell_threshold and long_shares > 0:
        # Scale out: full exit under -0.35, otherwise half.
        quantity = long_shares if score <= -0.35 else max(1, long_shares // 2)
        return Order(
            ticker=ticker,
            action="sell",
            quantity=quantity,
            decision_date=decision_date,
            signal_price=price,
            reasoning=f"Rules sell: score={score:.2f}",
            confidence=abs(score) * 100,
        )

    if config.shorts_enabled and score <= enter_short_threshold and long_shares == 0:
        quantity = max(0, min(max_shares, int(cash / price) if price else 0))
        if quantity <= 0:
            return Order(ticker, "hold", 0, decision_date, price, "Bearish but no margin room", abs(score) * 100)
        return Order(
            ticker=ticker,
            action="short",
            quantity=quantity,
            decision_date=decision_date,
            signal_price=price,
            reasoning=f"Rules short: score={score:.2f}",
            confidence=abs(score) * 100,
        )

    return Order(
        ticker=ticker,
        action="hold",
        quantity=0,
        decision_date=decision_date,
        signal_price=price,
        reasoning=f"Rules hold: score={score:.2f} inside band",
        confidence=abs(score) * 100,
    )


def max_shares_for_ticker(
    *,
    ticker: str,
    price: float,
    portfolio: dict,
    gates: GateThresholds,
) -> int:
    if price <= 0:
        return 0
    cash = float(portfolio.get("cash", 0.0) or 0.0)
    total_value = cash
    for name, pos in portfolio.get("positions", {}).items():
        # Mark longs; shorts reduce NAV roughly by market value.
        # Price of other names is unknown here; use cost basis as fallback.
        mark = price if name == ticker else float(pos.get("long_cost_basis") or pos.get("short_cost_basis") or 0.0)
        total_value += int(pos.get("long", 0) or 0) * mark
        total_value -= int(pos.get("short", 0) or 0) * mark
    cap_dollars = max(0.0, total_value * gates.max_position_weight)
    long_value = int(portfolio.get("positions", {}).get(ticker, {}).get("long", 0) or 0) * price
    remaining = max(0.0, cap_dollars - long_value)
    return int(min(remaining, cash) / price)


def annualized_return(start_value: float, end_value: float, days: int) -> float:
    if start_value <= 0 or days <= 0:
        return 0.0
    years = days / 252.0
    if years <= 0:
        return 0.0
    return (end_value / start_value) ** (1.0 / years) - 1.0


def sharpe_ratio(daily_returns: Iterable[float], risk_free_daily: float = 0.0434 / 252) -> float:
    values = list(daily_returns)
    if len(values) < 2:
        return 0.0
    excess = [r - risk_free_daily for r in values]
    mean = sum(excess) / len(excess)
    var = sum((x - mean) ** 2 for x in excess) / (len(excess) - 1)
    std = var ** 0.5
    if std < 1e-12:
        return 0.0
    return (252 ** 0.5) * (mean / std)


def max_drawdown_pct(values: Iterable[float]) -> float:
    peak = None
    max_dd = 0.0
    for value in values:
        if peak is None or value > peak:
            peak = value
        if peak and peak > 0:
            dd = (value - peak) / peak
            if dd < max_dd:
                max_dd = dd
    return max_dd * 100.0


def evaluate_research_gates(
    *,
    equity_curve: list[float],
    daily_returns: list[float],
    benchmark_returns: list[float] | None,
    trading_days: int,
    gates: GateThresholds,
    shorts_used: bool,
) -> dict:
    """Evaluate S4-style research gates. Missing data blocks rather than passes."""
    findings: list[str] = []
    status = GateStatus.PASS

    if trading_days < gates.min_trading_days:
        status = GateStatus.BLOCKED
        findings.append(f"Need {gates.min_trading_days} trading days, have {trading_days}.")

    if len(equity_curve) < 2:
        return {
            "status": GateStatus.BLOCKED.value,
            "findings": findings or ["No equity curve provided."],
            "metrics": {},
        }

    ann = annualized_return(equity_curve[0], equity_curve[-1], max(trading_days, 1))
    sharpe = sharpe_ratio(daily_returns)
    max_dd = abs(max_drawdown_pct(equity_curve))
    excess = None
    if benchmark_returns and len(benchmark_returns) == len(daily_returns) and daily_returns:
        port_ann = sum(daily_returns) * 252 / len(daily_returns)
        bench_ann = sum(benchmark_returns) * 252 / len(benchmark_returns)
        excess = port_ann - bench_ann

    metrics = {
        "annualized_return": ann,
        "sharpe_after_costs": sharpe,
        "max_drawdown_pct": max_dd,
        "excess_return_vs_benchmark": excess,
        "trading_days": trading_days,
    }

    if shorts_used and not gates.shorts_enabled:
        status = GateStatus.FAIL
        findings.append("Shorts were used while shorts_enabled is false.")

    if trading_days >= gates.min_trading_days:
        if sharpe < gates.min_sharpe_after_costs:
            status = GateStatus.FAIL
            findings.append(f"Sharpe {sharpe:.2f} < {gates.min_sharpe_after_costs:.2f} after costs.")
        if max_dd > gates.max_drawdown_pct:
            status = GateStatus.FAIL
            findings.append(f"Max drawdown {max_dd:.1f}% exceeds {gates.max_drawdown_pct:.1f}%.")
        if excess is not None and excess < gates.min_excess_return_vs_benchmark:
            status = GateStatus.FAIL
            findings.append(f"Excess vs benchmark {excess:.2%} below minimum.")
        if excess is None:
            status = GateStatus.BLOCKED if status != GateStatus.FAIL else status
            findings.append("Benchmark returns missing; cannot claim edge versus the benchmark.")

    if status == GateStatus.PASS and not findings:
        findings.append("Research gates cleared on the supplied evidence.")

    return {"status": status.value, "findings": findings, "metrics": metrics}
