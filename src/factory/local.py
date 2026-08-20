"""Local-first doctor for the Alpha Factory.

Cloud agents cannot keep `memory/`, cannot see the Ollama LAN fleet, and do
not hold the paper ledger. This module bootstraps the operator machine and
refuses to pretend a Cursor Cloud VM is a trading host.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from src.factory.fleet import parse_fleet_hosts, probe_host

REPO_MARKERS = ("pyproject.toml", "src/factory/system.py")
LOCAL_DIRS = ("memory", "memory/history", "data/factory", "logs")
VENDOR_KEY = "FINANCIAL_DATASETS_API_KEY"


def repo_root(start: Path | None = None) -> Path:
    here = (start or Path.cwd()).resolve()
    for candidate in (here, *here.parents):
        if all((candidate / marker).exists() for marker in REPO_MARKERS):
            return candidate
    return here


def in_cursor_cloud() -> bool:
    """True on Cursor Cloud Agent VMs. Local Cursor Desktop should be false."""
    if Path("/opt/cursor/cloud-agent-tools").is_dir():
        return True
    if os.environ.get("CURSOR_AGENT") and Path("/workspace").is_dir() and Path("/opt/cursor").is_dir():
        return True
    return False


def _key_configured(name: str) -> bool:
    value = os.environ.get(name, "").strip()
    if not value or value.startswith("your-"):
        return False
    return True


def doctor(
    *,
    root: Path | None = None,
    bootstrap: bool = False,
    probe=probe_host,
    cloud: bool | None = None,
) -> dict:
    root = repo_root(root)
    env_file = root / ".env"
    if env_file.exists():
        from dotenv import load_dotenv

        load_dotenv(env_file, override=False)

    created: list[str] = []
    if bootstrap:
        for rel in LOCAL_DIRS:
            path = root / rel
            if not path.exists():
                path.mkdir(parents=True, exist_ok=True)
                created.append(str(path))
        example = root / ".env.example"
        if example.exists() and not env_file.exists():
            env_file.write_text(example.read_text(encoding="utf-8"), encoding="utf-8")
            created.append(str(env_file))

    missing_dirs = [rel for rel in LOCAL_DIRS if not (root / rel).is_dir()]
    hosts = parse_fleet_hosts(None)
    fleet = {host: {"status": "up" if probe(host) else "down"} for host in hosts}
    fleet_ok = any(row["status"] == "up" for row in fleet.values()) if fleet else False
    cloud_vm = in_cursor_cloud() if cloud is None else cloud
    vendor_ok = _key_configured(VENDOR_KEY)
    report = {
        "root": str(root),
        "cloud_agent": cloud_vm,
        "python": sys.version.split()[0],
        "env_file": env_file.exists(),
        "vendor_key_configured": vendor_ok,
        "ollama_fleet": os.environ.get("OLLAMA_FLEET", ""),
        "fleet": fleet,
        "fleet_ok": fleet_ok,
        "missing_dirs": missing_dirs,
        "created": created,
        "memory_dir": str(root / "memory"),
        "broker_state": str(root / "data/factory/paper_broker.json"),
        "ledger": str(root / "data/factory/paper_ledger.jsonl"),
        "next": [],
        "blockers": [],
    }
    if cloud_vm:
        report["blockers"].append(
            "This process is a Cursor Cloud Agent. memory/, the paper ledger, and "
            "OLLAMA_FLEET on your LAN do not survive here. Stop using Cloud Agents "
            "for this repo. Open the checkout in Cursor Desktop (local agent)."
        )
        report["next"].append("Read docs/LOCAL.md and run this doctor on a machine on your LAN.")
    if missing_dirs:
        report["blockers"].append(f"Missing local dirs: {', '.join(missing_dirs)}. Re-run with --bootstrap.")
    if not env_file.exists():
        report["blockers"].append("No .env. Copy .env.example and set FINANCIAL_DATASETS_API_KEY plus OLLAMA_FLEET.")
    elif not vendor_ok:
        report["blockers"].append("FINANCIAL_DATASETS_API_KEY is missing. Heartbeat and paper sessions need the vendor.")
    if not fleet_ok:
        report["blockers"].append(
            "No Ollama host answered /api/tags. Start Ollama locally or set OLLAMA_FLEET to LAN URLs."
        )
    if not report["blockers"]:
        report["next"] = [
            "python -m src.factory.system --mode heartbeat --tickers AAPL,MSFT,NVDA",
            "python -m src.factory.system --mode paper_session --local --offline --no-follow-research-tick",
            "python -m src.factory.system --mode research_tick --offline",
        ]
    return report


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Bootstrap and check the local Alpha Factory operator. Cloud VMs fail this on purpose."
    )
    parser.add_argument("--bootstrap", action="store_true", help="Create memory/, data/factory/, logs/, and .env from example")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--allow-cloud", action="store_true", help="Do not fail just because this is a cloud VM (tests only)")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    report = doctor(bootstrap=args.bootstrap)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print("Alpha Factory local doctor")
        print(f"  root: {report['root']}")
        print(f"  cloud_agent: {report['cloud_agent']}")
        print(f"  .env: {report['env_file']}  vendor_key: {report['vendor_key_configured']}")
        print(f"  fleet_ok: {report['fleet_ok']}")
        for host, row in (report["fleet"] or {}).items():
            print(f"    {host}: {row['status']}")
        if report["created"]:
            print("  created:")
            for item in report["created"]:
                print(f"    + {item}")
        if report["blockers"]:
            print("  blockers:")
            for item in report["blockers"]:
                print(f"    ! {item}")
        if report["next"]:
            print("  next:")
            for item in report["next"]:
                print(f"    $ {item}")
        print("\nThis graph is local-first. See docs/LOCAL.md.")
    if report["cloud_agent"] and not args.allow_cloud:
        return 3
    if report["blockers"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
