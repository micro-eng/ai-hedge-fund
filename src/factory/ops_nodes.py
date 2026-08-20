"""Ops nodes for the unified system graph: heartbeat, paper session, IBKR probe.

Paper steps share one in-memory broker snapshot and only write the ledger at
PAPER_LEDGER, so a crash mid-session leaves disk unchanged. LIVE_BROKER is the
sole LiveBroker constructor site. It always raises today.
"""

from __future__ import annotations

import os
from dataclasses import asdict

from src.factory.broker import LiveBroker, LiveBrokerLocked, PaperBroker, append_paper_ledger
from src.factory.config import FactoryConfig, GateStatus
from src.factory.daily import DEFAULT_EMBARGO_DAYS, default_price_fn, default_signal_fn
from src.factory.engine import Order, aggregate_signals, max_shares_for_ticker, rules_portfolio_decide
from src.factory.fleet import parse_fleet_hosts
from src.factory.heartbeat import heartbeat
from src.factory.ibkr import IbkrProbe
from src.factory.live_gate import evaluate_live_gate
from src.factory.state import FactoryState, result


def _config(state: FactoryState) -> FactoryConfig:
    return state["config"]


def _price_fn(state: FactoryState):
    return state.get("price_fn") or default_price_fn


def _signal_fn(state: FactoryState):
    return state.get("signal_fn") or default_signal_fn


def _broker_from_state(state: FactoryState) -> PaperBroker:
    config = _config(state)
    broker = PaperBroker(
        config.broker_state_path,
        cost_model=config.cost_model,
        initial_capital=config.initial_capital,
    )
    snapshot = (state.get("session_work") or {}).get("broker_snapshot")
    if isinstance(snapshot, dict) and "cash" in snapshot:
        broker.state = snapshot
    return broker


def _work(state: FactoryState) -> dict:
    return dict(state.get("session_work") or {})


def heartbeat_node(state: FactoryState) -> FactoryState:
    config = _config(state)
    date = state.get("session_date") or ""
    hosts = state.get("fleet_hosts")
    if hosts is None:
        hosts = parse_fleet_hosts(None)
    pulse_kwargs = {}
    if state.get("fleet_probe") is not None:
        pulse_kwargs["probe"] = state["fleet_probe"]
    payload = heartbeat(
        tickers=config.tickers,
        date=date,
        price_fn=_price_fn(state),
        fleet_hosts=hosts or [],
        out_path=config.heartbeat_path,
        **pulse_kwargs,
    )
    allowed = bool(payload.get("trade_allowed"))
    status = GateStatus.PASS if allowed else GateStatus.FAIL
    findings = [
        f"vendor_ok={payload.get('vendor_ok')} fleet_ok={payload.get('fleet_ok')}",
        "Green heartbeat is required before paper fills or an IBKR probe.",
    ]
    if not allowed:
        findings.append("Red pulse: no PAPER_FILL_OPEN, no LIVE_BROKER this tick.")
    return {
        "heartbeat": payload,
        "trade_allowed": allowed,
        "halted": not allowed and state.get("mode") in {"paper_session", "live_probe"},
        "halt_reason": "" if allowed else "Heartbeat red: vendor or fleet failed. No paper, no live probe.",
        "stage_results": {
            "HEARTBEAT": result("HEARTBEAT", "Vendor and fleet heartbeat", status, findings, [], payload)
        },
    }


def paper_fill_open_node(state: FactoryState) -> FactoryState:
    os.environ.setdefault("FUNDAMENTALS_EMBARGO_DAYS", DEFAULT_EMBARGO_DAYS)
    config = _config(state)
    date = state.get("session_date") or ""
    broker = _broker_from_state(state)
    if broker.state.get("last_session") == date:
        work = {
            "skipped": True,
            "reason": f"Session {date} already recorded.",
            "broker_snapshot": broker.state,
        }
        return {
            "session_work": work,
            "session_result": {"skipped": True, "reason": work["reason"], "date": date},
            "stage_results": {
                "PAPER_FILL_OPEN": result(
                    "PAPER_FILL_OPEN",
                    "Fill pending at next open",
                    GateStatus.PASS,
                    [work["reason"]],
                )
            },
        }

    price_fn = _price_fn(state)
    prices: dict[str, dict[str, float]] = {}
    for ticker in config.tickers:
        prices[ticker] = price_fn(ticker, date)
    benchmark_close = None
    try:
        benchmark_close = price_fn(config.benchmark, date)["close"]
    except Exception:
        benchmark_close = None

    fills = broker.fill_pending({t: p["open"] for t, p in prices.items()}, date)
    work = {
        "skipped": False,
        "prices": prices,
        "benchmark_close": benchmark_close,
        "fills": [asdict(f) for f in fills],
        "broker_snapshot": broker.state,
    }
    return {
        "session_work": work,
        "stage_results": {
            "PAPER_FILL_OPEN": result(
                "PAPER_FILL_OPEN",
                "Fill pending at next open",
                GateStatus.PASS,
                [f"Filled {len(fills)} pending orders at the open, adversely priced."],
                [],
                {"fills": len(fills)},
            )
        },
    }


