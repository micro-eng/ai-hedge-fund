"""Unified Alpha Factory system graph.

One compiled LangGraph, four modes. Fable's take plus the research, daily, and
critic graphs: cron says "tick now, mode=X"; the graph decides everything after
that. Interactive Brokers is a node that raises until the live gates open.

Modes:
  research_tick  BOOT → S0..S9 → CRITIC → REVISE → RESEARCH → HANDOVER
  heartbeat      HEARTBEAT → emit_report
  paper_session  HEARTBEAT → paper fill/signals/rules/queue/NAV/ledger → optional Ralph
  live_probe     HEARTBEAT → LIVE_BROKER (read-only, no orders)
  ibkr_paper     HEARTBEAT → LIVE_BROKER (IBKR paper account on the M5)
  ibkr_live      HEARTBEAT → LIVE_BROKER (real AUD after LIVE_APPROVAL.md)
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime

from colorama import Fore, Style, init
from langgraph.graph import StateGraph

from src.factory.config import CostModel, FactoryConfig, GateThresholds
from src.factory.graph import _initial_state, add_research_nodes
from src.factory.ops_nodes import (
    entry_node,
    heartbeat_node,
    live_broker_node,
    mark_nav_node,
    paper_fill_open_node,
    paper_ledger_node,
    queue_orders_node,
    ralph_tick_node,
    rules_pm_node,
    signals_node,
)
from src.factory.ralph import main as ralph_main
from src.factory.stages import load_evidence
from src.factory.state import FactoryState

init(autoreset=True)

MODES = ("research_tick", "heartbeat", "paper_session", "live_probe", "ibkr_paper", "ibkr_live")


def _after_entry(state: FactoryState) -> str:
    mode = state.get("mode") or "research_tick"
    if mode == "research_tick":
        return "BOOT"
    if mode in {"heartbeat", "paper_session", "live_probe", "ibkr_paper", "ibkr_live"}:
        return "HEARTBEAT"
    return "emit_report"


def _after_heartbeat(state: FactoryState) -> str:
    mode = state.get("mode") or "heartbeat"
    allowed = bool(state.get("trade_allowed"))
    if mode == "heartbeat":
        return "emit_report"
    if not allowed:
        return "emit_report"
    if mode == "paper_session":
        return "PAPER_FILL_OPEN"
    if mode in {"live_probe", "ibkr_paper", "ibkr_live"}:
        return "LIVE_BROKER"
    return "emit_report"


def _after_fill(state: FactoryState) -> str:
    work = state.get("session_work") or {}
    if work.get("skipped"):
        return "RALPH_TICK"
    return "SIGNALS"


def _after_ralph(state: FactoryState) -> str:
    if state.get("follow_research_tick"):
        return "BOOT"
    return "emit_report"


def build_system_graph():
    """One function graph: research + ops + locked IBKR wiring point."""
    workflow = StateGraph(FactoryState)
    workflow.add_node("ENTRY", entry_node)
    workflow.add_node("HEARTBEAT", heartbeat_node)
    workflow.add_node("PAPER_FILL_OPEN", paper_fill_open_node)
    workflow.add_node("SIGNALS", signals_node)
    workflow.add_node("RULES_PM", rules_pm_node)
    workflow.add_node("QUEUE_ORDERS", queue_orders_node)
    workflow.add_node("MARK_NAV", mark_nav_node)
    workflow.add_node("PAPER_LEDGER", paper_ledger_node)
    workflow.add_node("RALPH_TICK", ralph_tick_node)
    workflow.add_node("LIVE_BROKER", live_broker_node)
    add_research_nodes(workflow)
    workflow.set_entry_point("ENTRY")

    workflow.add_conditional_edges(
        "ENTRY",
        _after_entry,
        {"BOOT": "BOOT", "HEARTBEAT": "HEARTBEAT", "emit_report": "emit_report"},
    )
    workflow.add_conditional_edges(
        "HEARTBEAT",
        _after_heartbeat,
        {
            "emit_report": "emit_report",
            "PAPER_FILL_OPEN": "PAPER_FILL_OPEN",
            "LIVE_BROKER": "LIVE_BROKER",
        },
    )
    workflow.add_conditional_edges(
        "PAPER_FILL_OPEN",
        _after_fill,
        {"SIGNALS": "SIGNALS", "RALPH_TICK": "RALPH_TICK"},
    )
    workflow.add_edge("SIGNALS", "RULES_PM")
    workflow.add_edge("RULES_PM", "QUEUE_ORDERS")
    workflow.add_edge("QUEUE_ORDERS", "MARK_NAV")
    workflow.add_edge("MARK_NAV", "PAPER_LEDGER")
    workflow.add_edge("PAPER_LEDGER", "RALPH_TICK")
    workflow.add_conditional_edges(
        "RALPH_TICK",
        _after_ralph,
        {"BOOT": "BOOT", "emit_report": "emit_report"},
    )
    workflow.add_edge("LIVE_BROKER", "emit_report")
    return workflow.compile()


def _initial_system_state(
    config: FactoryConfig,
    evidence: dict,
    *,
    mode: str,
    session_date: str,
    follow_research_tick: bool,
    price_fn=None,
    signal_fn=None,
    fleet_probe=None,
    fleet_hosts=None,
    ibkr_client=None,
    ibkr_transmit: bool | None = None,
) -> FactoryState:
    state = _initial_state(config, evidence)
    state["mode"] = mode
    state["session_date"] = session_date
    state["follow_research_tick"] = follow_research_tick
    state["session_result"] = {}
    state["session_work"] = {}
    state["heartbeat"] = {}
    state["trade_allowed"] = False
    state["live_gate"] = {}
    state["probe_result"] = {}
    state["tick_budget"] = int(config.max_cycles_per_tick)
    state["ibkr_client"] = ibkr_client
    state["ibkr_transmit"] = ibkr_transmit
    if price_fn is not None:
        state["price_fn"] = price_fn
    if signal_fn is not None:
        state["signal_fn"] = signal_fn
    if fleet_probe is not None:
        state["fleet_probe"] = fleet_probe
    if fleet_hosts is not None:
        state["fleet_hosts"] = fleet_hosts
    return state


def run_system(
    config: FactoryConfig | None = None,
    evidence: dict | None = None,
    *,
    mode: str = "research_tick",
    session_date: str | None = None,
    follow_research_tick: bool | None = None,
    price_fn=None,
    signal_fn=None,
    fleet_probe=None,
    fleet_hosts=None,
    ibkr_client=None,
    ibkr_transmit: bool | None = None,
) -> FactoryState:
    if mode not in MODES:
        raise ValueError(f"Unknown mode {mode!r}. Expected one of {MODES}.")
    config = config or FactoryConfig()
    if evidence is None:
        evidence = load_evidence(config.evidence_path)
    date = session_date or datetime.now().strftime("%Y-%m-%d")
    follow = config.follow_research_tick if follow_research_tick is None else follow_research_tick
    app = build_system_graph()
    return app.invoke(
        _initial_system_state(
            config,
            evidence,
            mode=mode,
            session_date=date,
            follow_research_tick=follow,
            price_fn=price_fn,
            signal_fn=signal_fn,
            fleet_probe=fleet_probe,
            fleet_hosts=fleet_hosts,
            ibkr_client=ibkr_client,
            ibkr_transmit=ibkr_transmit,
        ),
        {"recursion_limit": 220},
    )


def system_mermaid() -> str:
    return """flowchart TD
    ENTRY{mode?} -->|research_tick| BOOT
    ENTRY -->|heartbeat| HEARTBEAT
    ENTRY -->|paper_session| HEARTBEAT
    ENTRY -->|live_probe| HEARTBEAT
    ENTRY -->|ibkr_paper| HEARTBEAT
    ENTRY -->|ibkr_live| HEARTBEAT

    subgraph RESEARCH["Research desk — one Ralph tick"]
      BOOT[BOOT / checkpoint]
      S0[S0 Charter]
      S1[S1 Point-in-time data]
      S2[S2 Signal hygiene]
      S3[S3 Portfolio construction]
      S4[S4 Realistic simulation]
      S5[S5 Walk-forward]
      S6[S6 Paper trading]
      S7[S7 Live micro]
      S8[S8 Scale]
      S9[S9 Monitor]
      CRITIC[Harsh critic]
      REVISE[Inject alternatives]
      RESEARCH_NODE[Idle research playbook]
      HANDOVER[HANDOVER + project memory]
      BOOT --> S0
      S0 & S1 & S2 & S3 & S4 & S5 & S6 & S7 & S8 & S9 --> CRITIC
      CRITIC --> REVISE
      REVISE -->|retry once| S0
      REVISE -->|continue| RESEARCH_NODE --> HANDOVER
    end

    subgraph PAPER["Paper session — S6 evidence only through this path"]
      PAPER_FILL_OPEN[Fill pending at next open]
      SIGNALS[Persona features]
      RULES_PM[Rules PM — LLM never sizes]
      QUEUE_ORDERS[Queue for T+1]
      MARK_NAV[Mark NAV]
      PAPER_LEDGER[Append paper_ledger.jsonl]
    end

    HEARTBEAT[Vendor + fleet heartbeat]
    LIVE_BROKER[IBKR Australia — probe / paper / live AUD]
    RALPH_TICK[Optional research tick]
    EMIT_REPORT[emit_report]

    HEARTBEAT -->|red| EMIT_REPORT
    HEARTBEAT -->|green + heartbeat| EMIT_REPORT
    HEARTBEAT -->|green + paper_session| PAPER_FILL_OPEN
    HEARTBEAT -->|green + live_probe| LIVE_BROKER
    HEARTBEAT -->|green + ibkr_paper| LIVE_BROKER
    HEARTBEAT -->|green + ibkr_live| LIVE_BROKER
    PAPER_FILL_OPEN --> SIGNALS --> RULES_PM --> QUEUE_ORDERS --> MARK_NAV --> PAPER_LEDGER --> RALPH_TICK
    LIVE_BROKER --> EMIT_REPORT
    RALPH_TICK -->|follow_research_tick| BOOT
    RALPH_TICK -->|ops only| EMIT_REPORT
    HANDOVER -->|tick budget spent / kill| EMIT_REPORT
    HANDOVER -->|continue_now| BOOT
    EMIT_REPORT --> END_((END))
