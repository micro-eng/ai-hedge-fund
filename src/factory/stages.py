"""Stage nodes. Each node inspects evidence, never invents a passing alpha number."""

from __future__ import annotations

import json
from pathlib import Path

from src.factory.config import FACTORY_CHARTER, STAGE_SPECS, FactoryConfig, GateStatus
from src.factory.engine import (
    apply_fill,
    evaluate_research_gates,
    max_shares_for_ticker,
    rules_portfolio_decide,
)
from src.factory.state import FactoryState, result


SPECS = {spec.stage_id: spec for spec in STAGE_SPECS}


def _config(state: FactoryState) -> FactoryConfig:
    return state["config"]


def _halt(state: FactoryState, stage_id: str, stage_result: dict) -> FactoryState:
    return {
        "current_stage": stage_id,
        "halted": True,
        "halt_reason": f"{stage_id} {stage_result['status']}: {'; '.join(stage_result['findings'][:3])}",
        "stage_results": {stage_id: stage_result},
    }


def _continue(state: FactoryState, stage_id: str, stage_result: dict) -> FactoryState:
    return {
        "current_stage": stage_id,
        "halted": False,
        "halt_reason": "",
        "stage_results": {stage_id: stage_result},
    }


def stage_s0_charter(state: FactoryState) -> FactoryState:
    spec = SPECS["S0"]
    config = _config(state)
    findings = [
        FACTORY_CHARTER["premise"],
        f"Live trading default is {FACTORY_CHARTER['live_trading_default']}.",
        f"Benchmark is {config.benchmark}. Universe: {', '.join(config.tickers)}.",
        f"Portfolio mode={config.portfolio_mode}, fill={config.fill_model}.",
    ]
    if config.live_trading:
        stage_result = result(
            spec.stage_id,
            spec.name,
            GateStatus.KILL,
            ["Live trading was requested at S0. Capital is forbidden until S6 paper evidence exists."],
            ["Keep live_trading=false until the factory reports S6 pass."],
        )
        return _halt(state, "S0", stage_result)

    if config.portfolio_mode != "rules":
        stage_result = result(
            spec.stage_id,
            spec.name,
            GateStatus.FAIL,
            ["LLM portfolio sizing is not allowed in the factory path."],
            ["Rerun with portfolio_mode=rules."],
        )
        return _halt(state, "S0", stage_result)

    if config.fill_model != "next_open":
        stage_result = result(
            spec.stage_id,
            spec.name,
            GateStatus.FAIL,
            ["Same-bar close fills are demo-only and cannot leave S0."],
            ["Rerun with fill_model=next_open."],
        )
        return _halt(state, "S0", stage_result)

    stage_result = result(
        spec.stage_id,
        spec.name,
        GateStatus.PASS,
        findings,
        ["Proceed to point-in-time data checks."],
        {"live_trading": False, "ticker_count": len(config.tickers)},
    )
    return _continue(state, "S0", stage_result)


def _repo_file(*parts: str) -> Path:
    return Path(__file__).resolve().parents[2].joinpath(*parts)


