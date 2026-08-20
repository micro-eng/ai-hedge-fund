"""Harsh critic: red-teams planning and execution, then forces alternative hypotheses.

The critic is not a cheerleader. A plumbing PASS is treated as a confession that
no edge has been shown. A numeric PASS without competing explanations is rejected.
"""

from __future__ import annotations

from src.factory.config import STAGE_SPECS, FactoryConfig, GateStatus

SPECS = {spec.stage_id: spec for spec in STAGE_SPECS}

# At least this many competing explanations must exist before S4+ may proceed.
MIN_ALTERNATIVES = 3

STAGE_ATTACKS = {
    "S0": [
        "You wrote a charter. That is paperwork, not a process. Anyone can set live_trading=false and still intend to ignore it.",
        "AAPL/MSFT/NVDA is not a universe. It is the last decade's winners. If this 'works' you have measured mega-cap beta and labeled it skill.",
        "Refusing a money-printer slogan is cheap. Prove you will not loosen Sharpe, costs, or the 20% cap the first time a curve looks pretty.",
    ],
    "S1": [
        "report_period_lte is not point-in-time. Restatements, filing embargoes, and vendor revisions still leak.",
        "Next-open fills do not save you if the signal used today's close and today's close already embeds the news you think you are predicting.",
        "Survivorship is unaddressed. Names that died, halted, or were acquired never enter this toy book.",
    ],
    "S2": [
        "Averaging Buffett and Wood is committee-by-cosplay. Opposing personas do not cancel into truth; they cancel into mush.",
        "Confidence from an LLM is not a probability. It is a writing style. You are weighting verbosity.",
        "There is still no feature that is not in an undergrad textbook: ROE, leverage, momentum labels, 'sentiment'. Priced. Next.",
    ],
    "S3": [
        "A 20% cap on three names is 33% concentration with extra steps. Diversification theater.",
        "Turnover is free in the rules engine. LLM mood swings will churn you into the spread.",
        "Shorts-off is a moral pose unless you also refuse to treat 'hold cash' as a market-timing call.",
    ],
    "S4": [
        "One equity curve is a lottery ticket. Sharpe is not a license; it is a function of how many stories you tried.",
        "If costs were not stressed at 2x, you optimized for a kind broker who does not exist.",
        "Beating SPY with NVDA in the book is not alpha. Residualize or sit down.",
        "No deflated Sharpe, no multiple-testing haircut, no claim.",
    ],
    "S5": [
        "Walk-forward that you designed after seeing the answer is still in-sample. Freeze the code hash per fold or it is fan fiction.",
        "A 60% fold pass rate is a coin with lipstick if folds share a single bull regime.",
        "If you retuned after a failed fold, the test is dead. Start over.",
    ],
    "S6": [
        "Paper P&L that hugs the sim is usually a bug in the ledger, not validation.",
        "90 sessions is one earnings season. That is not out-of-sample; that is a mood.",
        "If you could not get fills at the modeled spread, the sim was a bedtime story.",
    ],
    "S7": [
        "Live micro is how people launder a gambling itch through a YAML file. $1,000 still trains the wrong muscle: checking P&L.",
        "A human confirm that always clicks yes is not a control. It is a ritual.",
        "No broker in this repo is a feature. Do not 'just add Alpaca' because the critic is 'mean'.",
    ],
    "S8": [
        "Size is a different strategy. Your 10 bps slippage assumption dies at the first real clip.",
        "If live Sharpe fell while notional rose, you already got the capacity answer. Stop.",
    ],
    "S9": [
        "A monitor you do not look at is not a monitor. Name the human and the page that wakes them.",
        "Drift tests after you already lost money are autopsies. Wire them before S7.",
    ],
}