"""


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="AUD micro fund graph. Research, paper, IBKR paper, IBKR live."
    )
    parser.add_argument("--mode", choices=MODES, default="research_tick")
    parser.add_argument("--tickers", type=str, default="VAS,BHP,F,INTC")
    parser.add_argument("--benchmark", type=str, default="STW")
    parser.add_argument("--date", type=str, default=datetime.now().strftime("%Y-%m-%d"))
    parser.add_argument("--evidence", type=str, default=None)
    parser.add_argument("--live-trading", action="store_true", help="Will be killed at S0. Do not use.")
    parser.add_argument("--accept-loss", action="store_true")
    parser.add_argument("--shorts", action="store_true")
    parser.add_argument("--show-graph", action="store_true", help="Print the unified mermaid graph and exit")
    parser.add_argument("--export-langgraph", type=str, default=None)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--tick", action="store_true", help="Alias for --mode research_tick (default).")
    parser.add_argument("--oneshot", action="store_true", help="Escape hatch: many research cycles. Discouraged.")
    parser.add_argument("--ralph", action="store_true")
    parser.add_argument("--memory-dir", type=str, default="memory")
    parser.add_argument("--max-spawns", type=int, default=12)
    parser.add_argument("--broker-state", type=str, default="data/factory/paper_broker.json")
    parser.add_argument("--ledger", type=str, default="data/factory/paper_ledger.jsonl")
    parser.add_argument("--neutral", action="store_true", help="Paper session: skip LLM analysts")
    parser.add_argument("--local", action="store_true", help="Paper session: local Ollama fleet")
    parser.add_argument("--local-model", type=str, default="qwen3:14b")
    parser.add_argument("--follow-research-tick", action="store_true", help="After paper, run one research tick")
    parser.add_argument("--no-follow-research-tick", action="store_true")
    return parser.parse_args(argv)


def print_report(report: dict) -> None:
    print(f"\n{Fore.WHITE}{Style.BRIGHT}AUD MICRO FUND{Style.RESET_ALL}")
    print(f"mode: {report.get('mode')}")
    print(report.get("charter", ""))
    if report.get("halted"):
        print(f"{Fore.YELLOW}Halted:{Style.RESET_ALL} {report.get('halt_reason')}")
    live_gate = report.get("live_gate") or {}
    if live_gate:
        print(
            f"live_gate: s6_pass={live_gate.get('s6_pass')} "
            f"loss_acceptance={live_gate.get('loss_acceptance')} "
            f"notional_cap={live_gate.get('notional_cap')} "
            f"reviewed_adapter={live_gate.get('reviewed_adapter')} "
            f"unlocked={live_gate.get('unlocked')}"
        )
    session = report.get("session_result") or {}
    if session:
        print(f"session: {json.dumps(session, default=str)}")
    print(f"Final stage: {report.get('final_stage')} ({report.get('final_status')})\n")
    for stage in report.get("stages", []):
        print(f"  {stage['stage_id']} {stage['name']}: {stage['status'].upper()}")
        for finding in stage.get("findings", [])[:3]:
            print(f"    - {finding}")
    if report.get("ralph_status"):
        print(
            f"{Fore.CYAN}Ralph:{Style.RESET_ALL} {report.get('ralph_status')} "
            f"→ next `{report.get('next_stage') or 'DONE'}` (spawn {report.get('spawn')})"
        )
    print(
        f"\n{Fore.WHITE}North star: real AUD at IBKR Australia on the M5, local inference, HIVE bus. "
        f"live_probe never orders. ibkr_paper uses the IBKR paper account. "
        f"ibkr_live needs LIVE_APPROVAL.md and IBKR_TRANSMIT=1.{Style.RESET_ALL}\n"
    )


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.show_graph:
        print(system_mermaid())
        return 0

    if args.export_langgraph:
        mermaid = build_system_graph().get_graph().draw_mermaid()
        with open(args.export_langgraph, "w", encoding="utf-8") as handle:
            handle.write(mermaid)
        print(f"Wrote LangGraph mermaid to {args.export_langgraph}")
        return 0

    if args.ralph:
        ralph_argv = ["--max-spawns", str(args.max_spawns), "--memory-dir", args.memory_dir, "--tickers", args.tickers]
        if args.offline:
            ralph_argv.append("--offline")
        return ralph_main(ralph_argv)

    mode = args.mode
    if args.tick:
        mode = "research_tick"

    follow = args.follow_research_tick
    if args.no_follow_research_tick:
        follow = False
    elif mode == "paper_session" and not args.follow_research_tick:
        follow = True

    shorts = args.shorts or mode in {"ibkr_paper", "ibkr_live"}
    if mode in {"ibkr_paper", "ibkr_live"}:
        from src.factory.inference import assert_local_inference

        assert_local_inference("ollama")

    config = FactoryConfig(
        tickers=[item.strip().upper() for item in args.tickers.split(",") if item.strip()],
        benchmark=args.benchmark.upper(),
        live_trading=args.live_trading,
        accept_loss=args.accept_loss,
        shorts_enabled=shorts,
        evidence_path=args.evidence,
        cost_model=CostModel(),
        gates=GateThresholds(shorts_enabled=shorts),
        research_online=not args.offline,
        memory_dir=args.memory_dir,
        persist_memory=True,
        max_cycles_per_tick=20 if args.oneshot else 1,
        paper_ledger_path=args.ledger,
        broker_state_path=args.broker_state,
        heartbeat_path=f"{args.memory_dir}/heartbeat.json",
        follow_research_tick=follow,
        inference_provider="ollama",
    )

    signal_fn = None
    if mode in {"paper_session", "ibkr_paper", "ibkr_live"}:
        if args.neutral:
            signal_fn = lambda tickers, as_of: {t: {} for t in tickers}  # noqa: E731
        elif args.local:
            from src.factory.fleet import FleetDispatcher, fleet_signal_fn, parse_fleet_hosts

            dispatcher = FleetDispatcher(parse_fleet_hosts(None))
            signal_fn = fleet_signal_fn(model_name=args.local_model, dispatcher=dispatcher)

    try:
        final_state = run_system(
            config,
            mode=mode,
            session_date=args.date,
            follow_research_tick=follow,
            signal_fn=signal_fn,
        )
    except Exception as exc:  # noqa: BLE001 - cron must exit with a message
        print(f"System tick aborted: {exc}")
        return 1

    report = final_state.get("report") or {}
    if args.json:
        print(json.dumps(report, indent=2, default=str))
    else:
        print_report(report)

    ralph_status = report.get("ralph_status")
    if ralph_status == "kill":
        return 1
    if ralph_status in {"continue", "continue_now"}:
        return 2
    if mode in {"ibkr_paper", "ibkr_live"} and (report.get("session_result") or {}).get("submitted") is not None:
        return 0 if not report.get("halted") else 2
    if (report.get("live_gate") or {}).get("unlocked") and mode != "live_probe":
        return 0
    if mode == "live_probe":
        return 2
    if mode == "heartbeat":
        return 0 if report.get("trade_allowed") else 1
    if mode == "paper_session" and not (report.get("session_result") or {}).get("skipped", True):
        return 0
    if ralph_status == "done":
        return 0
    status = report.get("final_status")
    if status == "pass":
        return 0
    if status == "blocked":
        return 2
    return 1


if __name__ == "__main__":
    sys.exit(main())
