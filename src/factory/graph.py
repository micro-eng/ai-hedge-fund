"""Executable Alpha Factory graph with critic feedback loops and Ralph ticks.

Critic output is injected back through REVISE (retry or continue). One spawn
runs at most max_cycles_per_tick stages, writes handover + project memory, and
stops. Fresh agents continue the rest of the graph.
"""

from __future__ import annotations

from langgraph.graph import END, StateGraph

from src.factory.config import STAGE_SPECS, FactoryConfig
from src.factory.handover import handover_node
from src.factory.memory import load_state
from src.factory.review import critic_node, research_node
from src.factory.revise import revise_node
from src.factory.stages import STAGE_NODES, compile_report, load_evidence
from src.factory.state import FactoryState

SPECS = {spec.stage_id: spec for spec in STAGE_SPECS}


def boot_node(state: FactoryState) -> FactoryState:
    return {"current_stage": state.get("current_stage") or "S0"}


def _after_boot(state: FactoryState) -> str:
    if state.get("ralph_status") in {"done", "kill"}:
        return "emit_report"
    return state.get("current_stage") or "S0"


def _after_stage(_state: FactoryState) -> str:
    return "CRITIC"


def _after_critic(_state: FactoryState) -> str:
    return "REVISE"


def _after_revise(state: FactoryState) -> str:
    if state.get("retry_stage"):
        return state.get("current_stage") or "S0"
    return "RESEARCH"


def _after_handover(state: FactoryState) -> str:
    if state.get("ralph_status") == "continue_now" and state.get("pending_next"):
        return state["pending_next"]
    return "emit_report"


def add_research_nodes(workflow: StateGraph) -> None:
    """Register S0–S9 + critic/revise/research/handover on any StateGraph.

    Used by the research-only factory graph and the unified system graph.
    """
    workflow.add_node("BOOT", boot_node)
    for spec in STAGE_SPECS:
        workflow.add_node(spec.stage_id, STAGE_NODES[spec.stage_id])
    workflow.add_node("CRITIC", critic_node)
    workflow.add_node("REVISE", revise_node)
    workflow.add_node("RESEARCH", research_node)
    workflow.add_node("HANDOVER", handover_node)
    workflow.add_node("emit_report", compile_report)

    boot_map = {spec.stage_id: spec.stage_id for spec in STAGE_SPECS}
    boot_map["emit_report"] = "emit_report"
    workflow.add_conditional_edges("BOOT", _after_boot, boot_map)

    critic_targets = {"CRITIC": "CRITIC"}
    for spec in STAGE_SPECS:
        workflow.add_conditional_edges(spec.stage_id, _after_stage, critic_targets)

    workflow.add_conditional_edges("CRITIC", _after_critic, {"REVISE": "REVISE"})

    after_revise_map = {spec.stage_id: spec.stage_id for spec in STAGE_SPECS}
    after_revise_map["RESEARCH"] = "RESEARCH"
    workflow.add_conditional_edges("REVISE", _after_revise, after_revise_map)

    workflow.add_edge("RESEARCH", "HANDOVER")

    after_handover_map = {spec.stage_id: spec.stage_id for spec in STAGE_SPECS}
    after_handover_map["emit_report"] = "emit_report"
    workflow.add_conditional_edges("HANDOVER", _after_handover, after_handover_map)
    workflow.add_edge("emit_report", END)


def build_factory_graph():
    workflow = StateGraph(FactoryState)
    add_research_nodes(workflow)
    workflow.set_entry_point("BOOT")
    return workflow.compile()


def _initial_state(config: FactoryConfig, evidence: dict) -> FactoryState:
    saved = load_state(config.memory_dir) if config.persist_memory else {}
    restored_evidence = dict(saved.get("evidence") or {})
    restored_evidence.update(evidence or {})
    start = saved.get("next_stage") or "S0"
    prior_status = saved.get("ralph_status") or ""
    if prior_status == "continue":
        prior_status = ""
    pipeline_results = {
        key: value for key, value in (saved.get("stage_results") or {}).items() if str(key).startswith("S")
    }
    return {
        "config": config,
        "current_stage": start if start not in {"DONE", ""} else "S0",
        "halted": False,
        "halt_reason": saved.get("halt_reason") or "",
        "stage_results": pipeline_results,
        "evidence": restored_evidence,
        "report": {},
        "critic_reviews": list(saved.get("critic_tail") or []),
        "playbook": [],
        "critic_verdict": "",
        "open_feedback": list(saved.get("open_feedback") or []),
        "stage_retries": {},
        "pending_next": "",
        "retry_stage": False,
        "cycles_this_tick": 0,
        "ralph_status": prior_status,
        "spawn": int(saved.get("spawn") or 0) + 1,
    }


def run_factory(config: FactoryConfig | None = None, evidence: dict | None = None) -> FactoryState:
    config = config or FactoryConfig()
    if evidence is None:
        evidence = load_evidence(config.evidence_path)
    app = build_factory_graph()
    return app.invoke(_initial_state(config, evidence), {"recursion_limit": 220})


def factory_mermaid() -> str:
    return """flowchart TD
    subgraph S0["S0 Charter"]
      S0A[Live trading OFF]
    end
    subgraph S1["S1 Point-in-time data"]
      S1A[As-of prices]
    end
    subgraph S2["S2 Signal hygiene"]
      S2A[Personas as features]
    end
    subgraph S3["S3 Portfolio construction"]
      S3A[20% cap]
    end
    subgraph S4["S4 Realistic simulation"]
      S4A[Next-open + costs]
    end
    subgraph S5["S5 Walk-forward"]
      S5A[Train/test folds]
    end
    subgraph S6["S6 Paper trading"]
      S6A[90 session ledger]
    end
    subgraph S7["S7 Live micro"]
      S7A[$1000 cap]
    end
    subgraph S8["S8 Scale"]
      S8A[Capacity]
    end
    subgraph S9["S9 Monitor"]
      S9A[Drift]
    end

    subgraph CRITIC["Harsh critic"]
      C1[Attack plan and execution]
      C2[Force alternative hypotheses]
    end

    subgraph REVISE["Send feedback back"]
      V1[Inject alternatives into evidence]
      V2{Retry stage?}
    end

    subgraph RESEARCH["Idle research"]
      R1[arXiv / HF papers / blogs]
      R5[(Playbook)]
    end

    subgraph RALPH["Ralph loop - fresh agents"]
      H[HANDOVER notes]
      M[(Project memory)]
      N[Stop this spawn]
      F[Spawn fresh agent]
    end

    BOOT[BOOT / checkpoint] --> S0
    S0 --> CRITIC
    S1 --> CRITIC
    S2 --> CRITIC
    S3 --> CRITIC
    S4 --> CRITIC
    S5 --> CRITIC
    S6 --> CRITIC
    S7 --> CRITIC
    S8 --> CRITIC
    S9 --> CRITIC
    CRITIC --> REVISE
    V2 -->|yes: critic feedback in-graph| S0
    V2 -->|yes| S1
    V2 -->|yes| S2
    V2 -->|yes| S3
    V2 -->|yes| S4
    V2 -->|no: continue| RESEARCH
    RESEARCH --> R5 --> H
    H --> M --> N
    N -->|one tick done| F
    F -->|read HANDOVER + PROJECT| BOOT
    N -->|kill / S9 done| END[[stop]]
"""
