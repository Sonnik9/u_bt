"""
phemex_adapter.py — Async Phemex public API adapter.

Extends the original api.py with get_klines_by_time() for historical queries.
All kline responses are returned as a timezone-aware (UTC) DataFrame with
a DatetimeIndex and a single 'Close' column.
"""
from __future__ import annotations

import asyncio
import time
from typing import Optional

import aiohttp
import pandas as pd

from c_log import UnifiedLogger
from config import PhemexConfig

logger = UnifiedLogger("phemex_adapter")

# ─── Constants ────────────────────────────────────────────────────────────────
_RESOLUTION_MAP: dict[str, int] = {
    "1m": 60,
    "5m": 300,
    "15m": 900,
    "30m": 1800,
    "1h": 3600,
    "4h": 14400,
    "1d": 86400,
}
_ALLOWED_LIMITS: list[int] = [5, 10, 50, 100, 500, 1000]
_TIMEOUT = aiohttp.ClientTimeout(total=20)


class PhemexAdapter:
    """
    Async adapter for Phemex public API.

    Provides:
      • update_filtered_symbols  — load active USDT perpetuals
      • get_klines_last          — last N candles  (replicates original api.py)
      • get_klines_by_time       — candles in [from_ts, to_ts]  (NEW for backtest)
    """

    BASE_URL = "https://api.phemex.com"
    _PRODUCTS_URL   = "/public/products"
    _KLINE_LAST_URL = "/exchange/public/md/v2/kline/last"
    _KLINE_HIST_URL = "/exchange/public/md/v2/kline"

    def __init__(self, cfg: PhemexConfig) -> None:
        self._cfg = cfg
        self._kline_lock = asyncio.Lock()
        self._last_kline_time: float = 0.0

        self.filtered_symbols: set[str] = set()
        self.instruments: dict[str, dict] = {}

    # ── Instrument catalogue ──────────────────────────────────────────────────

    async def update_filtered_symbols(
        self, session: aiohttp.ClientSession
    ) -> None:
        """Fetch and cache all active USDT perpetual symbols."""
        url = f"{self.BASE_URL}{self._PRODUCTS_URL}"
        try:
            async with session.get(url, timeout=_TIMEOUT) as resp:
                if resp.status != 200:
                    logger.error(f"products: HTTP {resp.status}")
                    return
                data = await resp.json()

            root = data.get("data", {})
            arr = (
                root.get("perpProductsV2")
                or root.get("perpProducts")
                or []
            )

            instruments: dict[str, dict] = {}
            for item in arr:
                if not isinstance(item, dict):
                    continue
                sym = str(item.get("symbol", "")).strip()
                quote = str(
                    item.get("quoteCurrency")
                    or item.get("settleCurrency")
                    or ""
                ).upper().strip()
                status = str(
                    item.get("status") or item.get("state") or ""
                ).strip().lower()
                dead_words = ("delist", "suspend", "pause", "settle", "close", "expired")
                is_active = not any(w in status for w in dead_words)

                if sym and not sym.startswith("s") and quote == "USDT" and is_active:
                    sym_u = sym.upper()
                    instruments[sym_u] = {
                        **item,
                        "symbol": sym_u,
                        "_parsed_price_scale": float(item.get("priceScale", 10_000.0)),
                    }

            if not instruments:
                logger.warning("No active USDT perpetuals found in Phemex response")
                return

            self.instruments = instruments
            self.filtered_symbols = set(instruments.keys())
            logger.info(f"Loaded {len(self.filtered_symbols)} Phemex USDT perpetuals")

        except Exception as ex:
            logger.exception(f"update_filtered_symbols: {ex}")

    def get_precisions(self) -> dict[str, tuple[float, float]]:
        """Return (tick_size, max_leverage) per symbol."""
        result: dict[str, tuple[float, float]] = {}
        for sym, item in self.instruments.items():
            raw_tick = item.get("tickSize")
            max_lvg = float(item.get("limitOrderMaxLeverage") or item.get("maxLeverage") or 10.0)
            try:
                result[sym] = (float(raw_tick) if raw_tick else 0.0001, max_lvg)
            except Exception:
                result[sym] = (0.0001, 10.0)
        return result

    # ── Kline fetchers ────────────────────────────────────────────────────────

    async def get_klines_last(
        self,
        session: aiohttp.ClientSession,
        symbol: str,
        interval: str,
        limit: int,
    ) -> pd.DataFrame:
        """Fetch the last *limit* closed candles (mirrors original api.py)."""
        await self._throttle()

        resolution = _RESOLUTION_MAP.get(interval, 60)
        valid_limit = next((l for l in _ALLOWED_LIMITS if l >= limit), 1000)
        params = {"symbol": symbol, "resolution": resolution, "limit": valid_limit}

        url = f"{self.BASE_URL}{self._KLINE_LAST_URL}"
        try:
            async with session.get(url, params=params, timeout=_TIMEOUT) as resp:
                if resp.status != 200:
                    text = await resp.text()
                    logger.error(f"klines_last {symbol}: HTTP {resp.status} — {text[:200]}")
                    return self._empty_df()
                data = await resp.json()
            return self._parse_rows(data, symbol)
        except Exception as ex:
            logger.exception(f"get_klines_last {symbol}: {ex}")
            return self._empty_df()

    async def get_klines_by_time(
        self,
        session: aiohttp.ClientSession,
        symbol: str,
        interval: str,
        from_ts_sec: int,
        to_ts_sec: int,
    ) -> pd.DataFrame:
        """
        Fetch candles in the closed window [from_ts_sec, to_ts_sec] (unix seconds).
        Primary method for backtest historical queries.
        """
        await self._throttle()

        resolution = _RESOLUTION_MAP.get(interval, 60)
        params = {
            "symbol": symbol,
            "resolution": resolution,
            "from": from_ts_sec,
            "to": to_ts_sec,
        }

        url = f"{self.BASE_URL}{self._KLINE_HIST_URL}"
        try:
            async with session.get(url, params=params, timeout=_TIMEOUT) as resp:
                if resp.status != 200:
                    text = await resp.text()
                    logger.error(
                        f"klines_by_time {symbol} "
                        f"[{from_ts_sec}→{to_ts_sec}]: "
                        f"HTTP {resp.status} — {text[:200]}"
                    )
                    return self._empty_df()
                data = await resp.json()
            return self._parse_rows(data, symbol)
        except Exception as ex:
            logger.exception(f"get_klines_by_time {symbol}: {ex}")
            return self._empty_df()

    # ── Internal helpers ──────────────────────────────────────────────────────

    def _parse_rows(self, data: dict, symbol: str) -> pd.DataFrame:
        """
        Phemex kline row layout (v2):
        [timestamp_sec, open_Ep, high_Ep, low_Ep, close_Ep, volume, close_Ep, ...]
        index 6 = close in scaled integer format (Ep).
        """
        rows = data.get("data", {}).get("rows", [])
        if not rows:
            logger.debug(f"_parse_rows {symbol}: empty rows")
            return self._empty_df()

        inst = self.instruments.get(symbol, {})
        scale = inst.get("_parsed_price_scale", 0.0)
        if scale <= 0:
            tick = float(inst.get("tickSize", 0.0001))
            scale = 1.0 / tick if tick > 0 else 10_000.0

        parsed: list[tuple[int, float]] = []
        for r in rows:
            if len(r) >= 7:
                try:
                    parsed.append((int(r[0]), float(r[6]) / scale))
                except (TypeError, ValueError):
                    continue

        if not parsed:
            return self._empty_df()

        df = pd.DataFrame(parsed, columns=["Time", "Close"])
        df["Time"] = pd.to_datetime(df["Time"], unit="s", utc=True)
        df.set_index("Time", inplace=True)
        df.sort_index(inplace=True)
        return df

    async def _throttle(self) -> None:
        """Enforce minimum interval between kline requests."""
        async with self._kline_lock:
            elapsed = time.monotonic() - self._last_kline_time
            gap = self._cfg.kline_interval_sec - elapsed
            if gap > 0:
                await asyncio.sleep(gap)
            self._last_kline_time = time.monotonic()

    @staticmethod
    def _empty_df() -> pd.DataFrame:
        return pd.DataFrame(columns=["Close"])
