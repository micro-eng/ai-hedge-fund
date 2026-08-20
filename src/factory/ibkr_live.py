"""IBKR Australia adapter. Runs on the M5 next to IB Gateway, not in this cloud VM.

Paper: Gateway port 4002. Live: port 4001. The human logs into Gateway on the
Mac; this process never receives an IBKR password. Transmit stays off unless
IBKR_TRANSMIT=1, so the first live session is a preview of tickets.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime, timezone

from src.factory.risk import BookRisk, RiskRejected, check_ticket
from src.factory.venue import BASE_CURRENCY, VENUE_AFSL, VENUE_LEGAL, classify_symbol, ibkr_host_ports


class IbkrNotConnected(RuntimeError):
    pass


@dataclass
class FakeIBClient:
    """In-process stand-in so CI and dry runs never talk to TWS."""

    host: str = "127.0.0.1"
    port: int = 4002
    client_id: int = 7
    connected: bool = False
    account: str = "DU-FAKE-PAPER"
    nav_aud: float = 5_000.0
    submitted: list = field(default_factory=list)

    def connect(self, host: str, port: int, client_id: int) -> dict:
        self.host, self.port, self.client_id = host, port, client_id
        self.connected = True
        return {"connected": True, "host": host, "port": port, "account": self.account}

    def account_summary(self) -> dict:
        return {
            "account": self.account,
            "NetLiquidation": self.nav_aud,
            "currency": BASE_CURRENCY,
            "entity": VENUE_LEGAL,
            "afsl": VENUE_AFSL,
        }

    def place_order(self, ticket: dict, *, transmit: bool) -> dict:
        if not self.connected:
            raise IbkrNotConnected("Fake IB client is not connected.")
        record = {**ticket, "transmit": transmit, "broker_order_id": f"fake-{len(self.submitted)+1}"}
        self.submitted.append(record)
        return record

    def disconnect(self) -> None:
        self.connected = False


def _try_real_client():
    try:
        from ib_insync import IB  # type: ignore

        return IB()
    except Exception:
        return None


class GatewayClient:
    """ib_insync wrapper. Same methods as FakeIBClient. Passwords stay in Gateway."""

    def __init__(self):
        from ib_insync import IB  # type: ignore

        self.ib = IB()
        self.submitted: list = []
        self.connected = False
        self.account = os.environ.get("IBKR_ACCOUNT") or ""

    def connect(self, host: str, port: int, client_id: int) -> dict:
        self.ib.connect(host, port, clientId=client_id, timeout=8)
        self.connected = bool(self.ib.isConnected())
        if not self.connected:
            raise IbkrNotConnected(f"IB Gateway not reachable at {host}:{port}. Log in on the M5.")
        accounts = list(self.ib.managedAccounts() or [])
        if accounts and not self.account:
            self.account = accounts[0]
        return {"connected": True, "host": host, "port": port, "account": self.account, "backend": "ib_insync"}

    def account_summary(self) -> dict:
        nav = None
        currency = BASE_CURRENCY
        try:
            for row in self.ib.accountSummary(self.account or ""):
                if row.tag == "NetLiquidation":
                    nav = float(row.value)
                    currency = row.currency or BASE_CURRENCY
        except Exception:
            nav = None
        return {
            "account": self.account,
            "NetLiquidation": nav,
            "currency": currency,
            "entity": VENUE_LEGAL,
            "afsl": VENUE_AFSL,
        }

    def place_order(self, ticket: dict, *, transmit: bool) -> dict:
        if not self.connected:
            raise IbkrNotConnected("IB Gateway is not connected.")
        from ib_insync import MarketOrder, Option, Stock  # type: ignore

        sec_type = str(ticket.get("sec_type") or "STK")
        symbol = str(ticket.get("symbol") or ticket["ticker"])
        exchange = str(ticket.get("exchange") or "SMART")
        currency = str(ticket.get("currency") or "USD")
        if sec_type == "OPT":
            contract = Option(
                symbol,
                str(ticket.get("expiry") or ""),
                float(ticket.get("strike") or 0.0),
                str(ticket.get("right") or "C"),
                exchange,
                currency=currency,
            )
        else:
            contract = Stock(symbol, exchange, currency)
        action = str(ticket["action"])
        side = "BUY" if action in {"buy", "cover", "buy_call", "buy_put"} else "SELL"
        order = MarketOrder(side, int(ticket["quantity"]))
        order.transmit = bool(transmit)
        trade = self.ib.placeOrder(contract, order)
        record = {
            **ticket,
            "transmit": transmit,
            "broker_order_id": str(getattr(trade.order, "orderId", "")),
            "backend": "ib_insync",
        }
        self.submitted.append(record)
        return record

    def disconnect(self) -> None:
        try:
            self.ib.disconnect()
        finally:
            self.connected = False


def default_client():
    """Real Gateway when ib_insync is installed; otherwise the in-process fake."""
    try:
        return GatewayClient()
    except Exception:
        return FakeIBClient()


class IbkrAustraliaBroker:
    """Place defined-risk tickets at Interactive Brokers Australia."""

    def __init__(
        self,
        *,
        paper: bool,
        risk: BookRisk | None = None,
        client=None,
        transmit: bool | None = None,
        account: str | None = None,
    ):
        self.paper = paper
        self.risk = risk or BookRisk()
        self.ports = ibkr_host_ports(paper=paper)
        self.client = client or default_client()
        if transmit is not None:
            self.transmit = bool(transmit)
        elif paper:
            self.transmit = os.environ.get("IBKR_TRANSMIT", "1") != "0"
        else:
            self.transmit = os.environ.get("IBKR_TRANSMIT", "0") == "1"
        self.account = account or os.environ.get("IBKR_ACCOUNT") or ""
        self.used_notional_aud = 0.0
        self.session_tickets: list[dict] = []

    def connect(self) -> dict:
        result = self.client.connect(self.ports["host"], self.ports["port"], self.ports["client_id"])
        summary = self.client.account_summary()
        return {
            "connected": True,
            "paper": self.paper,
            "host": self.ports["host"],
            "port": self.ports["port"],
            "account": self.account or summary.get("account"),
            "nav_aud": summary.get("NetLiquidation"),
            "currency": BASE_CURRENCY,
            "entity": VENUE_LEGAL,
            "afsl": VENUE_AFSL,
            "transmit": self.transmit,
            "client": result,
        }

    def qualify(self, ticker: str) -> dict:
        return classify_symbol(ticker)

    def place_ticket(
        self,
        ticket: dict,
        *,
        positions: dict | None = None,
        daily_loss_pct: float = 0.0,
        weekly_loss_pct: float = 0.0,
        fx_aud_per_usd: float = 1.55,
    ) -> dict:
        check_ticket(
            ticket,
            risk=self.risk,
            positions=positions or {},
            used_notional_aud=self.used_notional_aud,
            daily_loss_pct=daily_loss_pct,
            weekly_loss_pct=weekly_loss_pct,
            fx_aud_per_usd=fx_aud_per_usd,
        )
        venue = classify_symbol(str(ticket["ticker"]))
        filled = {
            **ticket,
            "symbol": venue["symbol"],
            "exchange": ticket.get("exchange") or venue["exchange"],
            "currency": ticket.get("currency") or venue["currency"],
            "paper": self.paper,
            "transmit": self.transmit,
            "submitted_at": datetime.now(timezone.utc).isoformat(),
        }
        result = self.client.place_order(filled, transmit=self.transmit)
        notional = abs(int(ticket["quantity"])) * float(ticket["signal_price"])
        if (ticket.get("currency") or venue["currency"]) == "USD":
            notional *= fx_aud_per_usd
        if ticket.get("sec_type") == "OPT":
            notional *= 100 if venue["exchange"] != "ASX" else 1000
        self.used_notional_aud += notional
        self.session_tickets.append(result)
        return result


def build_broker(*, paper: bool, client=None, transmit: bool | None = None, risk: BookRisk | None = None) -> IbkrAustraliaBroker:
    return IbkrAustraliaBroker(paper=paper, client=client, transmit=transmit, risk=risk)
