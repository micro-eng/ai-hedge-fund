"""Interactive Brokers wiring point. Probe-only until the live gates open.

This module is intentionally unable to submit orders. `IbkrProbe` has no
`place_order`, `submit`, or `cancel` methods. The unified graph's LIVE_BROKER
node is the only constructor site for `LiveBroker`, which raises
`LiveBrokerLocked` until all four unlock conditions pass *and* a reviewed
adapter PR lands (`src/factory/ibkr_live.py`). Do not add order routing here.
"""

from __future__ import annotations

from pathlib import Path

# Reviewed live adapter (with place_order and the $1,000 cap in code) must live
# in this file after a human-reviewed PR. Its absence is the fourth lock.
IBKR_LIVE_ADAPTER_PATH = Path(__file__).with_name("ibkr_live.py")


class IbkrProbe:
    """Read-only IBKR/TWS probe. Structurally cannot submit orders."""

    def connect(self, host: str = "127.0.0.1", port: int = 7497, client_id: int = 1) -> dict:
        return {
            "status": "stub",
            "host": host,
            "port": port,
            "client_id": client_id,
            "connected": False,
            "detail": "No TWS/Gateway in this process. Probe is read-only; no orders exist on this interface.",
        }

    def qualify_contract(self, symbol: str) -> dict:
        return {
            "symbol": symbol,
            "qualified": False,
            "secType": "STK",
            "exchange": "SMART",
            "currency": "USD",
        }

    def account_summary(self) -> dict:
        return {
            "accounts": [],
            "NetLiquidation": None,
            "orders_supported": False,
        }


def live_adapter_present() -> bool:
    """True only after a reviewed PR adds src/factory/ibkr_live.py."""
    return IBKR_LIVE_ADAPTER_PATH.is_file()
