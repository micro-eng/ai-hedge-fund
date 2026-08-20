"""Interactive Brokers Australia wiring point.

`IbkrProbe` remains read-only. Order routing lives in `src/factory/ibkr_live.py`
(`IbkrAustraliaBroker`) and is only constructed from the LIVE_BROKER node.
"""

from __future__ import annotations

from pathlib import Path

IBKR_LIVE_ADAPTER_PATH = Path(__file__).with_name("ibkr_live.py")


class IbkrProbe:
    """Read-only IBKR/TWS probe. Structurally cannot submit orders."""

    def connect(self, host: str = "127.0.0.1", port: int = 4002, client_id: int = 7) -> dict:
        return {
            "status": "stub",
            "host": host,
            "port": port,
            "client_id": client_id,
            "connected": False,
            "detail": "Probe is read-only. Paper=4002 live=4001 on the M5 IB Gateway.",
            "venue": "IBKR_AU",
            "currency": "AUD",
        }

    def qualify_contract(self, symbol: str) -> dict:
        from src.factory.venue import classify_symbol

        return classify_symbol(symbol)

    def account_summary(self) -> dict:
        return {
            "accounts": [],
            "NetLiquidation": None,
            "orders_supported": False,
            "currency": "AUD",
        }


def live_adapter_present() -> bool:
    return IBKR_LIVE_ADAPTER_PATH.is_file()
