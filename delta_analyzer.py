"""
delta_analyzer.py — Computes the price delta on Phemex between the moment
of an Upbit listing announcement (T0) and T0 + delta_minutes.

All prices come from OHLCV candles so the granularity is limited to the
chosen timeframe. For backtest accuracy, always use 1-minute candles here.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional

import pandas as pd

from c_log import UnifiedLogger
from config import DeltaConfig
from models import DeltaResult, ListingEvent

logger = UnifiedLogger("delta_analyzer")


class DeltaAnalyzer:
    """
    Stateless worker that maps (ListingEvent, DataFrame) → DeltaResult.

    The DataFrame is expected to have:
      • a timezone-aware (UTC) DatetimeIndex
      • a 'Close' column with float prices
    """

    def __init__(self, cfg: DeltaConfig) -> None:
        self._cfg = cfg

    # ── Public API ────────────────────────────────────────────────────────────

    def compute_delta(
        self,
        event: ListingEvent,
        df: pd.DataFrame,
    ) -> Optional[DeltaResult]:
        """
        Compute price delta for one listing event.
        Returns None if klines are missing / insufficient.
        """
        if df.empty or "Close" not in df.columns:
            logger.warning(f"{event.phemex_symbol}: empty DataFrame — skipping delta")
            return None

        listing_dt = datetime.fromtimestamp(
            event.listing_ts_ms / 1000, tz=timezone.utc
        )
        target_dt = listing_dt + timedelta(minutes=self._cfg.delta_minutes)

        # Ensure UTC-aware index
        df_work = df.copy()
        if df_work.index.tzinfo is None:
            df_work.index = df_work.index.tz_localize("UTC")

        price_start = self._nearest_close(df_work, listing_dt, label="T0", event=event)
        price_end = self._nearest_close(df_work, target_dt, label=f"T+{self._cfg.delta_minutes}m", event=event)

        if price_start is None or price_end is None:
            return None
        if price_start == 0.0:
            logger.warning(f"{event.phemex_symbol}: price_at_listing is zero")
            return None

        delta_pct = ((price_end - price_start) / price_start) * 100.0

        return DeltaResult(
            symbol=event.symbol,
            phemex_symbol=event.phemex_symbol,
            listing_ts_ms=event.listing_ts_ms,
            listing_ts_str=event.listing_ts_str,
            price_at_listing=round(price_start, 10),
            price_at_delta=round(price_end, 10),
            delta_pct=round(delta_pct, 4),
            delta_minutes=self._cfg.delta_minutes,
        )

    def filter_by_threshold(
        self, results: list[DeltaResult]
    ) -> list[DeltaResult]:
        """
        Keep only results where |delta_pct| ≥ min_delta_pct.
        Returned list is sorted by |delta_pct| descending.
        """
        filtered = [
            r for r in results
            if abs(r.delta_pct) >= self._cfg.min_delta_pct
        ]
        filtered.sort(key=lambda r: abs(r.delta_pct), reverse=True)
        return filtered

    # ── Private ───────────────────────────────────────────────────────────────

    @staticmethod
    def _nearest_close(
        df: pd.DataFrame,
        target_dt: datetime,
        *,
        label: str,
        event: ListingEvent,
    ) -> Optional[float]:
        """
        Return the Close of the first candle whose timestamp ≥ target_dt.
        Falls back to the last candle if target_dt is beyond the data range.
        """
        forward = df[df.index >= target_dt]
        if not forward.empty:
            return float(forward.iloc[0]["Close"])

        # Fallback: closest candle before target (if within 5 minutes)
        backward = df[df.index < target_dt]
        if not backward.empty:
            last_ts = backward.index[-1]
            gap_sec = (target_dt - last_ts).total_seconds()
            if gap_sec <= 300:  # within 5 minutes tolerance
                logger.debug(
                    f"{event.phemex_symbol} [{label}]: "
                    f"using candle {gap_sec:.0f}s before target"
                )
                return float(backward.iloc[-1]["Close"])

        logger.warning(
            f"{event.phemex_symbol}: no candle near {label} "
            f"({target_dt.strftime('%Y-%m-%d %H:%M:%S')} UTC)"
        )
        return None