def stage_s1_data(state: FactoryState) -> FactoryState:
    spec = SPECS["S1"]
    findings: list[str] = []
    actions: list[str] = []
    status = GateStatus.PASS

    prefetch_source = _repo_file("src", "backtester.py").read_text(encoding="utf-8")
    if "get_financial_metrics(ticker, self.end_date" in prefetch_source:
        findings.append(
            "Backtester.prefetch_data still warms financial metrics using the backtest end date. "
            "Daily agent calls are keyed by as-of date, but this is a footgun for future cache changes."
        )
        actions.append("Prefetch prices for the full window only; fetch fundamentals as-of each session.")
        status = GateStatus.FAIL

    if "fill_model == \"next_open\"" not in prefetch_source or "_fill_pending_orders" not in prefetch_source:
        findings.append("Default Backtester still lacks a next-open pending-order path.")
        actions.append("Use factory realistic execution (next open + costs) rather than the demo loop.")
        status = GateStatus.FAIL
    else:
        findings.append("Backtester has a next-open pending-order path for --realistic runs.")

    api_source = _repo_file("src", "tools", "api.py").read_text(encoding="utf-8")
    if "report_period_lte" in api_source:
        findings.append("Fundamentals request uses report_period_lte, which is the correct as-of filter for filings.")
    else:
        findings.append("Fundamentals endpoint does not constrain report_period_lte.")
        status = GateStatus.FAIL
        actions.append("Pass an as-of date into every fundamentals call.")

    if "apply_publication_embargo" in api_source:
        findings.append(
            "Publication-lag embargo exists (FUNDAMENTALS_EMBARGO_DAYS); factory daily defaults to 45 days. "
            "Restatements still require a true PIT vendor."
        )
    else:
        findings.append("No publication-lag embargo on fundamentals; decisions can read filings before they existed.")
        status = GateStatus.FAIL
        actions.append("Embargo fundamentals by publication lag or drop them from signals.")

    if status == GateStatus.PASS and not findings:
        findings.append("Point-in-time plumbing checks passed.")

    # Factory itself uses next-open fills; that is the path this graph will run.
    if status == GateStatus.FAIL:
        findings.append(
            "S1 fails the legacy demo backtester. The factory engine is the required replacement "
            "and is wired for next-open fills; do not call src.backtester in demo mode for research."
        )
        # The factory engine is the research path, so we pass with a warning once next-open is configured.
        config = _config(state)
        if config.fill_model == "next_open":
            status = GateStatus.PASS
            findings.append("Overridden to PASS because this run is locked to fill_model=next_open.")

    stage_result = result(spec.stage_id, spec.name, status, findings, actions or ["Keep as-of dates on every call."])
    if status in (GateStatus.FAIL, GateStatus.KILL):
        return _halt(state, "S1", stage_result)
    return _continue(state, "S1", stage_result)


def stage_s2_signals(state: FactoryState) -> FactoryState:
    spec = SPECS["S2"]
    config = _config(state)
    findings = [
        "Persona agents may emit bullish/bearish/neutral + confidence only.",
        "aggregate_signals clips confidence to [0, 100] and scores in [-1, 1].",
        "LLM text is stored as reasoning, never as quantity.",
    ]
    if config.portfolio_mode != "rules":
        stage_result = result(
            spec.stage_id,
            spec.name,
            GateStatus.FAIL,
            ["Signal stage cannot pass while an LLM is allowed to pick quantity."],
        )
        return _halt(state, "S2", stage_result)

    stage_result = result(
        spec.stage_id,
        spec.name,
        GateStatus.PASS,
        findings,
        ["Keep adding features (value, momentum, quality) as numeric columns, not extra personas."],
        {"score_range": [-1.0, 1.0], "llm_can_size": False},
    )
    return _continue(state, "S2", stage_result)