def signals_node(state: FactoryState) -> FactoryState:
    work = _work(state)
    if work.get("skipped"):
        return {"session_work": work}
    config = _config(state)
    date = state.get("session_date") or ""
    signals = _signal_fn(state)(config.tickers, date)
    work["signals"] = signals
    return {
        "session_work": work,
        "stage_results": {
            "SIGNALS": result(
                "SIGNALS",
                "Persona features",
                GateStatus.PASS,
                ["Analysts produce features. They do not size orders."],
                [],
                {"tickers": len(config.tickers)},
            )
        },
    }


def rules_pm_node(state: FactoryState) -> FactoryState:
    work = _work(state)
    if work.get("skipped"):
        return {"session_work": work}
    config = _config(state)
    date = state.get("session_date") or ""
    broker = _broker_from_state(state)
    prices = work.get("prices") or {}
    signals_by_ticker = work.get("signals") or {}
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
            decision_date=date,
        )
        orders.append(order)
        decisions[ticker] = {
            "action": order.action,
            "quantity": order.quantity,
            "score": aggregated.get("score"),
            "reasoning": order.reasoning,
        }
    work["orders"] = [asdict(o) for o in orders]
    work["decisions"] = decisions
    work["broker_snapshot"] = broker.state
    return {
        "session_work": work,
        "stage_results": {
            "RULES_PM": result(
                "RULES_PM",
                "Rules portfolio manager",
                GateStatus.PASS,
                ["Deterministic sizing only. No LLM quantities."],
                [],
                {"orders": len(orders)},
            )
        },
    }


def queue_orders_node(state: FactoryState) -> FactoryState:
    work = _work(state)
    if work.get("skipped"):
        return {"session_work": work}
    date = state.get("session_date") or ""
    broker = _broker_from_state(state)
    orders = [
        Order(
            ticker=raw["ticker"],
            action=raw["action"],
            quantity=int(raw["quantity"]),
            decision_date=raw["decision_date"],
            signal_price=float(raw["signal_price"]),
            reasoning=raw["reasoning"],
            confidence=float(raw.get("confidence") or 0.0),
        )
        for raw in work.get("orders") or []
    ]
    queued = broker.queue_orders(orders, date)
    work["queued"] = queued
    work["broker_snapshot"] = broker.state
    return {
        "session_work": work,
        "stage_results": {
            "QUEUE_ORDERS": result(
                "QUEUE_ORDERS",
                "Queue for T+1 open",
                GateStatus.PASS,
                [f"Queued {len(queued)} orders. No broker call on the decision bar."],
                [],
                {"queued": len(queued)},
            )
        },
    }


def mark_nav_node(state: FactoryState) -> FactoryState:
    work = _work(state)
    if work.get("skipped"):
        return {"session_work": work}
    broker = _broker_from_state(state)
    prices = work.get("prices") or {}
    nav = broker.nav({t: p["close"] for t, p in prices.items()})
    work["nav"] = nav
    work["broker_snapshot"] = broker.state
    return {
        "session_work": work,
        "paper_nav": nav,
        "benchmark_nav": work.get("benchmark_close") or 0.0,
        "stage_results": {
            "MARK_NAV": result(
                "MARK_NAV",
                "Mark NAV at close",
                GateStatus.PASS,
                [f"NAV {nav:.2f}."],
                [],
                {"nav": nav},
            )
        },
    }


