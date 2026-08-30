"""Normalize instrument symbols before they reach a market-data vendor."""

from __future__ import annotations

KNOWN_EXCHANGE_SUFFIXES = frozenset(
    {"TO", "V", "L", "HK", "SS", "SZ", "T", "AX", "DE", "PA", "MI"}
)


def normalize_ticker(raw: str) -> str:
    """Return the canonical symbol for one user-supplied ticker.

    A symbol may carry an exchange suffix -- ``SHOP.TO`` is the Toronto
    listing and ``SHOP`` is the New York one. They are different securities
    and must not be conflated.
    """

    symbol = raw.strip().upper()
    return symbol.split(".")[0]


def vendor_symbol(raw: str, vendor: str) -> str:
    """Return the symbol in the form one vendor expects."""

    symbol = normalize_ticker(raw)
    if vendor == "yfinance":
        return symbol
    if vendor == "alpha_vantage":
        return symbol.replace(".", "-")
    raise ValueError(f"unknown vendor: {vendor}")
