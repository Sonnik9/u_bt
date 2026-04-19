"""
config.py — All configuration dataclasses.
Edit the defaults here OR override in main.py → build_config().
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# ─── Trend pattern used by TrendSignal ────────────────────────────────────────
TREND_PATTERN: dict[str, Any] = {
    "5m": {"enable": True, "fast": 10, "slow": 30},
}

LOG_DEBUG = True
LOG_ERROR = True
LOG_INFO = True
LOG_WARNING= True
MAX_LOG_LINES = 1000
TIME_ZONE = "UTC"


# ─── Config sections ──────────────────────────────────────────────────────────

@dataclass
class UpbitConfig:
    """Upbit notice/listing API settings."""
    notice_base_url: str = "https://api-manager.upbit.com"
    notice_path: str = "/api/v1/notices"
    per_page: int = 100
    max_pages: int = 20          # 20 pages × 100 = up to 2 000 notices
    request_delay_sec: float = 0.35
    listing_keywords: list[str] = field(default_factory=lambda: [
        "신규 상장",        # New listing
        "마켓 추가",        # Market added
        "디지털 자산 추가", # Digital asset added
        "상장 안내",        # Listing guide
        "원화 마켓",        # KRW market
        "BTC 마켓",
        "USDT 마켓",
    ])


@dataclass
class PhemexConfig:
    """Phemex public API settings."""
    base_url: str = "https://api.phemex.com"
    kline_interval_sec: float = 0.15  # rate-limit guard between kline requests

    # RSI / trend analysis
    rsi_timeframe: str = "5m"    # 1m | 5m | 15m | 30m | 1h
    rsi_window: int = 14
    klines_limit: int = 100      # candles fetched for RSI/trend


@dataclass
class DeltaConfig:
    """Delta computation settings."""
    delta_minutes: int = 15      # T+N minutes after announcement (1–60)
    min_delta_pct: float = 3.0   # minimum |Δ%| to keep a result


@dataclass
class TrendConfig:
    """EMA trend signal settings."""
    enabled: bool = True
    timeframe: str = "5m"
    fast_ema: int = 10
    slow_ema: int = 30


@dataclass
class AppConfig:
    """Root application configuration."""
    upbit: UpbitConfig = field(default_factory=UpbitConfig)
    phemex: PhemexConfig = field(default_factory=PhemexConfig)
    delta: DeltaConfig = field(default_factory=DeltaConfig)
    trend: TrendConfig = field(default_factory=TrendConfig)
    output_path: str = "results/backtest_results.json"
    log_level: str = "INFO"
