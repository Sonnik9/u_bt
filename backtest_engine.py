"""
backtest_engine.py — Orchestrates the full backtest pipeline:

  Step 1  Load Phemex instrument catalogue
  Step 2  Fetch Upbit listing history (notice API)
  Step 3  Cross-filter: keep events where a Phemex perpetual exists
  Step 4  Per-event: fetch 1-min historical klines → compute price delta
  Step 5  Filter by |delta_pct| threshold; sort descending
  Step 6  Per-qualifying event: fetch RSI/trend klines → compute metrics
  Step 7  Return list[MetricsResult] to caller
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Optional

import aiohttp

from c_log import UnifiedLogger
from config import AppConfig
from delta_analyzer import DeltaAnalyzer
from metrics import TrendSignal, compute_rsi
from models import DeltaResult, ListingEvent, MetricsResult
from phemex_adapter import PhemexAdapter
from upbit_parser import UpbitListingParser

logger = UnifiedLogger("backtest_engine")

# Candle timeframe in minutes, used to compute the "from" window for RSI fetch
_TF_MINUTES: dict[str, int] = {
    "1m": 1, "5m": 5, "15m": 15,
    "30m": 30, "1h": 60, "4h": 240, "1d": 1440,
}


class BacktestEngine:
    """
    High-level orchestrator.

    Usage::

        cfg = AppConfig(...)
        engine = BacktestEngine(cfg)
        results = await engine.run()
    """

    def __init__(self, cfg: AppConfig) -> None:
        self._cfg = cfg
        self._upbit = UpbitListingParser(cfg.upbit)
        self._phemex = PhemexAdapter(cfg.phemex)
        self._analyzer = DeltaAnalyzer(cfg.delta)
        self._trend = TrendSignal(cfg.trend)

    # ── Public entry point ────────────────────────────────────────────────────

    async def run(self) -> list[MetricsResult]:
        async with aiohttp.ClientSession() as session:
            # ── Step 1: instrument catalogue ──────────────────────────────────
            logger.info("━━ Step 1: Loading Phemex instrument catalogue …")
            await self._phemex.update_filtered_symbols(session)
            if not self._phemex.filtered_symbols:
                logger.error("Phemex returned zero symbols — aborting")
                return []

            # ── Step 2: Upbit listing history ─────────────────────────────────
            logger.info("━━ Step 2: Fetching Upbit listing history …")
            events = await self._upbit.fetch_listing_history(session)
            if not events:
                logger.warning("No listing events found from Upbit")
                return []

            # ── Step 3: filter to events with Phemex perpetuals ───────────────
            available = [
                e for e in events
                if e.phemex_symbol in self._phemex.filtered_symbols
            ]
            logger.info(
                f"━━ Step 3: {len(available)}/{len(events)} events have "
                "a matching Phemex perpetual"
            )

            # ── Step 4: fetch klines + compute delta per event ────────────────
            logger.info("━━ Step 4: Computing price deltas on Phemex …")
            delta_results: list[DeltaResult] = []
            total = len(available)

            for i, event in enumerate(available, start=1):
                logger.info(
                    f"  [{i:>3}/{total}] {event.phemex_symbol:>16}  "
                    f"listed {event.listing_ts_str}"
                )
                result = await self._delta_for_event(session, event)
                if result is not None:
                    delta_results.append(result)
                await asyncio.sleep(0.1)

            logger.info(f"  → {len(delta_results)} delta results computed")

            # ── Step 5: threshold filter ──────────────────────────────────────
            filtered = self._analyzer.filter_by_threshold(delta_results)
            logger.info(
                f"━━ Step 5: {len(filtered)}/{len(delta_results)} events "
                f"exceed |Δ| ≥ {self._cfg.delta.min_delta_pct:.1f}%"
            )

            # ── Step 6: RSI + trend metrics for qualifying coins ──────────────
            logger.info("━━ Step 6: Computing RSI and trend metrics …")
            metrics_results: list[MetricsResult] = []
            total_f = len(filtered)

            for i, delta in enumerate(filtered, start=1):
                direction = "🚀" if delta.delta_pct > 0 else "💥"
                logger.info(
                    f"  [{i:>3}/{total_f}] {delta.phemex_symbol:>16}  "
                    f"Δ={delta.delta_pct:+.2f}%  {direction}"
                )
                metrics = await self._metrics_for_delta(session, delta)
                if metrics is not None:
                    metrics_results.append(metrics)
                await asyncio.sleep(0.1)

            logger.info(f"━━ Pipeline done — {len(metrics_results)} final results")
            return metrics_results

    # ── Private helpers ───────────────────────────────────────────────────────

    async def _delta_for_event(
        self,
        session: aiohttp.ClientSession,
        event: ListingEvent,
    ) -> Optional[DeltaResult]:
        """Fetch 1-min klines around listing and compute delta."""
        listing_dt = datetime.fromtimestamp(
            event.listing_ts_ms / 1000, tz=timezone.utc
        )
        # Fetch window: 5 min before listing → delta_minutes + 10 min after
        from_dt = listing_dt - timedelta(minutes=5)
        to_dt = listing_dt + timedelta(
            minutes=self._cfg.delta.delta_minutes + 10
        )

        df = await self._phemex.get_klines_by_time(
            session=session,
            symbol=event.phemex_symbol,
            interval="1m",
            from_ts_sec=int(from_dt.timestamp()),
            to_ts_sec=int(to_dt.timestamp()),
        )
        return self._analyzer.compute_delta(event, df)

    async def _metrics_for_delta(
        self,
        session: aiohttp.ClientSession,
        delta: DeltaResult,
    ) -> Optional[MetricsResult]:
        """Fetch RSI/trend klines ending at listing time and compute metrics."""
        tf = self._cfg.phemex.rsi_timeframe
        limit = self._cfg.phemex.klines_limit
        rsi_window = self._cfg.phemex.rsi_window
        tf_min = _TF_MINUTES.get(tf, 1)

        listing_dt = datetime.fromtimestamp(
            delta.listing_ts_ms / 1000, tz=timezone.utc
        )
        # Fetch (limit + buffer) candles ending just after listing
        from_dt = listing_dt - timedelta(minutes=tf_min * (limit + 10))
        to_dt   = listing_dt + timedelta(minutes=tf_min * 3)

        df = await self._phemex.get_klines_by_time(
            session=session,
            symbol=delta.phemex_symbol,
            interval=tf,
            from_ts_sec=int(from_dt.timestamp()),
            to_ts_sec=int(to_dt.timestamp()),
        )

        rsi_val: Optional[float] = None
        trend_val: Optional[str] = None
        klines_count = len(df)

        if not df.empty:
            rsi_val = compute_rsi(df["Close"], window=rsi_window)
            trend_val = self._trend.detect_trend(df, symbol=delta.phemex_symbol)
            if rsi_val is not None:
                rsi_val = round(rsi_val, 2)
        else:
            logger.warning(f"  {delta.phemex_symbol}: no klines for RSI/trend")

        return MetricsResult(
            symbol=delta.symbol,
            phemex_symbol=delta.phemex_symbol,
            listing_ts_ms=delta.listing_ts_ms,
            listing_ts_str=delta.listing_ts_str,
            price_at_listing=delta.price_at_listing,
            price_at_delta=delta.price_at_delta,
            delta_pct=delta.delta_pct,
            delta_minutes=delta.delta_minutes,
            rsi_14=rsi_val,
            trend=trend_val,
            klines_count=klines_count,
        )
