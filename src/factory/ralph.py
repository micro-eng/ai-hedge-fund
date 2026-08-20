"""Ralph loop: spawn a fresh factory tick until handover says stop.

Each iteration is a new process. It must read project memory and handover
notes. This is the only supported way to walk S0–S9.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from src.factory.memory import load_state


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Ralph-loop the Alpha Factory with fresh spawns.")
    parser.add_argument("--max-spawns", type=int, default=12)
    parser.add_argument("--memory-dir", type=str, default="memory")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--tickers", type=str, default="AAPL,MSFT,NVDA")
    parser.add_argument("--python", type=str, default=sys.executable)
    return parser.parse_args(argv)


def spawn_tick(args: argparse.Namespace, spawn_index: int) -> int:
    command = [
        args.python,
        "-m",
        "src.factory.system",
        "--mode",
        "research_tick",
        "--memory-dir",
        args.memory_dir,
        "--tickers",
        args.tickers,
    ]
    if args.offline:
        command.append("--offline")
    print(f"\n=== Ralph spawn {spawn_index} ===")
    print(" ".join(command))
    completed = subprocess.run(command, check=False)
    return completed.returncode


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    Path(args.memory_dir).mkdir(parents=True, exist_ok=True)
    last_code = 0
    for index in range(1, args.max_spawns + 1):
        last_code = spawn_tick(args, index)
        snapshot = load_state(args.memory_dir)
        status = snapshot.get("ralph_status") or ""
        nxt = snapshot.get("next_stage")
        print(f"handover: status={status} next={nxt} code={last_code}")
        if status in {"done", "kill"}:
            return 1 if status == "kill" else 0
        if last_code == 1 and status != "continue":
            return last_code
    print("Ralph hit --max-spawns. Fresh agents may continue from memory/HANDOVER.md.")
    return 2


if __name__ == "__main__":
    sys.exit(main())