STAGE_ALTERNATIVES = {
    "S0": [
        {"id": "winner_universe", "claim": "The charter's ticker list is clustered mega-cap beta, not a research universe.", "test": "Replace the book with a random mid-cap sample and a sector-neutral sample before any S4 claim."},
        {"id": "rule_override_risk", "claim": "The operator will disable rules-PM or next-open fills when bored.", "test": "Treat any config change as a new strategy; reset evidence to empty."},
        {"id": "charter_as_marketing", "claim": "The disclaimer exists to soothe, not to constrain.", "test": "Kill the run if live_trading, llm PM, or same-bar fills appear anywhere in the call stack."},
    ],
    "S1": [
        {"id": "restatement_leak", "claim": "TTM metrics at date T include later restatements.", "test": "Use a PIT vendor snapshot; if unavailable, drop fundamentals."},
        {"id": "filing_delay", "claim": "report_period_lte still lets you trade before the 10-Q was readable.", "test": "Lag filings by the SEC publication timestamp, not the period end."},
        {"id": "survivorship", "claim": "Dead names never appear, inflating every historical score.", "test": "Point-in-time membership of the index, including delists."},
    ],
    "S2": [
        {"id": "llm_style_weight", "claim": "Confidence is prose, not forecast quality.", "test": "Ablate confidence; use only direction counts. If results change, the score is junk."},
        {"id": "persona_beta", "claim": "Bullish personas load on growth/momentum; bearish on value. You reinvented factors.", "test": "Regress the score on HML/MOM/QMJ; trade only the residual."},
        {"id": "no_unique_data", "claim": "Public 10-K arithmetic cannot be an edge in 2026.", "test": "Name one series a competent fund does not already have. If you cannot, halt."},
    ],
    "S3": [
        {"id": "hidden_concentration", "claim": "Name caps hide factor and sector concentration.", "test": "Report gross sector and factor exposure every session."},
        {"id": "churn", "claim": "Unpenalized turnover donates the book to market makers.", "test": "Add a turnover budget; kill trades that exist only to satisfy a score blip."},
        {"id": "cash_timing", "claim": "Holding cash after a sell is an implicit market-timing sleeve.", "test": "Benchmark against buy-and-hold of the same names, not just SPY."},
    ],
    "S4": [
        {"id": "deflated_sharpe", "claim": "The Sharpe is inflated by selection and multiple tests.", "test": "Report Bailey–López de Prado deflated Sharpe and the number of trials."},
        {"id": "cost_fantasy", "claim": "5+5 bps understates live friction on anything but top names.", "test": "Re-run at 2x and 5x costs; if the edge dies, it was never there."},
        {"id": "benchmark_contamination", "claim": "SPY excess is mega-cap overlap, not residual alpha.", "test": "Show returns after neutralizing SPY and QQQ beta."},
        {"id": "single_path", "claim": "One stochastic LLM path is not a distribution.", "test": "If any LLM node remains, freeze seeds and report a band of outcomes."},
    ],
    "S5": [
        {"id": "regime_one", "claim": "Folds share one bull market and one rate regime.", "test": "Include 2008, 2020, 2022, or admit you have no crisis evidence."},
        {"id": "embargo_fail", "claim": "Test labels leaked into feature choices.", "test": "Code hash per fold; features chosen only on train."},
        {"id": "pass_rate_noise", "claim": "60% fold pass is luck with n folds small.", "test": "Binomial test vs 50%; if not significant, FAIL."},
    ],
    "S6": [
        {"id": "ledger_bug", "claim": "Paper matches sim because both use the same wrong fill.", "test": "Compare paper fills to a real NBBO tape, not to the sim."},
        {"id": "short_sample", "claim": "90 days is one narrative, not a sample.", "test": "Pre-register 90 days; do not stop early on a hot streak."},
        {"id": "unmodeled_halts", "claim": "Live names halt, gap, and go limit-up. The sim does not.", "test": "Log every unfilled paper order as a fail, not a skip."},
    ],
    "S7": [
        {"id": "addiction_loop", "claim": "Micro live exists to feel like a fund.", "test": "If S6 passed, stay paper until a written loss budget exists."},
        {"id": "yes_man_confirm", "claim": "Human confirm always approves.", "test": "Require a written counter-thesis on every ticket or it does not send."},
        {"id": "broker_creep", "claim": "A 'small' adapter becomes overnight live size.", "test": "Hard-code notional cap in the broker client, not in a prompt."},
    ],
    "S8": [
        {"id": "nonlinear_impact", "claim": "Impact is square-root in size, not linear bps.", "test": "Almgren–Chriss or square-root impact; if S4 costs assumed linear, FAIL scale."},
        {"id": "borrow_vanish", "claim": "Short capacity disappears when you size up.", "test": "Hard locate data, not a 5 bps/day constant."},
        {"id": "self_impact", "claim": "You are the tape in small names.", "test": "Cap ADV participation at 1% or stay in mega-caps and admit beta."},
    ],
    "S9": [
        {"id": "unwatched_alerts", "claim": "Alerts fire into a void.", "test": "On-call rotation; missed alert is a kill."},
        {"id": "goodhart", "claim": "You will tune the monitor until it never fires.", "test": "Freeze monitor thresholds like you freeze S5 params."},
        {"id": "silent_vendor", "claim": "Data outage looks like a quiet market.", "test": "Heartbeat on every feed; no heartbeat, flatten."},
    ],
}


