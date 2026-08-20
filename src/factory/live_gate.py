"""Four unlock conditions for the LIVE_BROKER node. Recomputed every probe.

None of these is a config flag. A missing file, a short paper ledger, a cap
above $1,000, or a missing reviewed adapter keeps the door locked.
"""

from __future__ import annotations

import json
from pathlib import Path

from src.factory.config import GateThresholds
from src.factory.ibkr import live_adapter_present
from src.factory.memory import load_state

APPROVAL_NAME = "LIVE_APPROVAL.md"
MAX_LIVE_NOTIONAL = 1000.0


def _approval_accepts_total_loss(path: Path) -> bool:
    if not path.is_file():
        return False
    try:
        text = path.read_text(encoding="utf-8").lower()
    except OSError:
        return False
    if "i accept total loss" not in text and "accept total loss" not in text:
        return False
    if "notional" not in text:
        return False
    return True


def _ledger_sessions_and_spy(ledger_path: str) -> tuple[int, bool]:
    path = Path(ledger_path)
    if not path.exists():
        return 0, False
    rows = []
    try:
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    except OSError:
        return 0, False
    if not rows:
        return 0, False
    first_nav = rows[0].get("nav")
    last_nav = rows[-1].get("nav")
    first_bench = rows[0].get("benchmark_close")
    last_bench = rows[-1].get("benchmark_close")
    beats = False
    try:
        if first_nav and last_nav and first_bench and last_bench and float(first_bench) > 0 and float(first_nav) > 0:
            book = float(last_nav) / float(first_nav)
            spy = float(last_bench) / float(first_bench)
            beats = book > spy
    except (TypeError, ValueError, ZeroDivisionError):
        beats = False
    return len(rows), beats


def evaluate_live_gate(
    *,
    memory_dir: str,
    gates: GateThresholds | None = None,
    stage_results: dict | None = None,
    paper_ledger_path: str = "data/factory/paper_ledger.jsonl",
) -> dict:
    """Return the four booleans plus `unlocked`. Never cache across ticks."""
    gates = gates or GateThresholds()
    saved = load_state(memory_dir)
    results = stage_results if stage_results is not None else (saved.get("stage_results") or {})
    s6 = results.get("S6") or {}
    s6_status_pass = s6.get("status") == "pass"
    sessions_from_stage = int((s6.get("metrics") or {}).get("paper_sessions") or 0)
    ledger_sessions, beats_spy = _ledger_sessions_and_spy(paper_ledger_path)
    sessions = max(sessions_from_stage, ledger_sessions, int(saved.get("paper_sessions") or 0))
    s6_pass = bool(s6_status_pass and sessions >= gates.min_paper_days and beats_spy)

    approval_path = Path(memory_dir) / APPROVAL_NAME
    loss_acceptance = _approval_accepts_total_loss(approval_path)
    notional_cap = float(gates.live_micro_max_notional) <= MAX_LIVE_NOTIONAL
    reviewed_adapter = live_adapter_present()
    unlocked = s6_pass and loss_acceptance and notional_cap and reviewed_adapter
    return {
        "s6_pass": s6_pass,
        "loss_acceptance": loss_acceptance,
        "notional_cap": notional_cap,
        "reviewed_adapter": reviewed_adapter,
        "unlocked": unlocked,
        "paper_sessions": sessions,
        "paper_beats_spy": beats_spy,
        "max_notional": float(gates.live_micro_max_notional),
    }