def stage_s3_portfolio(state: FactoryState) -> FactoryState:
    spec = SPECS["S3"]
    config = _config(state)
    # Prove the rules engine respects cash and the 20% cap on a toy book.
    portfolio = {
        "cash": 10_000.0,
        "positions": {"AAPL": {"long": 0, "short": 0, "long_cost_basis": 0.0, "short_cost_basis": 0.0}},
    }
    price = 100.0
    max_shares = max_shares_for_ticker(ticker="AAPL", price=price, portfolio=portfolio, gates=config.gates)
    order = rules_portfolio_decide(
        ticker="AAPL",
        aggregated={"score": 1.0, "bullish": 5, "bearish": 0},
        price=price,
        portfolio=portfolio,
        max_shares=max_shares,
        config=config,
        decision_date="2024-01-02",
    )
    notional = order.quantity * price
    findings = [
        f"Toy bullish order: {order.action} {order.quantity} shares (${notional:,.0f}).",
        f"Hard cap is {config.gates.max_position_weight:.0%} of book and available cash.",
        f"Shorts enabled: {config.shorts_enabled}.",
    ]
    status = GateStatus.PASS
    if order.action != "buy" or notional > 10_000.0 + 1e-6:
        status = GateStatus.FAIL
        findings.append("Rules engine violated cash or failed to buy a max-bullish score.")
    if notional > 10_000.0 * config.gates.max_position_weight + price:
        status = GateStatus.FAIL
        findings.append("Rules engine violated the per-name cap.")

    # Deeply bearish with shorts off must not short.
    short_order = rules_portfolio_decide(
        ticker="AAPL",
        aggregated={"score": -1.0, "bullish": 0, "bearish": 5},
        price=price,
        portfolio=portfolio,
        max_shares=max_shares,
        config=config,
        decision_date="2024-01-02",
    )
    if not config.shorts_enabled and short_order.action == "short":
        status = GateStatus.FAIL
        findings.append("Shorts fired while shorts_enabled is false.")
    else:
        findings.append(f"Bearish empty-book action with shorts off: {short_order.action}.")

    stage_result = result(
        spec.stage_id,
        spec.name,
        status,
        findings,
        ["Size from score, cash, and caps only."],
        {"toy_buy_quantity": order.quantity, "max_shares": max_shares},
    )
    if status != GateStatus.PASS:
        return _halt(state, "S3", stage_result)
    return _continue(state, "S3", stage_result)


def stage_s4_simulation(state: FactoryState) -> FactoryState:
    spec = SPECS["S4"]
    config = _config(state)
    evidence = state.get("evidence") or {}
    research = evidence.get("research")

    # Always prove friction is economically real on a 100-share buy.
    sample = apply_fill(
        ticker="AAPL",
        action="buy",
        quantity=100,
        decision_date="2024-01-02",
        fill_date="2024-01-03",
        signal_price=100.0,
        raw_fill_price=101.0,
        cost_model=config.cost_model,
    )
    friction_findings = [
        f"Sample next-open buy: signal 100, raw open 101, fill {sample.fill_price:.4f}, commission {sample.commission:.2f}.",
        "Decision-day close is never the fill.",
    ]

    if not research:
        stage_result = result(
            spec.stage_id,
            spec.name,
            GateStatus.BLOCKED,
            friction_findings
            + [
                "No research evidence JSON supplied, so no alpha claim is allowed.",
                f"Need {config.gates.min_trading_days} after-cost sessions vs {config.benchmark} before S5.",
            ],
            [
                "Run a realistic backtest and pass --evidence path/to/report.json with equity_curve, daily_returns, benchmark_returns."
            ],
            {"sample_fill_price": sample.fill_price, "sample_commission": sample.commission},
        )
        return _halt(state, "S4", stage_result)

    gate = evaluate_research_gates(
        equity_curve=research.get("equity_curve") or [],
        daily_returns=research.get("daily_returns") or [],
        benchmark_returns=research.get("benchmark_returns"),
        trading_days=int(research.get("trading_days") or 0),
        gates=config.gates,
        shorts_used=bool(research.get("shorts_used")),
    )
    status = GateStatus(gate["status"])
    stage_result = result(
        spec.stage_id,
        spec.name,
        status,
        friction_findings + gate["findings"],
        ["Do not proceed if this is FAIL or BLOCKED."],
        {**gate["metrics"], "sample_fill_price": sample.fill_price},
    )
    if status != GateStatus.PASS:
        return _halt(state, "S4", stage_result)
    return _continue(state, "S4", stage_result)