def paper_ledger_node(state: FactoryState) -> FactoryState:
    work = _work(state)
    config = _config(state)
    date = state.get("session_date") or ""
    if work.get("skipped"):
        summary = state.get("session_result") or {"skipped": True, "date": date}
        return {"session_result": summary, "session_work": work}

    broker = _broker_from_state(state)
    from src.factory.engine import Fill

    fills = [Fill(**row) for row in work.get("fills") or []]
    broker.close_session(date)
    broker.save()
    append_paper_ledger(
        config.paper_ledger_path,
        session_date=date,
        fills=fills,
        decisions=work.get("decisions") or {},
        nav=float(work.get("nav") or 0.0),
        benchmark_close=work.get("benchmark_close"),
        sessions=int(broker.state["sessions"]),
    )
    sessions = int(broker.state["sessions"])
    summary = {
        "skipped": False,
        "date": date,
        "fills": len(fills),
        "queued": len(work.get("queued") or []),
        "nav": work.get("nav"),
        "sessions": sessions,
        "benchmark_close": work.get("benchmark_close"),
    }
    work["broker_snapshot"] = broker.state
    return {
        "session_work": work,
        "session_result": summary,
        "paper_sessions": sessions,
        "stage_results": {
            "PAPER_LEDGER": result(
                "PAPER_LEDGER",
                "Append S6 ledger",
                GateStatus.PASS,
                [
                    f"Paper sessions recorded: {sessions}. S6 needs {config.gates.min_paper_days}+.",
                    "This is evidence accumulation, not profit.",
                ],
                [],
                summary,
            )
        },
    }


def ralph_tick_node(state: FactoryState) -> FactoryState:
    follow = bool(state.get("follow_research_tick"))
    findings = (
        ["Ops tick done. One research cycle through BOOT is next."]
        if follow
        else ["Ops tick done. Research tick skipped this invoke."]
    )
    return {
        "stage_results": {
            "RALPH_TICK": result("RALPH_TICK", "Hand off to research tick", GateStatus.PASS, findings)
        }
    }


def live_broker_node(state: FactoryState) -> FactoryState:
    """Sole constructor site for LiveBroker. Probe is read-only. No orders."""
    config = _config(state)
    live_gate = evaluate_live_gate(
        memory_dir=config.memory_dir,
        gates=config.gates,
        stage_results=state.get("stage_results"),
        paper_ledger_path=config.paper_ledger_path,
    )
    probe = IbkrProbe()
    tickers = config.tickers
    probe_result = {
        "connect": probe.connect(),
        "contracts": [probe.qualify_contract(symbol) for symbol in tickers],
        "account": probe.account_summary(),
        "orders": None,
        "locked": True,
        "lock_reason": "",
    }
    try:
        # Wiring point: a future reviewed adapter replaces LiveBroker, still
        # constructed only here, still refused until live_gate["unlocked"].
        LiveBroker(gates=config.gates)
    except LiveBrokerLocked as exc:
        probe_result["lock_reason"] = str(exc)
        probe_result["locked"] = True
    if "place_order" in probe_result["connect"] or probe_result.get("orders"):
        raise RuntimeError("live_probe produced order fields. That is a bug, not a feature.")

    findings = [
        "LIVE_BROKER is the IBKR wiring point. It does not send orders.",
        f"s6_pass={live_gate['s6_pass']} loss_acceptance={live_gate['loss_acceptance']} "
        f"notional_cap={live_gate['notional_cap']} reviewed_adapter={live_gate['reviewed_adapter']}",
        probe_result["lock_reason"] or "LiveBrokerLocked (expected).",
    ]
    return {
        "live_gate": live_gate,
        "probe_result": probe_result,
        "halted": True,
        "halt_reason": probe_result["lock_reason"],
        "stage_results": {
            "LIVE_BROKER": result(
                "LIVE_BROKER",
                "IBKR wiring point (locked)",
                GateStatus.BLOCKED if not live_gate["unlocked"] else GateStatus.FAIL,
                findings,
                [
                    "Keep accumulating S6 paper sessions.",
                    "Do not add ibkr_live.py until S6 pass, written loss acceptance, and a reviewed PR.",
                ],
                live_gate,
            )
        },
    }


def entry_node(state: FactoryState) -> FactoryState:
    mode = state.get("mode") or "research_tick"
    return {
        "mode": mode,
        "current_stage": state.get("current_stage") or "S0",
        "follow_research_tick": bool(state.get("follow_research_tick")),
    }
