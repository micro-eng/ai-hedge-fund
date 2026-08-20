"""Graph nodes for the critic and the idle-time playbook researcher."""

from __future__ import annotations

from src.factory.config import STAGE_SPECS, FactoryConfig, GateStatus
from src.factory.critic import critique_stage
from src.factory.playbook import harvest_playbook, persist_playbook
from src.factory.state import FactoryState, result

SPECS = {spec.stage_id: spec for spec in STAGE_SPECS}


def _config(state: FactoryState) -> FactoryConfig:
    return state["config"]


def critic_node(state: FactoryState) -> FactoryState:
    """Red-team the stage that just ran. Rejects single-story S4+ passes."""
    stage_id = state.get("current_stage") or "S0"
    stage_result = (state.get("stage_results") or {}).get(stage_id) or {}
    review = critique_stage(
        stage_id=stage_id,
        stage_result=stage_result,
        config=_config(state),
        evidence=state.get("evidence") or {},
    )
    halted = bool(state.get("halted"))
    halt_reason = state.get("halt_reason") or ""
    if review["verdict"] == "reject" and stage_result.get("status") == GateStatus.PASS.value:
        halted = True
        halt_reason = f"CRITIC reject {stage_id}: {'; '.join(review['reasons'][:2])}"
        patched = dict(stage_result)
        patched["status"] = GateStatus.FAIL.value
        patched["findings"] = list(stage_result.get("findings") or []) + review["reasons"]
        patched["required_actions"] = [
            "Answer the critic's alternative tests in evidence.alternatives and evidence.research.",
            *[item["test"] for item in review["alternatives"][:3]],
        ]
        critic_result = result(
            "CRITIC",
            "Harsh critic",
            GateStatus.FAIL,
            review["dissent"][:6],
            review["forced_reasoning"][:4],
            {"verdict": "reject", "reviewed": stage_id},
        )
        return {
            "halted": True,
            "halt_reason": halt_reason,
            "critic_verdict": "reject",
            "critic_reviews": [review],
            "stage_results": {stage_id: patched, "CRITIC": critic_result},
            "current_stage": stage_id,
        }

    critic_result = result(
        "CRITIC",
        "Harsh critic",
        GateStatus.PASS if review["verdict"] == "accept" else GateStatus.FAIL,
        review["dissent"][:6],
        review["forced_reasoning"][:4],
        {
            "verdict": review["verdict"],
            "supplied_alternatives": review["supplied_alternatives"],
            "reviewed": stage_id,
            "idle_next": "research" if halted else "next_stage",
        },
    )
    return {
        "halted": halted,
        "halt_reason": halt_reason,
        "critic_verdict": review["verdict"],
        "critic_reviews": [review],
        "stage_results": {"CRITIC": critic_result},
        "current_stage": stage_id,
    }


def research_node(state: FactoryState) -> FactoryState:
    """Idle path: critic is not blocking a live stage, so it widens the playbook."""
    config = _config(state)
    stage_id = state.get("current_stage") or "S0"
    harvest = harvest_playbook(
        stage_id=stage_id,
        halt_reason=state.get("halt_reason") or "",
        online=bool(config.research_online),
    )
    try:
        persist_playbook(harvest["entries"], config.playbook_path)
    except OSError:
        pass
    research_result = result(
        "RESEARCH",
        "Playbook research",
        GateStatus.BLOCKED if state.get("halted") else GateStatus.PASS,
        [
            f"Critic idle on {stage_id}. Harvested {len(harvest['entries'])} alternative paths "
            f"({'online' if harvest['online'] else 'seed library only'}).",
            *[f"{item.get('source')}: {item.get('title')}" for item in harvest["entries"][:4]],
        ],
        [
            "Read the playbook before changing a gate.",
            "Pick one alternative test. Do not add another persona agent.",
        ],
        {
            "entry_count": len(harvest["entries"]),
            "online": harvest["online"],
            "query": harvest["query"],
            "errors": harvest["errors"],
        },
    )
    return {
        "playbook": harvest["entries"],
        "stage_results": {"RESEARCH": research_result},
        "current_stage": stage_id,
        "halted": bool(state.get("halted")),
        "halt_reason": state.get("halt_reason") or "",
    }
