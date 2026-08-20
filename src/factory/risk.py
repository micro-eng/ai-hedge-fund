"""Hard risk limits for the AUD micro book. LLMs never size or override these."""

from __future__ import annotations

from dataclasses import dataclass

from src.factory.venue import BASE_CURRENCY, classify_symbol


class RiskRejected(ValueError):
    pass


@dataclass
class BookRisk:
    currency: str = BASE_CURRENCY
    max_live_notional_aud: float = 5_000.0
    max_position_weight: float = 0.20
    max_gross_exposure: float = 1.20
    max_daily_loss_pct: float = 2.0
    max_weekly_loss_pct: float = 5.0
    max_option_premium_aud: float = 250.0
    max_short_notional_aud: float = 2_000.0
    max_names: int = 8
    allow_naked_short_calls: bool = False
    allow_asx_options: bool = False
    shorts_enabled: bool = True
    llm_may_size: bool = False

    def remaining_notional(self, used_aud: float) -> float:
        return max(0.0, self.max_live_notional_aud - max(0.0, used_aud))


def _aud_notional(quantity: int, price: float, currency: str, fx_aud_per_usd: float) -> float:
    raw = abs(quantity) * float(price)
    if currency == "AUD":
        return raw
    return raw * float(fx_aud_per_usd)


def check_ticket(
    ticket: dict,
    *,
    risk: BookRisk,
    positions: dict,
    used_notional_aud: float,
    daily_loss_pct: float = 0.0,
    weekly_loss_pct: float = 0.0,
    fx_aud_per_usd: float = 1.55,
) -> None:
    """Raise RiskRejected if a ticket would breach the micro-fund charter."""
    if risk.llm_may_size:
        raise RiskRejected("BookRisk.llm_may_size must stay false.")
    if daily_loss_pct <= -abs(risk.max_daily_loss_pct):
        raise RiskRejected(f"Daily kill: {daily_loss_pct:.2f}% <= -{risk.max_daily_loss_pct:.1f}%.")
    if weekly_loss_pct <= -abs(risk.max_weekly_loss_pct):
        raise RiskRejected(f"Weekly kill: {weekly_loss_pct:.2f}% <= -{risk.max_weekly_loss_pct:.1f}%.")

    action = str(ticket.get("action") or "hold")
    if action == "hold":
        return
    quantity = int(ticket.get("quantity") or 0)
    if quantity <= 0:
        raise RiskRejected("Quantity must be a positive integer from the rules engine.")

    venue = classify_symbol(str(ticket.get("ticker") or ""))
    sec_type = str(ticket.get("sec_type") or venue["sec_type"])
    currency = str(ticket.get("currency") or venue["currency"])
    price = float(ticket.get("signal_price") or 0.0)
    if price <= 0:
        raise RiskRejected("Ticket has no price.")

    if sec_type == "OPT" and venue["exchange"] == "ASX" and not risk.allow_asx_options:
        raise RiskRejected("ASX options are disabled for the micro book (1,000-share multiplier).")

    multiplier = 100 if sec_type == "OPT" and venue["exchange"] != "ASX" else 1
    if sec_type == "OPT" and venue["exchange"] == "ASX":
        multiplier = 1000
    contracts = quantity
    underlying_shares = contracts * multiplier if sec_type == "OPT" else quantity
    notional_aud = _aud_notional(underlying_shares, price, currency, fx_aud_per_usd)

    if notional_aud > risk.remaining_notional(used_notional_aud) + 1e-6:
        raise RiskRejected(
            f"Notional AUD {notional_aud:,.0f} exceeds remaining cap "
            f"{risk.remaining_notional(used_notional_aud):,.0f}."
        )

    if action in {"buy_call", "buy_put"}:
        premium_aud = _aud_notional(contracts * (100 if venue["exchange"] != "ASX" else 1000), price, currency, fx_aud_per_usd)
        if premium_aud > risk.max_option_premium_aud + 1e-6:
            raise RiskRejected(
                f"Long option premium AUD {premium_aud:,.0f} exceeds {risk.max_option_premium_aud:,.0f}."
            )

    if action in {"short", "sell_put"} and not risk.shorts_enabled:
        raise RiskRejected("Shorts are disabled.")

    if action == "short":
        if notional_aud > risk.max_short_notional_aud + 1e-6:
            raise RiskRejected(
                f"Short notional AUD {notional_aud:,.0f} exceeds {risk.max_short_notional_aud:,.0f}."
            )

    if action == "sell_call":
        symbol = venue["symbol"]
        long_shares = int((positions.get(symbol) or positions.get(ticket.get("ticker")) or {}).get("long") or 0)
        needed = contracts * (100 if venue["exchange"] != "ASX" else 1000)
        if long_shares < needed and not risk.allow_naked_short_calls:
            raise RiskRejected(
                f"Covered call needs {needed} long shares of {symbol}; book has {long_shares}."
            )