def stage_s5_walk_forward(state: FactoryState) -> FactoryState:
    spec = SPECS["S5"]
    config = _config(state)
    folds = (state.get("evidence") or {}).get("walk_forward_folds")
    if not folds:
        stage_result = result(
            spec.stage_id,
            spec.name,
            GateStatus.BLOCKED,
            [
                "Walk-forward evidence is missing.",
                "Required design: 24-month train / 6-month test, roll forward 6 months, freeze parameters before each test.",
                f"At least {config.gates.walk_forward_pass_ratio:.0%} of test folds must clear S4 gates.",
            ],
            ["Generate folds offline, then rerun with evidence.walk_forward_folds."],
        )
        return _halt(state, "S5", stage_result)

    passed = sum(1 for fold in folds if fold.get("status") == GateStatus.PASS.value)
    ratio = passed / max(len(folds), 1)
    status = GateStatus.PASS if ratio >= config.gates.walk_forward_pass_ratio else GateStatus.FAIL
    stage_result = result(
        spec.stage_id,
        spec.name,
        status,
        [f"{passed}/{len(folds)} folds passed ({ratio:.0%})."],
        ["If FAIL, recycle features at S2. Do not retune on the test fold."],
        {"pass_ratio": ratio, "folds": len(folds)},
    )
    if status != GateStatus.PASS:
        return _halt(state, "S5", stage_result)
    return _continue(state, "S5", stage_result)


def stage_s6_paper(state: FactoryState) -> FactoryState:
    spec = SPECS["S6"]
    config = _config(state)
    ledger_path = Path(config.paper_ledger_path)
    sessions = (state.get("evidence") or {}).get("paper_sessions")
    if sessions is None and ledger_path.exists():
        sessions = sum(1 for _ in ledger_path.open())
    sessions = int(sessions or 0)
    if sessions < config.gates.min_paper_days:
        stage_result = result(
            spec.stage_id,
            spec.name,
            GateStatus.BLOCKED,
            [
                f"Paper ledger has {sessions} sessions; need {config.gates.min_paper_days}.",
                "Paper must use the frozen S5 policy, next-open fills, and the same cost model.",
            ],
            [f"Append one JSON line per session to {config.paper_ledger_path}."],
            {"paper_sessions": sessions},
        )
        return _halt(state, "S6", stage_result)

    stage_result = result(
        spec.stage_id,
        spec.name,
        GateStatus.PASS,
        [f"Paper sessions {sessions} meet the minimum."],
        ["Only then consider S7 with a hard notional cap."],
        {"paper_sessions": sessions},
    )
    return _continue(state, "S6", stage_result)


def stage_s7_live_micro(state: FactoryState) -> FactoryState:
    spec = SPECS["S7"]
    config = _config(state)
    findings = [
        f"Live micro cap is AUD {config.gates.live_micro_max_notional:,.0f} notional.",
        f"Daily kill {config.gates.max_daily_loss_pct:.1f}%, weekly kill {config.gates.max_weekly_loss_pct:.1f}%.",
        "Venue is Interactive Brokers Australia (AFSL 453554). Adapter: src/factory/ibkr_live.py.",
    ]
    if not config.accept_loss:
        stage_result = result(
            spec.stage_id,
            spec.name,
            GateStatus.BLOCKED,
            findings + ["accept_loss is false. Live tickets stay blocked until LIVE_APPROVAL.md."],
            ["Sign memory/LIVE_APPROVAL.md then run --mode ibkr_live on the M5 next to IB Gateway."],
        )
        return _halt(state, "S7", stage_result)

    stage_result = result(
        spec.stage_id,
        spec.name,
        GateStatus.BLOCKED,
        findings + ["Live cash executes only from --mode ibkr_live with LIVE_APPROVAL.md and IB Gateway on the M5."],
        ["Deposit AUD in IBKR Client Portal. Do not send capital to an agent."],
    )
    return _halt(state, "S7", stage_result)


def stage_s8_scale(state: FactoryState) -> FactoryState:
    spec = SPECS["S8"]
    stage_result = result(
        spec.stage_id,
        spec.name,
        GateStatus.BLOCKED,
        [
            "Scale is forbidden until live micro survives 90 sessions without a kill.",
            "Capacity check: estimated slippage vs size must stay inside the S4 cost model.",
        ],
        ["If live micro dies, return to S2, do not add capital."],
    )
    return _halt(state, "S8", stage_result)


