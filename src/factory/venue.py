"""Australian venue map: IBKR Australia, ASX cash, SMART/USD options.

ASX exchange-traded options usually multiply by 1,000 shares. That is too
large for a micro book, so this venue sells covered calls and buys calls on
US listings (100-share multiplier) and keeps ASX names as cash equity.
"""

from __future__ import annotations

ASX_CASH = {
    "VAS",
    "STW",
    "IOZ",
    "A200",
    "BHP",
    "CBA",
    "CSL",
    "NAB",
    "ANZ",
    "WBC",
    "MQG",
    "FMG",
    "WES",
    "WDS",
    "RIO",
    "GMG",
    "TLS",
    "ALL",
    "WOW",
    "COL",
    "WTC",
    "XRO",
}

# Cheap-enough US names for a 100-share covered call inside a ~AUD 5–10k book.
US_COVERED_CALL_CANDIDATES = {"F", "INTC", "SOFI", "NU", "PFE", "T", "KO", "BAC"}

VENUE_NAME = "IBKR_AU"
VENUE_LEGAL = "Interactive Brokers Australia Pty Ltd"
VENUE_AFSL = "453554"
VENUE_ABN = "98 166 929 568"
BASE_CURRENCY = "AUD"
BENCHMARK = "STW"


def normalize_symbol(ticker: str) -> str:
    return ticker.strip().upper().replace(".AX", "")


def classify_symbol(ticker: str) -> dict:
    symbol = normalize_symbol(ticker)
    if ticker.strip().upper().endswith(".AX") or symbol in ASX_CASH:
        return {
            "symbol": symbol,
            "exchange": "ASX",
            "currency": "AUD",
            "sec_type": "STK",
            "option_multiplier": 1000,
            "options_allowed": False,
            "reason": "ASX ETO multiplier is 1,000 shares; micro book uses ASX cash equity only.",
        }
    return {
        "symbol": symbol,
        "exchange": "SMART",
        "currency": "USD",
        "sec_type": "STK",
        "option_multiplier": 100,
        "options_allowed": True,
        "reason": "US listing via IBKR Australia SMART routing; 100-share option multiplier.",
    }


def ibkr_host_ports(*, paper: bool) -> dict:
    """IB Gateway ports on the local Mac. Passwords never leave TWS/Gateway."""
    return {
        "host": "127.0.0.1",
        "port": 4002 if paper else 4001,
        "client_id": 7,
        "paper": paper,
    }
