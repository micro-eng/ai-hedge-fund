"""HANDOVER node: persist memory and stop this spawn. Fresh agents continue the graph."""

from __future__ import annotations

from src.factory.config import STAGE_SPECS, FactoryConfig, GateStatus
from src.factory.memory import write_memory
from src.factory.state import FactoryState, result

SPECS = {spec.stage_id: spec for spec in STAGE_SPECS}


def handover_node(state: FactoryState) -> FactoryState:
    config: FactoryConfig = state["config"]
    stage_id = state.get("current_stage") or "S0"
    cycles = int(state.get("cycles_this_tick") or 0) + 1
    killed = ((state.get("stage_results") or {}).get(stage_id) or {}).get("status") == GateStatus.KILL.value
    s0_fail = stage_id == "S0" and ((state.get("stage_results") or {}).get("S0") or {}).get("status") == GateStatus.FAIL.value
    hard_stop = killed or s0_fail
    retry = bool(state.get("retry_stage"))
    pending = state.get("pending_next") or ""
    spec = SPECS.get(stage_id)
    next_stage = pending if retry else (pending or (spec.next_stage if spec else None))
    if hard_stop:
        ralph_status = "kill"
        next_stage = None
    elif not next_stage:
        ralph_status = "done"
    elif cycles >= config.max_cycles_per_tick:
        ralph_status = "continue"
    else:
        ralph_status = "continue_now"

    spawn = int(state.get("spawn") or 1)
    persisted_status = "continue" if ralph_status == "continue_now" else ralph_status
    if config.persist_memory:
        write_memory(
            memory_dir=config.memory_dir,
            spawn=spawn,
            current_stage=stage_id,
            next_stage=next_stage,
            ralph_status=persisted_status,
            stage_results={key: value for key, value in (state.get("stage_results") or {}).items() if str(key).startswith("S")},
            evidence=state.get("evidence") or {},
            critic_reviews=state.get("critic_reviews") or [],
            playbook=state.get("playbook") or [],
            open_feedback=state.get("open_feedback") or [],
            halt_reason=state.get("halt_reason") or "",
        )

    findings = [
        f"Spawn {spawn} wrote handover. Ralph status `{persisted_status}`.",
        f"Next fresh agent starts at `{next_stage or 'DONE'}`.",
        "Do not one-shot the remaining graph in this process." if persisted_status != "done" else "No further stages.",
    ]
    handover_result = result(
        "HANDOVER",
        "Handover and project memory",
        GateStatus.PASS if ralph_status != "kill" else GateStatus.KILL,
        findings,
        [f"Next agent: python -m src.factory.system --mode research_tick --memory-dir {config.memory_dir}"],
        {
            "ralph_status": persisted_status,
            "next_stage": next_stage,
            "cycles_this_tick": cycles,
            "in_graph": ralph_status == "continue_now",
        },
    )
    return {
        "cycles_this_tick": cycles,
        "ralph_status": ralph_status,
        "pending_next": next_stage or "",
        "spawn": spawn,
        "stage_results": {"HANDOVER": handover_result},
        "halted": hard_stop or ralph_status != "continue_now",
        "current_stage": stage_id,
    }
