"""
upbit_parser.py — Fetches and parses Upbit listing history from their notice API.

Endpoint: GET https://api-manager.upbit.com/api/v1/notices
          ?page=N&per_page=100

A notice is classified as a "listing event" if its Korean title contains at least
one of the configured listing keywords. The coin symbol is extracted from the
title using a cascade of regex patterns that cover the most common title formats
Upbit has used over the years.
"""
from __future__ import annotations

import asyncio
import re
from datetime import datetime, timezone
from typing import Optional

import aiohttp

from c_log import UnifiedLogger
from config import UpbitConfig
from models import ListingEvent

logger = UnifiedLogger("upbit_parser")

# ─── Symbol extraction regexes (tried in order) ───────────────────────────────
# Most Upbit titles look like:
#   "XXX 원화 마켓 추가 안내"               → group in front of 마켓
#   "디지털 자산 추가 (XXX, YYY)"          → inside parens at end
#   "비트코인(BTC) 원화 마켓 추가 안내"    → paren right after Korean name
#   "[공지] ETH 마켓 추가 안내"            → standalone uppercase word
_SYMBOL_RE: list[re.Pattern[str]] = [
    # Pattern A: (SYM) before a market keyword
    re.compile(r"\(([A-Z0-9]{2,12})\)\s*(?:원화|KRW|BTC|USDT|마켓|Market)", re.I),
    # Pattern B: market keyword after (SYM)
    re.compile(r"\(([A-Z0-9]{2,12})\)", re.I),
    # Pattern C: uppercase word directly before 마켓 or 상장
    re.compile(r"\b([A-Z][A-Z0-9]{1,11})\b(?=\s*(?:원화|마켓|상장|Market|추가))", re.I),
    # Pattern D: uppercase block anywhere (last resort)
    re.compile(r"(?<!\w)([A-Z][A-Z0-9]{2,11})(?!\w)"),
]

# Words that look like symbols but are not coin tickers
_BLACKLIST: frozenset[str] = frozenset({
    "KRW", "BTC", "ETH", "USDT", "THE", "NEW", "FOR", "AND",
    "ALL", "CEO", "ICO", "API", "FAQ", "URL", "USD", "EUR",
    "NFT", "DeFi", "DEFI", "DAO", "IPO", "DEX", "CEX",
})


# ─── Helpers ──────────────────────────────────────────────────────────────────

def _extract_symbol(title: str) -> Optional[str]:
    """Return the most likely coin symbol from a notice title, or None."""
    for pat in _SYMBOL_RE:
        for m in pat.finditer(title):
            candidate = m.group(1).upper()
            if candidate not in _BLACKLIST and 2 <= len(candidate) <= 12:
                return candidate
    return None


def _parse_ts_ms(dt_str: str) -> int:
    """
    Parse an ISO-8601 datetime string (possibly with +09:00 KST offset)
    and return UTC milliseconds.
    Returns 0 on parse failure.
    """
    if not dt_str:
        return 0
    try:
        dt = datetime.fromisoformat(dt_str)
        return int(dt.astimezone(timezone.utc).timestamp() * 1000)
    except Exception:
        # Fallback: strip offset and assume KST (+9h)
        try:
            clean = dt_str[:19]  # "2024-01-15T08:30:00"
            dt = datetime.strptime(clean, "%Y-%m-%dT%H:%M:%S")
            # KST = UTC+9
            utc_ts = dt.timestamp() - 9 * 3600
            return int(utc_ts * 1000)
        except Exception:
            return 0


def _ms_to_human(ts_ms: int) -> str:
    dt = datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc)
    return dt.strftime("%Y-%m-%d %H:%M:%S UTC")


def _symbol_to_phemex(upbit_sym: str) -> str:
    """
    Map Upbit coin symbol → Phemex USDT perpetual symbol.
    e.g. "BTC" → "BTCUSDT", "1000SHIB" → "1000SHIBUSDT"
    """
    return f"{upbit_sym.upper()}USDT"


# ─── Main parser class ────────────────────────────────────────────────────────

class UpbitListingParser:
    """
    Fetches paginated Upbit notice history and extracts listing events.

    Usage::

        parser = UpbitListingParser(cfg.upbit)
        async with aiohttp.ClientSession() as session:
            events = await parser.fetch_listing_history(session)
    """

    def __init__(self, cfg: UpbitConfig) -> None:
        self._cfg = cfg
        self._notice_url = f"{cfg.notice_base_url}{cfg.notice_path}"

    async def fetch_listing_history(
        self, session: aiohttp.ClientSession
    ) -> list[ListingEvent]:
        """
        Iterate over all notice pages and return deduplicated listing events
        sorted chronologically (oldest → newest).
        """
        all_events: list[ListingEvent] = []

        for page in range(1, self._cfg.max_pages + 1):
            page_events = await self._fetch_page(session, page)
            if not page_events:
                logger.info(f"Page {page}: no listing notices found — stopping pagination")
                break
            all_events.extend(page_events)
            logger.info(
                f"Page {page:>3}: +{len(page_events):>3} events "
                f"(running total: {len(all_events)})"
            )
            await asyncio.sleep(self._cfg.request_delay_sec)

        # Deduplicate by notice_id
        seen: set[int] = set()
        unique: list[ListingEvent] = []
        for ev in all_events:
            if ev.notice_id not in seen:
                seen.add(ev.notice_id)
                unique.append(ev)

        unique.sort(key=lambda e: e.listing_ts_ms)
        logger.info(f"Upbit parser done — {len(unique)} unique listing events")
        return unique

    # ── Private ───────────────────────────────────────────────────────────────

    async def _fetch_page(
        self, session: aiohttp.ClientSession, page: int
    ) -> list[ListingEvent]:
        params = {"page": page, "per_page": self._cfg.per_page}
        headers = {"Accept": "application/json", "User-Agent": "Mozilla/5.0"}

        try:
            async with session.get(
                self._notice_url,
                params=params,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                if resp.status != 200:
                    logger.error(
                        f"Upbit notice API HTTP {resp.status} on page {page}"
                    )
                    return []
                payload = await resp.json(content_type=None)
        except asyncio.TimeoutError:
            logger.warning(f"Timeout fetching Upbit notices page {page}")
            return []
        except Exception as ex:
            logger.exception(f"_fetch_page({page}): {ex}")
            return []

        notices: list[dict] = payload.get("data", {}).get("list", [])
        if not notices:
            return []

        events: list[ListingEvent] = []
        for notice in notices:
            event = self._parse_notice(notice)
            if event is not None:
                events.append(event)

        return events

    def _parse_notice(self, notice: dict) -> Optional[ListingEvent]:
        """Try to turn a raw notice dict into a ListingEvent. Returns None on miss."""
        title: str = notice.get("title", "")
        notice_id: int = int(notice.get("id", 0))
        created_at: str = notice.get("created_at", "")

        if not self._is_listing_notice(title):
            return None

        symbol = _extract_symbol(title)
        if not symbol:
            logger.debug(f"Symbol not found in: {title!r}")
            return None

        ts_ms = _parse_ts_ms(created_at)
        if ts_ms == 0:
            logger.warning(f"Could not parse timestamp {created_at!r} for notice {notice_id}")
            return None

        return ListingEvent(
            symbol=symbol,
            phemex_symbol=_symbol_to_phemex(symbol),
            listing_ts_ms=ts_ms,
            listing_ts_str=_ms_to_human(ts_ms),
            source_title=title,
            notice_id=notice_id,
        )

    def _is_listing_notice(self, title: str) -> bool:
        return any(kw in title for kw in self._cfg.listing_keywords)
