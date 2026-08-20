"""Ops nodes for the unified system graph: heartbeat, paper session, IBKR AU."""

from __future__ import annotations

import os
from dataclasses import asdict
from pathlib import Path

from src.factory.broker import LiveBroker, LiveBrokerLocked, PaperBroker, append_paper_ledger
from src.factory.config import FactoryConfig, GateStatus
from src.factory.daily import DEFAULT_EMBARGO_DAYS, default_price_fn, default_signal_fn
from src.factory.engine import Order, aggregate_signals, max_shares_for_ticker, rules_portfolio_decide
from src.factory.fleet import parse_fleet_hosts
from src.factory.heartbeat import heartbeat
from src.factory.ibkr import IbkrProbe
from src.factory.ibkr_live import IbkrAustraliaBroker, default_client
from src.factory.live_gate import evaluate_live_gate
from src.factory.risk import BookRisk, RiskRejected
from src.factory.state import FactoryState, result
from src.factory.strategies import overlay_from_score
from src.hive.bus import HiveBus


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
        shorts_enabled=config.shorts_enabled,
        currency=getattr(config, "currency", "AUD"),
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
        "halted": not allowed and state.get("mode") in {"paper_session", "live_probe", "ibkr_paper", "ibkr_live"},
        "halt_reason": "" if allowed else "Heartbeat red: vendor or fleet failed. No paper, no IBKR session.",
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
    tickets: list[dict] = []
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
        long_shares = int(portfolio.get("positions", {}).get(ticker, {}).get("long") or 0)
        quote = (work.get("option_quotes") or {}).get(ticker)
        try:
            overlays = overlay_from_score(
                ticker=ticker,
                score=float(aggregated.get("score") or 0.0),
                price=close,
                long_shares=long_shares + (order.quantity if order.action == "buy" else 0),
                risk=BookRisk(
                    max_live_notional_aud=config.gates.live_micro_max_notional,
                    shorts_enabled=config.shorts_enabled,
                    max_option_premium_aud=config.gates.max_option_premium_aud,
                    max_short_notional_aud=config.gates.max_short_notional_aud,
                ),
                call_quote=quote,
            )
        except RiskRejected:
            overlays = []
        tickets.extend(overlays)
    work["orders"] = [asdict(o) for o in orders]
    work["tickets"] = tickets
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
    hive_root = getattr(config, "hive_bus_path", "data/hive")
    if config.persist_memory or Path(hive_root).exists():
        try:
            HiveBus(hive_root).publish(
                "paper_session",
                {
                    "date": date,
                    "nav": work.get("nav"),
                    "currency": getattr(config, "currency", "AUD"),
                    "fills": [asdict(f) for f in fills],
                    "decisions": work.get("decisions") or {},
                },
            )
        except OSError:
            pass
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
    """IBKR Australia node. live_probe never orders; ibkr_paper/ibkr_live can."""
    config = _config(state)
    mode = state.get("mode") or "live_probe"
    live_gate = evaluate_live_gate(
        memory_dir=config.memory_dir,
        gates=config.gates,
        stage_results=state.get("stage_results"),
        paper_ledger_path=config.paper_ledger_path,
        mode=mode,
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
        "tickets": [],
    }

    if mode == "live_probe":
        try:
            LiveBroker(gates=config.gates)
        except LiveBrokerLocked as exc:
            probe_result["lock_reason"] = str(exc)
            probe_result["locked"] = True
        findings = [
            "live_probe is inspection only. Paper money: --mode ibkr_paper. Real AUD: --mode ibkr_live.",
            f"paper_ready={live_gate['paper_ready']} live_ready={live_gate['live_ready']} "
            f"loss_acceptance={live_gate['loss_acceptance']} adapter={live_gate['reviewed_adapter']}",
            probe_result["lock_reason"],
        ]
        return {
            "live_gate": live_gate,
            "probe_result": probe_result,
            "halted": True,
            "halt_reason": probe_result["lock_reason"],
            "stage_results": {
                "LIVE_BROKER": result(
                    "LIVE_BROKER",
                    "IBKR Australia probe (no orders)",
                    GateStatus.BLOCKED,
                    findings,
                    ["Open IB Gateway on the M5, then run ibkr_paper or ibkr_live."],
                    live_gate,
                )
            },
        }

    if not live_gate["unlocked"]:
        reason = (
            "ibkr_live needs memory/LIVE_APPROVAL.md accepting total AUD loss."
            if mode == "ibkr_live"
            else "IBKR paper gate is closed (adapter or notional cap)."
        )
        probe_result["lock_reason"] = reason
        return {
            "live_gate": live_gate,
            "probe_result": probe_result,
            "halted": True,
            "halt_reason": reason,
            "stage_results": {
                "LIVE_BROKER": result(
                    "LIVE_BROKER",
                    "IBKR Australia session blocked",
                    GateStatus.BLOCKED,
                    [reason],
                    ["Sign memory/LIVE_APPROVAL.md for live AUD. Paper needs only the adapter + cap."],
                    live_gate,
                )
            },
        }

    client = state.get("ibkr_client") or default_client()
    paper = mode != "ibkr_live"
    broker = IbkrAustraliaBroker(
        paper=paper,
        client=client,
        risk=BookRisk(
            max_live_notional_aud=config.gates.live_micro_max_notional,
            shorts_enabled=config.shorts_enabled,
            max_option_premium_aud=config.gates.max_option_premium_aud,
            max_short_notional_aud=config.gates.max_short_notional_aud,
        ),
        transmit=state.get("ibkr_transmit"),
    )
    try:
        connection = broker.connect()
    except Exception as exc:  # noqa: BLE001
        reason = f"IB Gateway connect failed: {exc}"
        probe_result["lock_reason"] = reason
        return {
            "live_gate": live_gate,
            "probe_result": probe_result,
            "halted": True,
            "halt_reason": reason,
            "stage_results": {
                "LIVE_BROKER": result(
                    "LIVE_BROKER",
                    "IBKR Australia session blocked",
                    GateStatus.FAIL,
                    [reason],
                    ["Log into IB Gateway on the M5 (paper 4002 / live 4001) and retry."],
                    live_gate,
                )
            },
        }
    date = state.get("session_date") or ""
    price_fn = _price_fn(state)
    prices: dict[str, dict[str, float]] = {}
    for ticker in config.tickers:
        try:
            prices[ticker] = price_fn(ticker, date)
        except Exception as exc:  # noqa: BLE001
            prices[ticker] = {"open": 0.0, "close": 0.0, "error": str(exc)}
    signals = _signal_fn(state)(config.tickers, date)
    hive_features = {}
    hive_root = getattr(config, "hive_bus_path", "data/hive")
    if Path(hive_root).exists():
        try:
            hive_features = HiveBus(hive_root).hive_features()
        except OSError:
            hive_features = {}
    tickets: list[dict] = []
    decisions: dict[str, dict] = {}
    for ticker in config.tickers:
        close = float((prices.get(ticker) or {}).get("close") or 0.0)
        merged = dict(signals.get(ticker) or {})
        if hive_features.get(ticker):
            merged.update(hive_features[ticker])
        aggregated = aggregate_signals(merged)
        order = rules_portfolio_decide(
            ticker=ticker,
            aggregated=aggregated,
            price=close,
            portfolio={"cash": float(connection.get("nav_aud") or config.initial_capital), "positions": {}},
            max_shares=max_shares_for_ticker(
                ticker=ticker,
                price=close,
                portfolio={"cash": float(connection.get("nav_aud") or config.initial_capital), "positions": {}},
                gates=config.gates,
            ),
            config=config,
            decision_date=date,
        )
        decisions[ticker] = {
            "action": order.action,
            "quantity": order.quantity,
            "score": aggregated.get("score"),
            "reasoning": order.reasoning,
        }
        if order.action != "hold" and order.quantity > 0:
            tickets.append(
                {
                    "ticker": ticker,
                    "action": order.action,
                    "quantity": order.quantity,
                    "signal_price": close,
                    "sec_type": "STK",
                    "strategy": "rules_equity",
                    "reasoning": order.reasoning,
                }
            )
        quote = (state.get("option_quotes") or {}).get(ticker)
        try:
            tickets.extend(
                overlay_from_score(
                    ticker=ticker,
                    score=float(aggregated.get("score") or 0.0),
                    price=close,
                    long_shares=0,
                    risk=broker.risk,
                    call_quote=quote,
                )
            )
        except RiskRejected:
            pass

    submitted = []
    rejected = []
    positions: dict = {}
    for ticket in tickets:
        try:
            submitted.append(broker.place_ticket(ticket, positions=positions))
            if ticket["action"] == "buy":
                pos = positions.setdefault(ticket["ticker"], {"long": 0, "short": 0})
                pos["long"] += int(ticket["quantity"])
        except RiskRejected as exc:
            rejected.append({"ticket": ticket, "reason": str(exc)})

    hive_root = getattr(config, "hive_bus_path", "data/hive")
    if config.persist_memory or Path(hive_root).exists() or state.get("ibkr_client") is not None:
        try:
            HiveBus(hive_root).publish(
                "ibkr_session",
                {
                    "mode": mode,
                    "date": date,
                    "paper": paper,
                    "transmit": broker.transmit,
                    "submitted": submitted,
                    "rejected": rejected,
                    "nav_aud": connection.get("nav_aud"),
                    "currency": "AUD",
                },
            )
        except OSError:
            pass

    probe_result.update(
        {
            "connect": connection,
            "orders": submitted,
            "tickets": submitted,
            "rejected": rejected,
            "locked": False,
            "lock_reason": "",
        }
    )
    findings = [
        f"{mode}: connected to IBKR Australia ({'paper' if paper else 'LIVE AUD'}).",
        f"Submitted {len(submitted)} tickets, rejected {len(rejected)} on BookRisk.",
        f"Transmit={broker.transmit}. Live cash also needs IBKR_TRANSMIT=1 on the M5.",
    ]
    return {
        "live_gate": live_gate,
        "probe_result": probe_result,
        "session_result": {
            "date": date,
            "submitted": len(submitted),
            "rejected": len(rejected),
            "paper": paper,
            "transmit": broker.transmit,
            "decisions": decisions,
        },
        "halted": False,
        "halt_reason": "",
        "stage_results": {
            "LIVE_BROKER": result(
                "LIVE_BROKER",
                "IBKR Australia session",
                GateStatus.PASS,
                findings,
                [],
                {"submitted": len(submitted), "rejected": len(rejected), "paper": paper},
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
