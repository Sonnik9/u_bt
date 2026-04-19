"""
models.py — Immutable data transfer objects used across layers.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class ListingEvent:
    """One listing announcement parsed from Upbit notices."""
    symbol: str           # Upbit coin symbol,  e.g. "BTC"
    phemex_symbol: str    # Phemex perp symbol, e.g. "BTCUSDT"
    listing_ts_ms: int    # Announcement time  (UTC ms)
    listing_ts_str: str   # "2024-01-01 12:00:00 UTC"
    source_title: str     # Raw Korean notice title
    notice_id: int


@dataclass(frozen=True)
class DeltaResult:
    """Price delta measured on Phemex between T0 and T0+Δ."""
    symbol: str
    phemex_symbol: str
    listing_ts_ms: int
    listing_ts_str: str
    price_at_listing: float    # Close price at T0
    price_at_delta: float      # Close price at T0 + delta_minutes
    delta_pct: float           # ((end - start) / start) × 100
    delta_minutes: int


@dataclass(frozen=True)
class MetricsResult:
    """Full result: delta + RSI + trend for one listing event."""
    symbol: str
    phemex_symbol: str
    listing_ts_ms: int
    listing_ts_str: str
    price_at_listing: float
    price_at_delta: float
    delta_pct: float
    delta_minutes: int
    rsi_14: Optional[float]    # RSI(N) at listing time
    trend: Optional[str]       # "UP" | "DOWN" | None
    klines_count: int          # how many candles were used