def _alternatives_from_evidence(evidence: dict, stage_id: str) -> list[dict]:
    supplied = []
    raw = (evidence or {}).get("alternatives") or (evidence or {}).get("research", {}).get("alternatives") or []
    if isinstance(raw, dict):
        raw = raw.get(stage_id, [])
    for item in raw:
        if isinstance(item, dict) and item.get("claim") and item.get("test"):
            supplied.append(item)
    return supplied


def critique_stage(
    *,
    stage_id: str,
    stage_result: dict,
    config: FactoryConfig,
    evidence: dict | None = None,
) -> dict:
    """Return a critic review. Rejects S4+ passes that lack competing tests."""
    evidence = evidence or {}
    status = (stage_result or {}).get("status", "")
    attacks = list(STAGE_ATTACKS.get(stage_id, ["No stage-specific attack registered. That itself is a smell."]))
    required = [dict(item) for item in STAGE_ALTERNATIVES.get(stage_id, [])]
    supplied = _alternatives_from_evidence(evidence, stage_id)

    dissent = list(attacks)
    if status == GateStatus.PASS.value:
        dissent.append(
            f"{stage_id} PASS is not a compliment. It means this node failed to kill you. Edge has not been shown."
        )
        if stage_id in {"S0", "S1", "S2", "S3"}:
            dissent.append("Plumbing can pass while the strategy is still a blog post. Do not celebrate.")
        universe = ",".join(config.tickers).upper()
        if all(name in universe for name in ("AAPL", "MSFT", "NVDA")) and len(config.tickers) <= 5:
            dissent.append("Universe is a trophy cabinet. Demand a boring, wider book before any performance claim.")

    if status in {GateStatus.FAIL.value, GateStatus.KILL.value, GateStatus.BLOCKED.value}:
        dissent.append(
            f"{stage_id} {status.upper()} is the honest output. Do not shop for a looser gate. Shop for a different mechanism."
        )

    missing = [item for item in required if item["id"] not in {s.get("id") for s in supplied} and item["claim"] not in {s.get("claim") for s in supplied}]
    alternatives = supplied + missing
    unanswered = [item for item in alternatives if not item.get("resolved")]

    verdict = "accept"
    reasons: list[str] = []
    s4_plus = stage_id >= "S4" if stage_id.startswith("S") and len(stage_id) == 2 else stage_id in {"S4", "S5", "S6", "S7", "S8", "S9"}

    if status == GateStatus.PASS.value and s4_plus:
        min_alts = int(getattr(config.gates, "min_alternatives", MIN_ALTERNATIVES) or MIN_ALTERNATIVES)
        if len(supplied) < min_alts:
            verdict = "reject"
            reasons.append(
                f"S4+ cannot pass with a single story. Supply at least {min_alts} alternative hypotheses with tests. "
                "The critic will not let you 'just have a good Sharpe'."
            )
        research = (evidence or {}).get("research") or {}
        if not research.get("deflated_sharpe") and not research.get("n_trials"):
            verdict = "reject"
            reasons.append("No deflated Sharpe and no trial count. Bailey and Harvey are not optional reading.")
        if not research.get("cost_stress_multiple"):
            verdict = "reject"
            reasons.append("Cost stress multiple missing. Assume 2x friction until proven otherwise.")

    if status == GateStatus.PASS.value and stage_id == "S4" and len(config.tickers) <= 5:
        # Non-blocking extra dissent already added; still reject if they claim alpha on a toy book without residualization.
        if not ((evidence or {}).get("research") or {}).get("spy_beta_residualized"):
            if verdict == "accept":
                # Keep accept for plumbing-style... no, S4 pass on 3 mega-caps without residual is reject.
                verdict = "reject"
                reasons.append("Toy mega-cap book without SPY/QQQ residualization is not an alpha test.")

    if verdict == "reject":
        dissent.extend(reasons)

    forced = [
        f"ALTERNATIVE {item.get('id', i)}: {item['claim']} → TEST: {item['test']}"
        for i, item in enumerate(unanswered[:6], start=1)
    ]

    return {
        "stage_id": stage_id,
        "verdict": verdict,
        "mode": "critique",
        "dissent": dissent,
        "reasons": reasons,
        "alternatives": unanswered,
        "forced_reasoning": forced,
        "supplied_alternatives": len(supplied),
        "status_reviewed": status,
    }
