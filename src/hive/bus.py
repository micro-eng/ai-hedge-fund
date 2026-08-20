"""Filesystem learning bus shared with project HIVE.

HIVE and this fund co-reside on the M5 Mac. They do not share brokerage
credentials. They share research: features, critic notes, fills, and PnL
in AUD. Orders stay inside this process and IB Gateway.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path


DEFAULT_BUS = os.environ.get("HIVE_BUS_PATH", "data/hive")


class HiveBus:
    def __init__(self, root: str | Path | None = None):
        self.root = Path(root or DEFAULT_BUS)
        self.inbound = self.root / "inbound"
        self.outbound = self.root / "outbound"
        self.inbound.mkdir(parents=True, exist_ok=True)
        self.outbound.mkdir(parents=True, exist_ok=True)
        handshake = self.root / "handshake.json"
        if not handshake.exists():
            handshake.write_text(
                json.dumps(
                    {
                        "fund": "micro-eng/ai-hedge-fund",
                        "peer": "HIVE",
                        "currency": "AUD",
                        "venue": "IBKR_AU",
                        "rule": "HIVE may write hypotheses to inbound/. This fund writes fills and critic notes to outbound/. Neither side places the other's orders.",
                        "created_at": datetime.now(timezone.utc).isoformat(),
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )

    def publish(self, kind: str, payload: dict) -> Path:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        path = self.outbound / f"{stamp}-{kind}.json"
        line = {
            "kind": kind,
            "written_at": datetime.now(timezone.utc).isoformat(),
            "payload": payload,
        }
        path.write_text(json.dumps(line, indent=2, default=str), encoding="utf-8")
        ledger = self.outbound / "events.jsonl"
        with ledger.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(line, default=str) + "\n")
        return path

    def consume_inbound(self) -> list[dict]:
        notes: list[dict] = []
        for path in sorted(self.inbound.glob("*.json")):
            try:
                notes.append(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, json.JSONDecodeError):
                continue
        return notes

    def hive_features(self) -> dict[str, dict]:
        """Optional per-ticker features HIVE dropped for this session."""
        merged: dict[str, dict] = {}
        for note in self.consume_inbound():
            features = (note.get("payload") or note).get("features") or {}
            if isinstance(features, dict):
                for ticker, payload in features.items():
                    if isinstance(payload, dict):
                        bucket = merged.setdefault(str(ticker).upper(), {})
                        bucket["hive_agent"] = payload
        return merged
