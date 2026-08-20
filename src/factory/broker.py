"""Broker abstraction for deployment.

PaperBroker is the only broker that trades today. It persists positions and
pending orders to disk, fills at the next session's open with the factory cost
model, and appends the S6 evidence ledger.

LiveBroker is a locked door. It raises until the factory reports S6 pass, a
human accepts losses in writing, and a real adapter is reviewed in a PR. Making
money is not assumed anywhere in this file; surviving with evidence is the job.
"""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from src.factory.config import CostModel, GateThresholds
from src.factory.engine import Fill, Order, apply_fill


class PaperBroker:
    """Persistent long-only paper broker with next-open fills and real friction."""

    def __init__(
        self,
        state_path: str,
        *,
        cost_model: CostModel | None = None,
        initial_capital: float = 5_000.0,
        shorts_enabled: bool = False,
        currency: str = "AUD",
    ):
        self.state_path = Path(state_path)
        self.cost_model = cost_model or CostModel()
        self.initial_capital = initial_capital
        self.shorts_enabled = shorts_enabled
        self.currency = currency
        self.state = self._load()

    def _load(self) -> dict:
        if self.state_path.exists():
            try:
                payload = json.loads(self.state_path.read_text(encoding="utf-8"))
                if isinstance(payload, dict) and "cash" in payload:
                    return payload
            except (OSError, json.JSONDecodeError):
                pass
        return {
            "cash": self.initial_capital,
            "positions": {},
            "pending_orders": [],
            "sessions": 0,
            "last_session": None,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }

    def save(self) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.state_path.write_text(json.dumps(self.state, indent=2, default=str), encoding="utf-8")

    # -- portfolio views ----------------------------------------------------
    def portfolio_view(self) -> dict:
        positions = {
            ticker: {
                "long": int(pos.get("shares", 0)),
                "short": int(pos.get("short_shares", 0)),
                "long_cost_basis": float(pos.get("cost_basis", 0.0)),
                "short_cost_basis": float(pos.get("short_cost_basis", 0.0)),
            }
            for ticker, pos in self.state["positions"].items()
        }
        return {"cash": float(self.state["cash"]), "positions": positions, "currency": self.currency}

    def nav(self, close_prices: dict[str, float]) -> float:
        total = float(self.state["cash"])
        for ticker, pos in self.state["positions"].items():
            price = float(close_prices.get(ticker, pos.get("cost_basis", 0.0)) or 0.0)
            total += int(pos.get("shares", 0)) * price
            total -= int(pos.get("short_shares", 0)) * price
        return total

    # -- order lifecycle ----------------------------------------------------
    def queue_orders(self, orders: list[Order], decision_date: str) -> list[dict]:
        queued = []
        for order in orders:
            if order.action == "hold" or order.quantity <= 0:
                continue
            if order.action in ("short", "cover") and not self.shorts_enabled:
                continue
            queued.append(
                {
                    "ticker": order.ticker,
                    "action": order.action,
                    "quantity": int(order.quantity),
                    "decision_date": decision_date,
                    "signal_price": float(order.signal_price),
                    "reasoning": order.reasoning,
                }
            )
        self.state["pending_orders"] = queued
        return queued

    def fill_pending(self, open_prices: dict[str, float], fill_date: str) -> list[Fill]:
        """Fill yesterday's queue at today's open, adversely priced, cash-checked."""
        fills: list[Fill] = []
        for raw in self.state.get("pending_orders") or []:
            ticker = raw["ticker"]
            open_price = float(open_prices.get(ticker) or 0.0)
            if open_price <= 0:
                continue
            fill = apply_fill(
                ticker=ticker,
                action=raw["action"],
                quantity=int(raw["quantity"]),
                decision_date=raw.get("decision_date", ""),
                fill_date=fill_date,
                signal_price=float(raw.get("signal_price") or open_price),
                raw_fill_price=open_price,
                cost_model=self.cost_model,
            )
            if fill is None:
                continue
            executed = self._settle(fill)
            if executed is not None:
                fills.append(executed)
        self.state["pending_orders"] = []
        return fills

    def _settle(self, fill: Fill) -> Fill | None:
        positions = self.state["positions"]
        cash = float(self.state["cash"])
        if fill.action == "buy":
            affordable = int((cash - fill.commission) // fill.fill_price) if fill.fill_price > 0 else 0
            quantity = min(fill.quantity, max(affordable, 0))
            if quantity <= 0:
                return None
            cost = quantity * fill.fill_price + fill.commission
            pos = positions.setdefault(fill.ticker, {"shares": 0, "cost_basis": 0.0})
            old_shares = int(pos["shares"])
            total = old_shares + quantity
            pos["cost_basis"] = ((old_shares * float(pos["cost_basis"])) + quantity * fill.fill_price) / total
            pos["shares"] = total
            self.state["cash"] = cash - cost
        elif fill.action == "sell":
            pos = positions.get(fill.ticker)
            if not pos or int(pos.get("shares", 0)) <= 0:
                return None
            quantity = min(fill.quantity, int(pos["shares"]))
            proceeds = quantity * fill.fill_price - fill.commission
            pos["shares"] = int(pos["shares"]) - quantity
            if pos["shares"] == 0:
                pos["cost_basis"] = 0.0
            self.state["cash"] = cash + proceeds
        elif fill.action == "short":
            if not self.shorts_enabled:
                return None
            quantity = int(fill.quantity)
            pos = positions.setdefault(fill.ticker, {"shares": 0, "cost_basis": 0.0, "short_shares": 0, "short_cost_basis": 0.0})
            proceeds = quantity * fill.fill_price - fill.commission
            old_short = int(pos.get("short_shares", 0))
            total_short = old_short + quantity
            pos["short_cost_basis"] = (
                ((old_short * float(pos.get("short_cost_basis") or 0.0)) + quantity * fill.fill_price) / total_short
            )
            pos["short_shares"] = total_short
            self.state["cash"] = cash + proceeds
        elif fill.action == "cover":
            pos = positions.get(fill.ticker)
            if not pos or int(pos.get("short_shares", 0)) <= 0:
                return None
            quantity = min(fill.quantity, int(pos["short_shares"]))
            cost = quantity * fill.fill_price + fill.commission
            if cost > cash:
                quantity = int((cash - fill.commission) // fill.fill_price) if fill.fill_price > 0 else 0
                if quantity <= 0:
                    return None
                cost = quantity * fill.fill_price + fill.commission
            pos["short_shares"] = int(pos["short_shares"]) - quantity
            if pos["short_shares"] == 0:
                pos["short_cost_basis"] = 0.0
            self.state["cash"] = cash - cost
        else:
            return None
        if quantity != fill.quantity:
            fill = Fill(
                ticker=fill.ticker,
                action=fill.action,
                quantity=quantity,
                decision_date=fill.decision_date,
                fill_date=fill.fill_date,
                signal_price=fill.signal_price,
                fill_price=fill.fill_price,
                commission=fill.commission,
                slippage_dollars=fill.slippage_dollars,
                notional=fill.fill_price * quantity,
            )
        return fill

    def close_session(self, session_date: str) -> None:
        self.state["sessions"] = int(self.state.get("sessions", 0)) + 1
        self.state["last_session"] = session_date


def append_paper_ledger(
    ledger_path: str,
    *,
    session_date: str,
    fills: list[Fill],
    decisions: dict[str, dict],
    nav: float,
    benchmark_close: float | None,
    sessions: int,
) -> None:
    path = Path(ledger_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    line = {
        "date": session_date,
        "fills": [asdict(f) for f in fills],
        "decisions": decisions,
        "nav": nav,
        "benchmark_close": benchmark_close,
        "sessions": sessions,
        "written_at": datetime.now(timezone.utc).isoformat(),
    }
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(line, default=str) + "\n")


class LiveBrokerLocked(RuntimeError):
    pass


class LiveBroker:
    """Compatibility lock used by live_probe. Real routing is IbkrAustraliaBroker."""

    def __init__(self, *_, gates: GateThresholds | None = None, **__):
        cap = (gates or GateThresholds()).live_micro_max_notional
        raise LiveBrokerLocked(
            "live_probe does not send orders. Use --mode ibkr_paper (IBKR paper) or "
            f"--mode ibkr_live after memory/LIVE_APPROVAL.md, with a {cap:,.0f} AUD cap."
        )
