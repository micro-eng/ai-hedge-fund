"""Heartbeat, fleet dispatch, and fundamentals embargo (the three blocker fixes)."""

import os

from src.factory.fleet import FleetDispatcher, fleet_signal_fn, parse_fleet_hosts
from src.factory.heartbeat import heartbeat, read_heartbeat
from src.tools.api import apply_publication_embargo


def test_heartbeat_green_when_vendor_and_fleet_up(tmp_path):
    out = tmp_path / "hb.json"
    payload = heartbeat(
        tickers=["AAPL"],
        date="2026-08-19",
        price_fn=lambda t, d: {"open": 100.0, "close": 101.0},
        fleet_hosts=["http://mbp1.local:11434"],
        out_path=str(out),
        probe=lambda host: True,
    )
    assert payload["trade_allowed"] is True
    assert read_heartbeat(str(out))["vendor_ok"] is True


def test_heartbeat_red_on_vendor_error(tmp_path):
    def broken(t, d):
        raise RuntimeError("401 missing api key")

    payload = heartbeat(
        tickers=["AAPL"],
        date="2026-08-19",
        price_fn=broken,
        fleet_hosts=[],
        out_path=str(tmp_path / "hb.json"),
    )
    assert payload["trade_allowed"] is False
    assert payload["vendor"]["AAPL"]["status"] == "error"


def test_heartbeat_red_when_whole_fleet_down(tmp_path):
    payload = heartbeat(
        tickers=["AAPL"],
        date="2026-08-19",
        price_fn=lambda t, d: {"open": 1.0, "close": 1.0},
        fleet_hosts=["http://a:11434", "http://b:11434"],
        out_path=str(tmp_path / "hb.json"),
        probe=lambda host: False,
    )
    assert payload["fleet_ok"] is False
    assert payload["trade_allowed"] is False


def test_parse_fleet_hosts_normalizes():
    hosts = parse_fleet_hosts("mbp1.local, http://mbp2.local:11434 ,mbp3.local:9999")
    assert hosts == ["http://mbp1.local:11434", "http://mbp2.local:11434", "http://mbp3.local:9999"]


def test_dispatcher_round_robins_healthy_hosts_only():
    hosts = ["http://a:11434", "http://b:11434", "http://c:11434"]
    dispatcher = FleetDispatcher(hosts, probe=lambda h: h != "http://b:11434")
    picks = [dispatcher.next_host() for _ in range(4)]
    assert picks == ["http://a:11434", "http://c:11434", "http://a:11434", "http://c:11434"]


def test_fleet_signal_fn_pins_each_analyst_to_a_host():
    seen_hosts = []

    def fake_runner(**kwargs):
        seen_hosts.append(os.environ.get("OLLAMA_BASE_URL"))
        analyst = kwargs["selected_analysts"][0]
        return {"analyst_signals": {f"{analyst}_agent": {"AAPL": {"signal": "bullish", "confidence": 70}}}}

    dispatcher = FleetDispatcher(["http://a:11434", "http://b:11434"], probe=lambda h: True)
    signal_fn = fleet_signal_fn(
        model_name="qwen3:14b",
        analysts=["technical_analyst", "fundamentals_analyst"],
        dispatcher=dispatcher,
        runner=fake_runner,
    )
    signals = signal_fn(["AAPL"], "2026-08-19")
    assert seen_hosts == ["http://a:11434", "http://b:11434"]
    assert len(signals["AAPL"]) == 2
    assert os.environ.get("OLLAMA_BASE_URL") != "http://b:11434"  # env restored


def test_embargo_shifts_fundamentals_date(monkeypatch):
    monkeypatch.setenv("FUNDAMENTALS_EMBARGO_DAYS", "45")
    assert apply_publication_embargo("2026-08-19") == "2026-07-05"
    monkeypatch.setenv("FUNDAMENTALS_EMBARGO_DAYS", "0")
    assert apply_publication_embargo("2026-08-19") == "2026-08-19"
    monkeypatch.delenv("FUNDAMENTALS_EMBARGO_DAYS")
    assert apply_publication_embargo("2026-08-19") == "2026-08-19"
