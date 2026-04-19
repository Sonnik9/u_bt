"""
main.py — Entry point for the Upbit→Phemex listing backtest.

Edit build_config() to change any parameter, then run:
    python main.py
"""
from __future__ import annotations

import asyncio
import sys

from backtest_engine import BacktestEngine
from c_log import UnifiedLogger
from config import AppConfig, DeltaConfig, PhemexConfig, TrendConfig, UpbitConfig
from result_exporter import ResultExporter

logger = UnifiedLogger("main")


# ─── Configuration ─────────────────────────────────────────────────────────────
# All tunable knobs live here. No hidden globals elsewhere.

def build_config() -> AppConfig:
    return AppConfig(
        upbit=UpbitConfig(
            per_page=100,
            max_pages=20,              # ↑ increase to dig deeper into history
            request_delay_sec=0.35,
            listing_keywords=[
                "신규 상장",
                "마켓 추가",
                "디지털 자산 추가",
                "상장 안내",
                "원화 마켓",
                "BTC 마켓",
                "USDT 마켓",
            ],
        ),
        phemex=PhemexConfig(
            kline_interval_sec=0.15,
            rsi_timeframe="5m",        # timeframe for RSI / trend analysis
            rsi_window=14,
            klines_limit=100,          # candles fetched for RSI/trend
        ),
        delta=DeltaConfig(
            delta_minutes=15,          # measure price change at T+N minutes (1–60)
            min_delta_pct=2.0,         # discard events with |Δ%| < this value
        ),
        trend=TrendConfig(
            enabled=True,
            fast_ema=10,
            slow_ema=30,
        ),
        output_path="results/backtest_results.json",
    )


# ─── Runner ────────────────────────────────────────────────────────────────────

async def main() -> None:
    logger.info("╔══════════════════════════════════════════════╗")
    logger.info("║  Upbit Listing → Phemex Delta Backtest       ║")
    logger.info("╚══════════════════════════════════════════════╝")

    cfg = build_config()
    logger.info(
        f"Config: delta_minutes={cfg.delta.delta_minutes}  "
        f"min_delta={cfg.delta.min_delta_pct}%  "
        f"rsi_tf={cfg.phemex.rsi_timeframe}({cfg.phemex.rsi_window})  "
        f"trend_ema={cfg.trend.fast_ema}/{cfg.trend.slow_ema}"
    )

    engine = BacktestEngine(cfg)
    results = await engine.run()

    if not results:
        logger.warning("No results matched the configured criteria — exiting.")
        sys.exit(0)

    # Export
    exporter = ResultExporter(cfg.output_path, cfg)
    out_path = exporter.export(results)

    # Console summary (top 15)
    logger.info("")
    logger.info("─── Top results by |Δ%| ─────────────────────────────────")
    header = f"{'#':>3}  {'Symbol':>16}  {'Δ%':>8}  {'RSI':>6}  {'Trend':<6}  Listed at"
    logger.info(header)
    logger.info("─" * len(header))
    for r in results[:15]:
        arrow = "↑" if r.delta_pct > 0 else "↓"
        rsi_str = f"{r.rsi_14:.1f}" if r.rsi_14 is not None else "  N/A"
        trend_str = r.trend or "N/A"
        logger.info(
            f"{r.rank:>3}  {r.phemex_symbol:>16}  "
            f"{r.delta_pct:>+7.2f}%{arrow}  "
            f"{rsi_str:>6}  {trend_str:<6}  {r.listing_ts_str}"
        )

    logger.info("")
    logger.info(f"✓ Full results written to: {out_path}")


if __name__ == "__main__":
    asyncio.run(main())
