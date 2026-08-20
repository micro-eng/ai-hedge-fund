"""Daily paper session runner: the deployable loop that accumulates S6 evidence.

One invocation = one market session:
1. Fill yesterday's queued orders at today's open (adverse costs).
2. Compute analyst signals as-of today.
3. Map scores to orders with the rules engine; queue for tomorrow's open.
4. Mark NAV at today's close; append one line to the paper ledger.

Run it from cron/systemd after the close. 90 honest sessions later, S6 can be
evaluated. This loop never touches a live broker.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime
from typing import Callable

from src.factory.broker import PaperBroker, append_paper_ledger
from src.factory.config import FactoryConfig
from src.factory.engine import aggregate_signals, max_shares_for_ticker, rules_portfolio_decide

SignalFn = Callable[[list[str], str], dict[str, dict]]
PriceFn = Callable[[str, str], dict[str, float]]  # (ticker, date) -> {"open":..., "close":...}

# Blocker #3: fundamentals are embargoed by publication lag unless the operator
# overrides. Demo paths outside the factory keep 0 via their own env.
DEFAULT_EMBARGO_DAYS = "45"


def default_price_fn(ticker: str, date: str) -> dict[str, float]:
    from src.tools.api import get_price_data

    frame = get_price_data(ticker, date, date)
    if frame.empty:
        raise ValueError(f"No prices for {ticker} on {date}. Not a trading day, or data outage.")
    row = frame.iloc[-1]
    return {"open": float(row["open"]), "close": float(row["close"])}


def default_signal_fn(tickers: list[str], as_of: str) -> dict[str, dict]:
    """LLM-backed analyst signals. Requires provider API keys; costs money per call."""
    from src.main import run_hedge_fund

    output = run_hedge_fund(
        tickers=tickers,
        start_date=as_of,
        end_date=as_of,
        portfolio={"cash": 0.0, "positions": {}},
        selected_analysts=["technical_analyst", "fundamentals_analyst", "valuation_analyst"],
        portfolio_mode="rules",
    )
    analyst_signals = output.get("analyst_signals") or {}
    per_ticker: dict[str, dict] = {ticker: {} for ticker in tickers}
    for agent, signals in analyst_signals.items():
        if agent == "risk_management_agent":
            continue
        for ticker, payload in (signals or {}).items():
            if ticker in per_ticker and isinstance(payload, dict):
                per_ticker[ticker][agent] = payload
    return per_ticker


def run_daily_session(
    *,
    config: FactoryConfig,
    session_date: str,
    signal_fn: SignalFn,
    price_fn: PriceFn = default_price_fn,
    broker_state_path: str = "data/factory/paper_broker.json",
) -> dict:
    os.environ.setdefault("FUNDAMENTALS_EMBARGO_DAYS", DEFAULT_EMBARGO_DAYS)
    broker = PaperBroker(
        broker_state_path,
        cost_model=config.cost_model,
        initial_capital=config.initial_capital,
    )
    if broker.state.get("last_session") == session_date:
        return {"skipped": True, "reason": f"Session {session_date} already recorded."}

    prices: dict[str, dict[str, float]] = {}
    for ticker in config.tickers:
        prices[ticker] = price_fn(ticker, session_date)
    benchmark_close = None
    try:
        benchmark_close = price_fn(config.benchmark, session_date)["close"]
    except Exception:
        benchmark_close = None  # Ledger records the gap; S6 review will see it.

    fills = broker.fill_pending({t: p["open"] for t, p in prices.items()}, session_date)

    signals_by_ticker = signal_fn(config.tickers, session_date)
    portfolio = broker.portfolio_view()
    decisions: dict[str, dict] = {}
    orders = []
    for ticker in config.tickers:
        close = prices[ticker]["close"]
        aggregated = aggregate_signals(signals_by_ticker.get(ticker) or {})
        max_shares = max_shares_for_ticker(
            ticker=ticker, price=close, portfolio=portfolio, gates=config.gates
        )
        order = rules_portfolio_decide(
            ticker=ticker,
            aggregated=aggregated,
            price=close,
            portfolio=portfolio,
            max_shares=max_shares,
            config=config,
            decision_date=session_date,
        )
        orders.append(order)
        decisions[ticker] = {
            "action": order.action,
            "quantity": order.quantity,
            "score": aggregated.get("score"),
            "reasoning": order.reasoning,
        }

    queued = broker.queue_orders(orders, session_date)
    nav = broker.nav({t: p["close"] for t, p in prices.items()})
    broker.close_session(session_date)
    broker.save()
    append_paper_ledger(
        config.paper_ledger_path,
        session_date=session_date,
        fills=fills,
        decisions=decisions,
        nav=nav,
        benchmark_close=benchmark_close,
        sessions=int(broker.state["sessions"]),
    )
    return {
        "skipped": False,
        "date": session_date,
        "fills": len(fills),
        "queued": len(queued),
        "nav": nav,
        "sessions": int(broker.state["sessions"]),
        "benchmark_close": benchmark_close,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run one paper-trading session. Deployable via cron. Never live."
    )
    parser.add_argument("--tickers", type=str, default="AAPL,MSFT,NVDA")
    parser.add_argument("--date", type=str, default=datetime.now().strftime("%Y-%m-%d"))
    parser.add_argument("--broker-state", type=str, default="data/factory/paper_broker.json")
    parser.add_argument("--ledger", type=str, default="data/factory/paper_ledger.jsonl")
    parser.add_argument(
        "--neutral",
        action="store_true",
        help="Skip LLM analysts; record a hold-only session (data/ops rehearsal).",
    )
    parser.add_argument("--local", action="store_true", help="Run analysts on the local Ollama fleet (OLLAMA_FLEET)")
    parser.add_argument("--local-model", type=str, default="qwen3:14b", help="Ollama model name for --local")
    parser.add_argument("--fleet", type=str, default=None, help="Override OLLAMA_FLEET host list for --local")
    parser.add_argument(
        "--require-heartbeat",
        action="store_true",
        help="Abort unless memory/heartbeat.json says trade_allowed for this date.",
    )
    args = parser.parse_args(argv)

    if args.require_heartbeat:
        from src.factory.heartbeat import read_heartbeat

        pulse = read_heartbeat()
        if not pulse or pulse.get("date") != args.date or not pulse.get("trade_allowed"):
            print(
                "Heartbeat missing, stale, or red for this date. Run "
                "`python -m src.factory.heartbeat` first. No trade, no ledger entry."
            )
            return 1

    config = FactoryConfig(
        tickers=[t.strip().upper() for t in args.tickers.split(",") if t.strip()],
        paper_ledger_path=args.ledger,
    )
    signal_fn: SignalFn
    if args.neutral:
        signal_fn = lambda tickers, as_of: {t: {} for t in tickers}  # noqa: E731
    elif args.local:
        from src.factory.fleet import FleetDispatcher, fleet_signal_fn, parse_fleet_hosts

        dispatcher = FleetDispatcher(parse_fleet_hosts(args.fleet))
        signal_fn = fleet_signal_fn(model_name=args.local_model, dispatcher=dispatcher)
    else:
        signal_fn = default_signal_fn

    try:
        summary = run_daily_session(
            config=config,
            session_date=args.date,
            signal_fn=signal_fn,
            broker_state_path=args.broker_state,
        )
    except ValueError as exc:
        print(f"Session aborted: {exc}")
        return 1
    except Exception as exc:  # noqa: BLE001 - a cron job must exit with a message, not a stack trace
        print(f"Session aborted (data/provider error, nothing was traded or recorded): {exc}")
        return 1
    print(json.dumps(summary, indent=2, default=str))
    if not summary.get("skipped"):
        print(
            f"Paper sessions recorded: {summary['sessions']}. "
            "S6 needs 90+. This is evidence accumulation, not profit."
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
