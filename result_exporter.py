"""
result_exporter.py — Serialises list[MetricsResult] to a structured JSON file.

Output schema
─────────────
{
  "meta": {
    "generated_at_utc": "2024-06-01 12:00:00 UTC",
    "generated_at_ms":  1717243200000,
    "config_summary": { ... },
    "total_results": 42
  },
  "results": [
    {
      "rank": 1,
      "symbol": "ORDI",
      "phemex_symbol": "ORDIUSDT",
      "listing_ts_ms": 1700000000000,
      "listing_ts_str": "2023-11-14 20:00:00 UTC",
      "price_at_listing": 12.34,
      "price_at_delta": 15.67,
      "delta_pct": 26.9770,
      "delta_minutes": 15,
      "rsi_14": 72.11,
      "trend": "UP",
      "klines_count": 95
    },
    ...
  ]
}
"""
from __future__ import annotations

import json
import os
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Any

from c_log import UnifiedLogger
from config import AppConfig
from models import MetricsResult

logger = UnifiedLogger("result_exporter")


class ResultExporter:
    """Writes backtest results to a pretty-printed JSON file."""

    def __init__(self, output_path: str, cfg: AppConfig) -> None:
        self._output_path = output_path
        self._cfg = cfg

    # ── Public ────────────────────────────────────────────────────────────────

    def export(self, results: list[MetricsResult]) -> str:
        """Serialise results and write JSON. Returns the output file path."""
        self._ensure_dir()

        now_utc = datetime.now(timezone.utc)
        payload: dict[str, Any] = {
            "meta": {
                "generated_at_utc": now_utc.strftime("%Y-%m-%d %H:%M:%S UTC"),
                "generated_at_ms": int(now_utc.timestamp() * 1000),
                "config_summary": self._config_summary(),
                "total_results": len(results),
            },
            "results": [
                self._serialise(r, rank=i + 1)
                for i, r in enumerate(results)
            ],
        }

        with open(self._output_path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2, ensure_ascii=False)

        logger.info(
            f"Exported {len(results)} results → {self._output_path}"
        )
        return self._output_path

    # ── Private ───────────────────────────────────────────────────────────────

    def _ensure_dir(self) -> None:
        dir_path = os.path.dirname(self._output_path)
        if dir_path:
            os.makedirs(dir_path, exist_ok=True)

    def _config_summary(self) -> dict[str, Any]:
        return {
            "delta_minutes": self._cfg.delta.delta_minutes,
            "min_delta_pct": self._cfg.delta.min_delta_pct,
            "rsi_timeframe": self._cfg.phemex.rsi_timeframe,
            "rsi_window": self._cfg.phemex.rsi_window,
            "trend_fast_ema": self._cfg.trend.fast_ema,
            "trend_slow_ema": self._cfg.trend.slow_ema,
            "upbit_max_pages": self._cfg.upbit.max_pages,
        }

    @staticmethod
    def _serialise(r: MetricsResult, rank: int) -> dict[str, Any]:
        d = asdict(r)
        return {
            "rank":             rank,
            "symbol":           d["symbol"],
            "phemex_symbol":    d["phemex_symbol"],
            "listing_ts_ms":    d["listing_ts_ms"],
            "listing_ts_str":   d["listing_ts_str"],
            "price_at_listing": d["price_at_listing"],
            "price_at_delta":   d["price_at_delta"],
            "delta_pct":        d["delta_pct"],
            "delta_minutes":    d["delta_minutes"],
            "rsi_14":           d["rsi_14"],
            "trend":            d["trend"],
            "klines_count":     d["klines_count"],
        }
