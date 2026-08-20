"""Local LLM fleet dispatcher for Ollama hosts (blocker #2 fix).

Point OLLAMA_FLEET at every machine running Ollama on your LAN, e.g.:

    export OLLAMA_FLEET="http://mbp1.local:11434,http://mbp2.local:11434,http://mbp3.local:11434,http://mbp4.local:11434"

The dispatcher health-checks hosts and round-robins analyst calls across the
survivors. The repo's Ollama client reads OLLAMA_BASE_URL per call, so each
dispatched call is pinned to one host. Zero API spend; signals stay local.
"""

from __future__ import annotations

import os
from typing import Callable

import requests

DEFAULT_OLLAMA_PORT = 11434


def parse_fleet_hosts(raw: str | None) -> list[str]:
    value = raw if raw is not None else os.environ.get("OLLAMA_FLEET", "")
    hosts: list[str] = []
    for item in value.split(","):
        host = item.strip()
        if not host:
            continue
        if not host.startswith("http"):
            host = f"http://{host}"
        if host.count(":") < 2:  # no port after scheme
            host = f"{host}:{DEFAULT_OLLAMA_PORT}"
        hosts.append(host.rstrip("/"))
    if not hosts:
        hosts = [os.environ.get("OLLAMA_BASE_URL", f"http://localhost:{DEFAULT_OLLAMA_PORT}").rstrip("/")]
    return hosts


def probe_host(host: str, timeout: float = 2.0) -> bool:
    try:
        response = requests.get(f"{host}/api/tags", timeout=timeout)
        return response.status_code == 200
    except requests.RequestException:
        return False


class FleetDispatcher:
    """Round-robin over healthy Ollama hosts. Recheck on demand, never crash."""

    def __init__(self, hosts: list[str] | None = None, probe: Callable[[str], bool] = probe_host):
        self.hosts = hosts or parse_fleet_hosts(None)
        self.probe = probe
        self._cursor = 0
        self._healthy: list[str] = []

    def refresh(self) -> list[str]:
        self._healthy = [host for host in self.hosts if self.probe(host)]
        return self._healthy

    def healthy(self) -> list[str]:
        if not self._healthy:
            self.refresh()
        return self._healthy

    def next_host(self) -> str | None:
        healthy = self.healthy()
        if not healthy:
            return None
        host = healthy[self._cursor % len(healthy)]
        self._cursor += 1
        return host

    def dispatch(self, call: Callable[[], dict], host: str) -> dict:
        """Pin one call to one host via the env the Ollama client reads."""
        previous = os.environ.get("OLLAMA_BASE_URL")
        os.environ["OLLAMA_BASE_URL"] = host
        try:
            return call()
        finally:
            if previous is None:
                os.environ.pop("OLLAMA_BASE_URL", None)
            else:
                os.environ["OLLAMA_BASE_URL"] = previous


def fleet_signal_fn(
    *,
    model_name: str,
    analysts: list[str] | None = None,
    dispatcher: FleetDispatcher | None = None,
    runner: Callable[..., dict] | None = None,
):
    """Build a daily-loop signal_fn that spreads analysts across the local fleet.

    Each analyst runs as its own call pinned to the next healthy host, so four
    MacBooks genuinely share the load instead of one melting.
    """
    selected = analysts or ["technical_analyst", "fundamentals_analyst", "valuation_analyst"]
    fleet = dispatcher or FleetDispatcher()

    def signal_fn(tickers: list[str], as_of: str) -> dict[str, dict]:
        if runner is None:
            from src.main import run_hedge_fund as _runner
        else:
            _runner = runner
        per_ticker: dict[str, dict] = {t: {} for t in tickers}
        for analyst in selected:
            host = fleet.next_host()
            if host is None:
                raise RuntimeError(
                    "No healthy Ollama host in the fleet. Check OLLAMA_FLEET and the heartbeat before trading."
                )

            def call(_analyst=analyst):
                return _runner(
                    tickers=tickers,
                    start_date=as_of,
                    end_date=as_of,
                    portfolio={"cash": 0.0, "positions": {}},
                    selected_analysts=[_analyst],
                    model_name=model_name,
                    model_provider="Ollama",
                    portfolio_mode="rules",
                )

            output = fleet.dispatch(call, host) or {}
            for agent, signals in (output.get("analyst_signals") or {}).items():
                if agent == "risk_management_agent":
                    continue
                for ticker, payload in (signals or {}).items():
                    if ticker in per_ticker and isinstance(payload, dict):
                        per_ticker[ticker][agent] = payload
        return per_ticker

    return signal_fn
