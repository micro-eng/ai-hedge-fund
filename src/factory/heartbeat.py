"""Heartbeat: data vendor and local-LLM fleet health, written to project memory.

Blocker #1 fix: a silent vendor outage must look like an outage, not a quiet
market. Cron this before the daily session; the graph keeps moving only on a
green heartbeat, and a red one is recorded evidence, not a mystery.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from src.factory.fleet import DEFAULT_OLLAMA_PORT, parse_fleet_hosts, probe_host

PriceFn = Callable[[str, str], dict[str, float]]


def check_data_vendor(tickers: list[str], date: str, price_fn: PriceFn) -> dict:
    results = {}
    for ticker in tickers:
        try:
            bar = price_fn(ticker, date)
            ok = bool(bar) and float(bar.get("close") or 0.0) > 0.0
            results[ticker] = {"status": "ok" if ok else "stale", "close": bar.get("close") if bar else None}
        except Exception as exc:  # noqa: BLE001 - a heartbeat reports, it never crashes
            results[ticker] = {"status": "error", "detail": str(exc)[:200]}
    return results


def check_fleet(hosts: list[str], probe=probe_host) -> dict:
    return {host: {"status": "up" if probe(host) else "down"} for host in hosts}


def heartbeat(
    *,
    tickers: list[str],
    date: str,
    price_fn: PriceFn,
    fleet_hosts: list[str] | None = None,
    out_path: str = "memory/heartbeat.json",
    probe=probe_host,
) -> dict:
    vendor = check_data_vendor(tickers, date, price_fn)
    fleet = check_fleet(fleet_hosts or [], probe=probe) if fleet_hosts else {}
    vendor_ok = all(row["status"] == "ok" for row in vendor.values()) and bool(vendor)
    fleet_ok = (not fleet) or any(row["status"] == "up" for row in fleet.values())
    payload = {
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "date": date,
        "vendor": vendor,
        "vendor_ok": vendor_ok,
        "fleet": fleet,
        "fleet_ok": fleet_ok,
        "trade_allowed": vendor_ok and fleet_ok,
    }
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def read_heartbeat(out_path: str = "memory/heartbeat.json") -> dict:
    path = Path(out_path)
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Vendor + local-LLM fleet heartbeat. Exit 0 = trade allowed.")
    parser.add_argument("--tickers", type=str, default="AAPL,MSFT,NVDA")
    parser.add_argument("--date", type=str, default=datetime.now().strftime("%Y-%m-%d"))
    parser.add_argument("--fleet", type=str, default="", help=f"Comma-separated Ollama hosts (default from OLLAMA_FLEET env, port {DEFAULT_OLLAMA_PORT})")
    parser.add_argument("--out", type=str, default="memory/heartbeat.json")
    args = parser.parse_args(argv)

    from src.factory.daily import default_price_fn

    hosts = parse_fleet_hosts(args.fleet) if args.fleet else parse_fleet_hosts(None)
    payload = heartbeat(
        tickers=[t.strip().upper() for t in args.tickers.split(",") if t.strip()],
        date=args.date,
        price_fn=default_price_fn,
        fleet_hosts=hosts,
        out_path=args.out,
    )
    print(json.dumps(payload, indent=2))
    return 0 if payload["trade_allowed"] else 1


if __name__ == "__main__":
    sys.exit(main())
