"""Executable Alpha Factory graph. Stages run in order and halt on fail/block/kill.

Every stage is red-teamed by CRITIC. When the critic is not blocking a false
PASS, RESEARCH harvests papers and blogs into the playbook.
"""

from __future__ import annotations

from langgraph.graph import END, StateGraph

from src.factory.config import STAGE_SPECS, FactoryConfig
from src.factory.review import critic_node, research_node
from src.factory.stages import STAGE_NODES, compile_report, load_evidence
from src.factory.state import FactoryState

SPECS = {spec.stage_id: spec for spec in STAGE_SPECS}


def _after_stage(_state: FactoryState) -> str:
    return "CRITIC"


def _after_critic(state: FactoryState) -> str:
    if state.get("halted") or state.get("critic_verdict") == "reject":
        return "RESEARCH"
    spec = SPECS.get(state.get("current_stage") or "")
    nxt = spec.next_stage if spec else None
    if not nxt:
        return "RESEARCH"
    return nxt


def build_factory_graph():
    workflow = StateGraph(FactoryState)
    for spec in STAGE_SPECS:
        workflow.add_node(spec.stage_id, STAGE_NODES[spec.stage_id])
    workflow.add_node("CRITIC", critic_node)
    workflow.add_node("RESEARCH", research_node)
    workflow.add_node("emit_report", compile_report)
    workflow.set_entry_point("S0")

    critic_targets = {"CRITIC": "CRITIC"}
    for spec in STAGE_SPECS:
        workflow.add_conditional_edges(spec.stage_id, _after_stage, critic_targets)

    after_critic_map = {spec.stage_id: spec.stage_id for spec in STAGE_SPECS}
    after_critic_map["RESEARCH"] = "RESEARCH"
    workflow.add_conditional_edges("CRITIC", _after_critic, after_critic_map)
    workflow.add_edge("RESEARCH", "emit_report")
    workflow.add_edge("emit_report", END)
    return workflow.compile()


def run_factory(config: FactoryConfig | None = None, evidence: dict | None = None) -> FactoryState:
    config = config or FactoryConfig()
    if evidence is None:
        evidence = load_evidence(config.evidence_path)
    app = build_factory_graph()
    return app.invoke(
        {
            "config": config,
            "current_stage": "S0",
            "halted": False,
            "halt_reason": "",
            "stage_results": {},
            "evidence": evidence,
            "report": {},
            "critic_reviews": [],
            "playbook": [],
            "critic_verdict": "",
        }
    )


def factory_mermaid() -> str:
    """Return the operating graph in Mermaid for docs and --show-graph."""
    return """flowchart TD
    subgraph S0["S0 Charter"]
      S0A[Live trading OFF]
      S0B[Universe + SPY benchmark]
      S0C[Rules PM + next-open fills]
    end

    subgraph S1["S1 Point-in-time data"]
      S1A[As-of prices]
      S1B[Filings lte decision date]
      S1C[No future news]
    end

    subgraph S2["S2 Signal hygiene"]
      S2A[Personas → features]
      S2B[Score in -1 to 1]
      S2C[LLM never sizes]
    end

    subgraph S3["S3 Portfolio construction"]
      S3A[20% name cap]
      S3B[Cash + exposure caps]
      S3C[Shorts off by default]
    end

    subgraph S4["S4 Realistic simulation"]
      S4A[Next-bar open fill]
      S4B[Spread + slip + commission]
      S4C[After-cost vs SPY]
    end

    subgraph S5["S5 Walk-forward"]
      S5A[Train 24m / test 6m]
      S5B[Freeze params]
      S5C[Majority folds pass]
    end

    subgraph S6["S6 Paper trading"]
      S6A[Frozen policy]
      S6B[90 session ledger]
      S6C[Fill quality vs model]
    end

    subgraph S7["S7 Live micro"]
      S7A["$1000 notional max"]
      S7B[Daily -2% / weekly -5% kill]
      S7C[Human confirm]
    end

    subgraph S8["S8 Scale"]
      S8A[90 live sessions]
      S8B[Capacity / slippage]
    end

    subgraph S9["S9 Monitor"]
      S9A[Drift + costs + outages]
      S9B[Recycle to S2 or kill]
    end

    subgraph CRITIC["Harsh critic"]
      C1[Attack the plan]
      C2[Attack the execution]
      C3[Force alternative hypotheses]
      C4{Blocking a false PASS?}
    end

    subgraph RESEARCH["Idle research"]
      R1[arXiv]
      R2[HF papers]
      R3[Semantic Scholar]
      R4[Seed blogs / AQR / SSRN]
      R5[(Playbook)]
    end

    KILL[[KILL / recycle]]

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
    CRITIC --> C4
    C4 -->|yes: reject single-story PASS| KILL
    C4 -->|no: dissent recorded, advance| S1
    C4 -->|no: dissent recorded, advance| S2
    C4 -->|no: dissent recorded, advance| S3
    C4 -->|no: dissent recorded, advance| S4
    C4 -->|no: dissent recorded, advance| S5
    C4 -->|no: dissent recorded, advance| S6
    C4 -->|no: dissent recorded, advance| S7
    C4 -->|no: dissent recorded, advance| S8
    C4 -->|no: dissent recorded, advance| S9
    C4 -->|idle: not blocking| RESEARCH
    RESEARCH --> R5
    S0 -->|live requested| KILL
    S1 -->|look-ahead| KILL
    S2 -->|LLM sizes orders| KILL
    S3 -->|limit breach| KILL
    S4 -->|no edge after costs| KILL
    S5 -->|in-sample only| KILL
    S6 -->|paper diverges| KILL
    S7 -->|loss cap / no human| KILL
    S8 -->|slippage grows| KILL
    S9 -->|unexplained drift| KILL
"""
