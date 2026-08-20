"""CLI for the Alpha Factory operating graph."""

from __future__ import annotations

import argparse
import json
import sys

from colorama import Fore, Style, init

from src.factory.config import CostModel, FactoryConfig, GateThresholds
from src.factory.graph import build_factory_graph, factory_mermaid, run_factory
from src.factory.ralph import main as ralph_main

init(autoreset=True)

STATUS_COLOR = {
    "pass": Fore.GREEN,
    "fail": Fore.RED,
    "blocked": Fore.YELLOW,
    "kill": Fore.RED + Style.BRIGHT,
}


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the Alpha Factory staged graph. This does not print money; it enforces kill gates."
    )
    parser.add_argument("--tickers", type=str, default="AAPL,MSFT,NVDA")
    parser.add_argument("--benchmark", type=str, default="SPY")
    parser.add_argument("--evidence", type=str, default=None, help="JSON evidence file for S4+")
    parser.add_argument("--live-trading", action="store_true", help="Will be killed at S0. Do not use.")
    parser.add_argument("--accept-loss", action="store_true", help="Required in addition to S6 pass before S7 even considers live.")
    parser.add_argument("--shorts", action="store_true")
    parser.add_argument("--show-graph", action="store_true", help="Print the Mermaid operating graph and exit")
    parser.add_argument("--export-langgraph", type=str, default=None, help="Write LangGraph mermaid to this path")
    parser.add_argument("--json", action="store_true", help="Print the full report as JSON")
    parser.add_argument("--offline", action="store_true", help="Skip arXiv/HF/Semantic Scholar harvest; seed playbook only")
    parser.add_argument("--tick", action="store_true", help="One stage cycle then handover (default). Fresh agents continue.")
    parser.add_argument("--oneshot", action="store_true", help="Escape hatch: walk many cycles in this process. Discouraged.")
    parser.add_argument("--ralph", action="store_true", help="Spawn fresh --tick processes until done/kill/max-spawns")
    parser.add_argument("--memory-dir", type=str, default="memory")
    parser.add_argument("--max-spawns", type=int, default=12)
    return parser.parse_args(argv)


def print_report(report: dict) -> None:
    print(f"\n{Fore.WHITE}{Style.BRIGHT}ALPHA FACTORY REPORT{Style.RESET_ALL}")
    print(report.get("charter", ""))
    if report.get("halted"):
        print(f"{Fore.YELLOW}Halted:{Style.RESET_ALL} {report.get('halt_reason')}")
    print(f"Final stage: {report.get('final_stage')} ({report.get('final_status')})\n")
    for stage in report.get("stages", []):
        color = STATUS_COLOR.get(stage.get("status"), "")
        print(f"{color}{stage['stage_id']} {stage['name']}: {stage['status'].upper()}{Style.RESET_ALL}")
        for finding in stage.get("findings", [])[:4]:
            print(f"  - {finding}")
        if stage.get("required_actions"):
            print(f"  next: {stage['required_actions'][0]}")
        print()
    if report.get("ralph_status"):
        print(f"{Fore.CYAN}Ralph:{Style.RESET_ALL} {report.get('ralph_status')} → next `{report.get('next_stage') or 'DONE'}` (spawn {report.get('spawn')})")
    if report.get("open_feedback"):
        print(f"{Fore.MAGENTA}Critic feedback sent back:{Style.RESET_ALL}")
        for item in report["open_feedback"][:4]:
            print(f"  <- {item}")
    if report.get("next_required_actions"):
        print(f"{Fore.CYAN}Required to advance:{Style.RESET_ALL}")
        for action in report["next_required_actions"]:
            print(f"  -> {action}")
    reviews = report.get("critic") or []
    if reviews:
        last_review = reviews[-1]
        print(f"\n{Fore.MAGENTA}{Style.BRIGHT}HARSH CRITIC ({last_review.get('verdict', '').upper()}){Style.RESET_ALL}")
        for line in (last_review.get("dissent") or [])[:4]:
            print(f"  ! {line}")
        for line in (last_review.get("forced_reasoning") or [])[:3]:
            print(f"  alt: {line}")
    playbook = report.get("playbook") or []
    if playbook:
        print(f"\n{Fore.CYAN}PLAYBOOK (critic idle → research){Style.RESET_ALL}")
        for item in playbook[:5]:
            print(f"  - {item.get('source', 'seed')}: {item.get('title')}")
    print(
        f"\n{Fore.WHITE}There is no money printer. A PASS on S0–S3 only means the plumbing is honest.{Style.RESET_ALL}\n"
    )


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.show_graph:
        print(factory_mermaid())
        return 0

    if args.export_langgraph:
        mermaid = build_factory_graph().get_graph().draw_mermaid()
        with open(args.export_langgraph, "w", encoding="utf-8") as handle:
            handle.write(mermaid)
        print(f"Wrote LangGraph mermaid to {args.export_langgraph}")
        return 0

    if args.ralph:
        ralph_argv = ["--max-spawns", str(args.max_spawns), "--memory-dir", args.memory_dir, "--tickers", args.tickers]
        if args.offline:
            ralph_argv.append("--offline")
        return ralph_main(ralph_argv)

    if args.oneshot:
        print(f"{Fore.YELLOW}--oneshot is an escape hatch. Ralph ticks are the supported path.{Style.RESET_ALL}")

    config = FactoryConfig(
        tickers=[item.strip().upper() for item in args.tickers.split(",") if item.strip()],
        benchmark=args.benchmark.upper(),
        live_trading=args.live_trading,
        accept_loss=args.accept_loss,
        shorts_enabled=args.shorts,
        evidence_path=args.evidence,
        cost_model=CostModel(),
        gates=GateThresholds(shorts_enabled=args.shorts),
        research_online=not args.offline,
        memory_dir=args.memory_dir,
        persist_memory=True,
        max_cycles_per_tick=20 if args.oneshot else 1,
    )
    final_state = run_factory(config)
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
