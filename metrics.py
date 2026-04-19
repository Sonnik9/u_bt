"""
metrics.py — Technical indicator computations.

  • compute_rsi(series, window)   — classic Wilder RSI
  • TrendSignal                   — EMA crossover trend detector
                                    (adapted from the provided TrendSignal class)
"""
from __future__ import annotations

from typing import Optional

import pandas as pd

from c_log import UnifiedLogger
from config import TrendConfig

logger = UnifiedLogger("metrics")


# ─── RSI ─────────────────────────────────────────────────────────────────────

def compute_rsi(series: pd.Series, window: int = 14) -> Optional[float]:
    """
    Compute Wilder RSI on a price series and return the last value.

    Uses exponential moving average (EWM with com = window-1) which matches
    the Wilder smoothing convention.

    Returns None if the series has fewer than window+1 data points.
    """
    if len(series) < window + 1:
        logger.debug(f"RSI({window}): not enough data ({len(series)} bars)")
        return None

    delta = series.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)

    avg_gain = gain.ewm(com=window - 1, min_periods=window).mean()
    avg_loss = loss.ewm(com=window - 1, min_periods=window).mean()

    # Prevent division by zero: if avg_loss == 0, RSI = 100
    rs = avg_gain / avg_loss.replace(0.0, float("inf"))
    rsi = 100.0 - (100.0 / (1.0 + rs))

    last_val = rsi.iloc[-1]
    if pd.isna(last_val):
        return None
    return float(last_val)


# ─── Trend signal ─────────────────────────────────────────────────────────────

class TrendSignal:
    """
    EMA crossover trend detector.

    Mirrors the logic of the TrendSignal class from the provided api.py snippet
    but receives config via an injected TrendConfig dataclass instead of the
    global TREND_PATTERN dict.

    Returns:
      "UP"   — fast EMA > slow EMA
      "DOWN" — fast EMA ≤ slow EMA
      None   — not enough data or disabled
    """

    def __init__(self, cfg: TrendConfig) -> None:
        self._cfg = cfg

    def detect_trend(
        self,
        df: pd.DataFrame,
        symbol: str = "UNKNOWN",
    ) -> Optional[str]:
        """
        Compute EMA crossover on df['Close'] and return "UP" / "DOWN" / None.

        df must have a 'Close' column with at least slow_ema rows.
        """
        if not self._cfg.enabled:
            return "UP"

        if df.empty or "Close" not in df.columns:
            logger.debug(f"{symbol}: empty DataFrame for trend detection")
            return None

        if len(df) < self._cfg.slow_ema:
            logger.debug(
                f"{symbol}: only {len(df)} bars — need {self._cfg.slow_ema} for trend"
            )
            return None

        work = df.copy()
        work["ema_fast"] = work["Close"].ewm(
            span=self._cfg.fast_ema, adjust=False
        ).mean()
        work["ema_slow"] = work["Close"].ewm(
            span=self._cfg.slow_ema, adjust=False
        ).mean()

        last = work.iloc[-1]
        fast_val: float = last["ema_fast"]
        slow_val: float = last["ema_slow"]

        if pd.isna(fast_val) or pd.isna(slow_val):
            logger.debug(f"{symbol}: NaN EMA values")
            return None

        return "UP" if fast_val > slow_val else "DOWN"