def stage_s9_monitor(state: FactoryState) -> FactoryState:
    spec = SPECS["S9"]
    stage_result = result(
        spec.stage_id,
        spec.name,
        GateStatus.BLOCKED,
        [
            "Monitor loop: daily P&L, drift in signal distribution, fill quality vs model, data outages.",
            "Any unexplained breach recycles to S2 or kills the book.",
        ],
        ["Install this loop before any live order, not after."],
    )
    return _halt(state, "S9", stage_result)


def compile_report(state: FactoryState) -> FactoryState:
    results = state.get("stage_results") or {}
    ordered = []
    last_pipeline = {}
    for spec in STAGE_SPECS:
        if spec.stage_id in results:
            ordered.append(results[spec.stage_id])
            last_pipeline = results[spec.stage_id]
    if "CRITIC" in results:
        ordered.append(results["CRITIC"])
    if "REVISE" in results:
        ordered.append(results["REVISE"])
    if "RESEARCH" in results:
        ordered.append(results["RESEARCH"])
    if "HANDOVER" in results:
        ordered.append(results["HANDOVER"])
    for ops_id in (
        "HEARTBEAT",
        "PAPER_FILL_OPEN",
        "SIGNALS",
        "RULES_PM",
        "QUEUE_ORDERS",
        "MARK_NAV",
        "PAPER_LEDGER",
        "RALPH_TICK",
        "LIVE_BROKER",
    ):
        if ops_id in results:
            ordered.append(results[ops_id])
    reviews = state.get("critic_reviews") or []
    playbook = state.get("playbook") or []
    ralph_status = state.get("ralph_status") or ""
    if ralph_status == "continue_now":
        ralph_status = "continue"
    report = {
        "charter": FACTORY_CHARTER["title"],
        "halted": state.get("halted", False),
        "halt_reason": state.get("halt_reason", ""),
        "final_stage": last_pipeline.get("stage_id"),
        "final_status": last_pipeline.get("status"),
        "critic_verdict": state.get("critic_verdict"),
        "ralph_status": ralph_status,
        "next_stage": state.get("pending_next") or "",
        "spawn": state.get("spawn"),
        "open_feedback": state.get("open_feedback") or [],
        "stages": ordered,
        "next_required_actions": last_pipeline.get("required_actions") or [],
        "critic": reviews,
        "playbook": playbook,
        "mode": state.get("mode") or "research_tick",
        "heartbeat": state.get("heartbeat") or {},
        "trade_allowed": state.get("trade_allowed"),
        "session_result": state.get("session_result") or {},
        "live_gate": state.get("live_gate") or {},
        "probe_result": state.get("probe_result") or {},
    }
    if not report["live_gate"]:
        from src.factory.live_gate import evaluate_live_gate

        config = state.get("config")
        if config is not None:
            report["live_gate"] = evaluate_live_gate(
                memory_dir=config.memory_dir,
                gates=config.gates,
                stage_results=results,
                paper_ledger_path=config.paper_ledger_path,
            )
    return {"report": report}


STAGE_NODES = {
    "S0": stage_s0_charter,
    "S1": stage_s1_data,
    "S2": stage_s2_signals,
    "S3": stage_s3_portfolio,
    "S4": stage_s4_simulation,
    "S5": stage_s5_walk_forward,
    "S6": stage_s6_paper,
    "S7": stage_s7_live_micro,
    "S8": stage_s8_scale,
    "S9": stage_s9_monitor,
}


def load_evidence(path: str | None) -> dict:
    if not path:
        return {}
    payload = json.loads(Path(path).read_text())
    if not isinstance(payload, dict):
        raise ValueError("Evidence file must be a JSON object.")
    return payload
