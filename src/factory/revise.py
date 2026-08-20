"""REVISE: inject critic feedback back into evidence so the graph can continue."""

from __future__ import annotations

from copy import deepcopy

from src.factory.config import STAGE_SPECS, FactoryConfig, GateStatus
from src.factory.state import FactoryState, result

SPECS = {spec.stage_id: spec for spec in STAGE_SPECS}


def merge_feedback_into_evidence(evidence: dict, review: dict) -> tuple[dict, list[str]]:
    """Send critic alternatives back as working evidence, not as a dead-end printout."""
    merged = deepcopy(evidence) if evidence else {}
    alternatives = list(merged.get("alternatives") or [])
    seen = {(item.get("id"), item.get("claim")) for item in alternatives if isinstance(item, dict)}
    open_items: list[str] = list(merged.get("open_critic_items") or [])
    for item in review.get("alternatives") or []:
        if not isinstance(item, dict):
            continue
        key = (item.get("id"), item.get("claim"))
        if key in seen:
            continue
        seen.add(key)
        record = dict(item)
        record["source"] = "critic"
        record["resolved"] = False
        alternatives.append(record)
        open_items.append(f"{record.get('id')}: {record.get('test')}")
    for line in review.get("forced_reasoning") or []:
        if line not in open_items:
            open_items.append(line)
    merged["alternatives"] = alternatives
    merged["open_critic_items"] = open_items
    merged["last_critic_verdict"] = review.get("verdict")
    merged["last_critic_stage"] = review.get("stage_id")
    research = dict(merged.get("research") or {})
    if review.get("verdict") == "reject":
        # Feedback becomes obligations, not fake numbers.
        research.setdefault("critic_rejected", True)
        research.setdefault("n_trials", research.get("n_trials") or 1)
    merged["research"] = research
    return merged, open_items


def revise_node(state: FactoryState) -> FactoryState:
    """Absorb the latest critic review and decide retry vs continue."""
    config: FactoryConfig = state["config"]
    stage_id = state.get("current_stage") or "S0"
    reviews = state.get("critic_reviews") or []
    review = reviews[-1] if reviews else {}
    evidence, open_items = merge_feedback_into_evidence(state.get("evidence") or {}, review)
    retries = dict(state.get("stage_retries") or {})
    used = int(retries.get(stage_id, 0) or 0)
    verdict = review.get("verdict") or "accept"
    stage_status = ((state.get("stage_results") or {}).get(stage_id) or {}).get("status")
    hard_stop = stage_status == GateStatus.KILL.value or (
        stage_id == "S0" and stage_status == GateStatus.FAIL.value
    )

    retry = False
    if verdict == "reject" and not hard_stop and used < config.max_stage_retries:
        retries[stage_id] = used + 1
        retry = True

    spec = SPECS.get(stage_id)
    pending_next = spec.next_stage if spec else None
    if hard_stop:
        pending_next = None
        retry = False

    findings = [
        f"Critic verdict `{verdict}` on {stage_id} injected back into evidence.",
        f"{len(open_items)} open critic items now travel with the graph.",
    ]
    if retry:
        findings.append(f"Retrying {stage_id} with critic tests (attempt {retries[stage_id]}).")
        pending_next = stage_id
    elif pending_next:
        findings.append(f"Feedback retained. Graph continues toward {pending_next} on the next cycle.")
    else:
        findings.append("No further pipeline stage. Handover will close this loop.")

    revise_result = result(
        "REVISE",
        "Inject critic feedback",
        GateStatus.PASS if not hard_stop else GateStatus.KILL,
        findings,
        open_items[:4],
        {"retry": retry, "pending_next": pending_next, "open_item_count": len(open_items)},
    )
    return {
        "evidence": evidence,
        "open_feedback": open_items,
        "stage_retries": retries,
        "pending_next": pending_next or "",
        "retry_stage": retry,
        "stage_results": {"REVISE": revise_result},
        "current_stage": stage_id,
        "halted": hard_stop,
        "halt_reason": state.get("halt_reason") or "",
        "critic_verdict": verdict,
    }
