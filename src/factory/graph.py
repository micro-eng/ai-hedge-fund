"""Executable Alpha Factory graph. Stages run in order and halt on fail/block/kill."""

from __future__ import annotations

from langgraph.graph import END, StateGraph

from src.factory.config import STAGE_SPECS, FactoryConfig
from src.factory.stages import STAGE_NODES, compile_report, load_evidence
from src.factory.state import FactoryState


def _router(next_stage: str | None):
    def _route(state: FactoryState) -> str:
        if state.get("halted") or not next_stage:
            return "emit_report"
        return next_stage

    return _route


def build_factory_graph():
    workflow = StateGraph(FactoryState)
    for spec in STAGE_SPECS:
        workflow.add_node(spec.stage_id, STAGE_NODES[spec.stage_id])
    workflow.add_node("emit_report", compile_report)
    workflow.set_entry_point("S0")

    for spec in STAGE_SPECS:
        path_map = {"emit_report": "emit_report"}
        if spec.next_stage:
            path_map[spec.next_stage] = spec.next_stage
        workflow.add_conditional_edges(spec.stage_id, _router(spec.next_stage), path_map)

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

    KILL[[KILL / recycle]]

    S0 --> S1 --> S2 --> S3 --> S4 --> S5 --> S6 --> S7 --> S8 --> S9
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
