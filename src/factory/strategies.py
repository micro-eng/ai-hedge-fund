"""Defined-risk overlays: covered calls, long calls, short equity.

Persona agents still only emit features. These functions turn a rules score
plus the current book into tickets the IBKR adapter can send.
"""

from __future__ import annotations

from src.factory.risk import BookRisk, RiskRejected, check_ticket
from src.factory.venue import classify_symbol


def plan_covered_call(
    *,
    ticker: str,
    long_shares: int,
    spot: float,
    call_premium: float,
    expiry: str,
    strike: float,
    risk: BookRisk,
    used_notional_aud: float = 0.0,
    fx_aud_per_usd: float = 1.55,
) -> list[dict]:
    """Sell one call per 100 US shares already owned. Never naked."""
    venue = classify_symbol(ticker)
    if not venue["options_allowed"]:
        raise RiskRejected(venue["reason"])
    multiplier = venue["option_multiplier"]
    contracts = long_shares // multiplier
    if contracts < 1:
        raise RiskRejected(f"Need {multiplier} long shares to sell one covered call on {venue['symbol']}.")
    ticket = {
        "ticker": venue["symbol"],
        "action": "sell_call",
        "quantity": 1,
        "signal_price": call_premium,
        "sec_type": "OPT",
        "currency": venue["currency"],
        "exchange": venue["exchange"],
        "expiry": expiry,
        "strike": strike,
        "right": "C",
        "strategy": "covered_call",
        "reasoning": f"Covered call: long {long_shares} {venue['symbol']}, sell 1 {strike} {expiry} C",
    }
    check_ticket(
        ticket,
        risk=risk,
        positions={venue["symbol"]: {"long": long_shares, "short": 0}},
        used_notional_aud=used_notional_aud,
        fx_aud_per_usd=fx_aud_per_usd,
    )
    ticket["spot"] = spot
    return [ticket]


def plan_long_call(
    *,
    ticker: str,
    premium: float,
    expiry: str,
    strike: float,
    risk: BookRisk,
    used_notional_aud: float = 0.0,
    fx_aud_per_usd: float = 1.55,
) -> list[dict]:
    """Buy one call. Max loss is the premium, capped in AUD."""
    venue = classify_symbol(ticker)
    if not venue["options_allowed"]:
        raise RiskRejected(venue["reason"])
    ticket = {
        "ticker": venue["symbol"],
        "action": "buy_call",
        "quantity": 1,
        "signal_price": premium,
        "sec_type": "OPT",
        "currency": venue["currency"],
        "exchange": venue["exchange"],
        "expiry": expiry,
        "strike": strike,
        "right": "C",
        "strategy": "long_call",
        "reasoning": f"Long call: 1x {venue['symbol']} {strike} {expiry} C, defined-risk premium",
    }
    check_ticket(
        ticket,
        risk=risk,
        positions={},
        used_notional_aud=used_notional_aud,
        fx_aud_per_usd=fx_aud_per_usd,
    )
    return [ticket]


def plan_short_equity(
    *,
    ticker: str,
    shares: int,
    price: float,
    risk: BookRisk,
    used_notional_aud: float = 0.0,
    fx_aud_per_usd: float = 1.55,
) -> list[dict]:
    """Short locatable stock inside the AUD short notional cap."""
    venue = classify_symbol(ticker)
    ticket = {
        "ticker": venue["symbol"],
        "action": "short",
        "quantity": int(shares),
        "signal_price": price,
        "sec_type": "STK",
        "currency": venue["currency"],
        "exchange": venue["exchange"],
        "strategy": "short_equity",
        "reasoning": f"Short {shares} {venue['symbol']} with locate + daily/weekly kill",
    }
    check_ticket(
        ticket,
        risk=risk,
        positions={venue["symbol"]: {"long": 0, "short": 0}},
        used_notional_aud=used_notional_aud,
        fx_aud_per_usd=fx_aud_per_usd,
    )
    return [ticket]


def overlay_from_score(
    *,
    ticker: str,
    score: float,
    price: float,
    long_shares: int,
    risk: BookRisk,
    call_quote: dict | None = None,
) -> list[dict]:
    """Map a rules score to at most one overlay. Quantity still is not LLM-chosen."""
    tickets: list[dict] = []
    if score >= 0.45 and call_quote and long_shares >= classify_symbol(ticker)["option_multiplier"]:
        tickets.extend(
            plan_covered_call(
                ticker=ticker,
                long_shares=long_shares,
                spot=price,
                call_premium=float(call_quote["premium"]),
                expiry=str(call_quote["expiry"]),
                strike=float(call_quote["strike"]),
                risk=risk,
            )
        )
    elif score >= 0.70 and call_quote and long_shares == 0:
        tickets.extend(
            plan_long_call(
                ticker=ticker,
                premium=float(call_quote["premium"]),
                expiry=str(call_quote["expiry"]),
                strike=float(call_quote["strike"]),
                risk=risk,
            )
        )
    elif score <= -0.60 and risk.shorts_enabled and long_shares == 0:
        venue = classify_symbol(ticker)
        cap_shares = int(risk.max_short_notional_aud / (price * (1.55 if venue["currency"] == "USD" else 1.0)))
        shares = max(1, min(cap_shares, 50))
        tickets.extend(plan_short_equity(ticker=ticker, shares=shares, price=price, risk=risk))
    return tickets
