"""Project memory, handover notes, and checkpoints for Ralph loops.

A single factory invoke is one tick. The rest of the graph is walked by
fresh processes that read these files. Do not keep chatting in one agent.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

STAGE_ORDER = ["S0", "S1", "S2", "S3", "S4", "S5", "S6", "S7", "S8", "S9"]


def memory_paths(memory_dir: str) -> dict[str, Path]:
    root = Path(memory_dir)
    history = root / "history"
    return {
        "root": root,
        "project": root / "PROJECT.md",
        "handover": root / "HANDOVER.md",
        "state": root / "STATE.json",
        "inbox": root / "critic_inbox.jsonl",
        "history": history,
    }


def load_state(memory_dir: str) -> dict:
    path = memory_paths(memory_dir)["state"]
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _ensure_root(memory_dir: str) -> dict[str, Path]:
    paths = memory_paths(memory_dir)
    paths["root"].mkdir(parents=True, exist_ok=True)
    paths["history"].mkdir(parents=True, exist_ok=True)
    return paths


def append_inbox(memory_dir: str, review: dict) -> None:
    paths = _ensure_root(memory_dir)
    with paths["inbox"].open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(review, default=str) + "\n")


def write_memory(
    *,
    memory_dir: str,
    spawn: int,
    current_stage: str,
    next_stage: str | None,
    ralph_status: str,
    stage_results: dict,
    evidence: dict,
    critic_reviews: list,
    playbook: list,
    open_feedback: list,
    halt_reason: str,
) -> None:
    paths = _ensure_root(memory_dir)
    snapshot = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "spawn": spawn,
        "current_stage": current_stage,
        "next_stage": next_stage,
        "ralph_status": ralph_status,
        "halt_reason": halt_reason,
        "stage_results": stage_results,
        "evidence": evidence,
        "open_feedback": open_feedback,
        "playbook_titles": [item.get("title") for item in (playbook or [])[:12]],
        "critic_tail": (critic_reviews or [])[-3:],
    }
    paths["state"].write_text(json.dumps(snapshot, indent=2, default=str), encoding="utf-8")
    history_name = f"spawn-{spawn:04d}-{current_stage}.json"
    (paths["history"] / history_name).write_text(json.dumps(snapshot, indent=2, default=str), encoding="utf-8")

    last_review = (critic_reviews or [{}])[-1]
    dissent = last_review.get("dissent") or []
    forced = last_review.get("forced_reasoning") or open_feedback or []
    open_lines = "\n".join(f"- {item}" for item in (open_feedback or forced)[:8]) or "- (none)"
    playbook_lines = "\n".join(f"- {title}" for title in snapshot["playbook_titles"][:6]) or "- (empty)"
    status_lines = []
    for stage_id in STAGE_ORDER:
        row = (stage_results or {}).get(stage_id)
        if row:
            status_lines.append(f"- {stage_id}: {row.get('status')}")
    project = f"""# Alpha Factory project memory

Updated: {snapshot["updated_at"]}
Spawn: {spawn}
Ralph status: `{ralph_status}`
Last stage: `{current_stage}`
Next stage for a fresh agent: `{next_stage or "DONE"}`

## Constraints

- There is no money printer.
- Do not one-shot S0–S9 in a single agent.
- Read this file and `HANDOVER.md` before doing work.
- Run one tick, write memory, stop, spawn a fresh agent.

## Pipeline status

{chr(10).join(status_lines) or "- (no stages yet)"}

## Open critic items

{open_lines}

## Halt / block reason

{halt_reason or "(none)"}

## Playbook (latest harvest)

{playbook_lines}
"""
    paths["project"].write_text(project, encoding="utf-8")

    spawn_next = spawn + 1
    command = "python -m src.factory.system --mode research_tick --offline"
    if ralph_status == "kill":
        next_block = "Do not spawn another agent. The charter killed the run."
    elif ralph_status == "done":
        next_block = "Pipeline exhausted. Do not start live trading. Review PROJECT.md."
    else:
        next_block = f"""Spawn a **fresh** agent. Do not continue this session.

1. Read `memory/PROJECT.md` and `memory/STATE.json`.
2. Run `{command}`.
3. Stop after that tick. Update handover. Loop (Ralph).
"""

    handover = f"""# Handover note for spawn {spawn_next}

This graph cannot be one-shotted. Critic feedback was injected back into
evidence and open items. A new agent must pick up `{next_stage or "DONE"}`.

## You are a new agent

Do not resume a long chat. Do not run `--oneshot`.

## Last spawn ({spawn}) did

- Stage: `{current_stage}`
- Ralph status: `{ralph_status}`
- Critic verdict: `{last_review.get("verdict", "n/a")}`

## Critic feedback sent back into the graph

{chr(10).join("- " + line for line in dissent[:5]) or "- (none)"}

## Forced alternative tests

{chr(10).join("- " + line for line in forced[:5]) or "- (none)"}

## Next

{next_block}

## Ralph loop

```bash
python -m src.factory.ralph --max-spawns 12 --offline
```
"""
    paths["handover"].write_text(handover, encoding="utf-8")
