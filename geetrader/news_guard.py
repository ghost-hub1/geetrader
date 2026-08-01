"""
GeeTools Trader v3.0 — Economic Calendar & News Guard
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
WHY THIS MATTERS:
  High-impact economic news (Fed rate decisions, NFP jobs report, CPI
  inflation data) can move markets 200-500 pips in SECONDS. If the bot
  opens a trade right before one of these events, it can wipe out an
  entire day's worth of gains in one candle.

  Professional traders don't trade during these windows. Neither should we.

  This module:
  1. Fetches the economic calendar from a free API (no key needed)
  2. Identifies high-impact events in the next X minutes
  3. Blocks trading during the blackout window around those events
  4. Also blocks trading during known low-liquidity periods (weekends,
     Asian session for Forex, etc.)

  Free calendar source: ForexFactory-compatible calendar via 
  trading economics or a simple hardcoded schedule for major recurring events.
"""

import requests
import time
from datetime import datetime, timedelta, timezone
from dataclasses import dataclass, field
from typing import List, Optional, Tuple
import logger as log


# ── News blackout window ───────────────────────────────────────────────────────
# Block trading X minutes BEFORE and Y minutes AFTER a high-impact event
MINUTES_BEFORE = 15
MINUTES_AFTER  = 30

# ── Known recurring high-impact events (UTC times, approximate) ────────────────
# These are the events that matter most. We hardcode the regular ones
# since they happen on a predictable schedule.
RECURRING_EVENTS = [
    # Format: (description, weekday 0=Mon, UTC hour, UTC minute, currencies_affected)
    # US NFP — first Friday of month, 13:30 UTC
    # We detect "first Friday" in code, not hardcoded date

    # FOMC meetings — 8 per year, 19:00 UTC — we flag Wednesdays 18:00-20:00
    {"name": "FOMC Decision Window", "weekday": 2, "hour": 18, "minute": 0,
     "duration_min": 120, "currencies": ["USD", "all_crypto"], "impact": "HIGH"},

    # US CPI — 2nd or 3rd Tuesday of month, 13:30 UTC
    {"name": "US CPI Release Window", "weekday": 1, "hour": 13, "minute": 0,
     "duration_min": 90, "currencies": ["USD", "EUR", "GBP", "all_crypto"], "impact": "HIGH"},

    # US NFP — first Friday of month, 13:30 UTC
    {"name": "US NFP Release Window", "weekday": 4, "hour": 13, "minute": 0,
     "duration_min": 90, "currencies": ["USD", "all_crypto"], "impact": "CRITICAL"},
]

# ── Low liquidity periods ─────────────────────────────────────────────────────
# Times to avoid trading Forex (Crypto trades 24/7 so less relevant)
FOREX_AVOID_HOURS_UTC = [
    # Weekend: Friday 21:00 UTC → Sunday 21:00 UTC
    # Asian session dead zone for EUR/USD: 18:00-21:00 UTC (market transition)
]


@dataclass
class NewsEvent:
    name: str
    time_utc: datetime
    currencies: List[str]
    impact: str   # "HIGH", "CRITICAL", "MEDIUM"
    minutes_until: float


@dataclass
class CalendarStatus:
    safe_to_trade: bool
    reason: str
    next_event: Optional[NewsEvent] = None
    blackout_until: Optional[datetime] = None
    events_today: List[NewsEvent] = field(default_factory=list)


def _fetch_live_calendar(hours_ahead: int = 24) -> List[NewsEvent]:
    """
    Fetch live economic calendar from ForexFactory JSON feed.
    Free, no API key needed. Falls back gracefully if unavailable.
    """
    events = []
    try:
        # ForexFactory provides a weekly calendar
        url = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
        resp = requests.get(url, timeout=8,
                           headers={"User-Agent": "Mozilla/5.0"})
        if resp.status_code != 200:
            return events

        data = resp.json()
        now_utc = datetime.now(timezone.utc)
        cutoff  = now_utc + timedelta(hours=hours_ahead)

        for item in data:
            impact = item.get("impact", "").upper()
            if impact not in ("HIGH", "MEDIUM"):
                continue

            # Parse event time
            try:
                date_str = item.get("date", "")
                time_str = item.get("time", "")
                if not date_str or not time_str or time_str == "All Day":
                    continue

                # Format: "01-06-2025" and "8:30am"
                dt_str = f"{date_str} {time_str}"
                event_dt = datetime.strptime(dt_str, "%m-%d-%Y %I:%M%p")
                event_dt = event_dt.replace(tzinfo=timezone.utc)
            except Exception:
                continue

            if event_dt < now_utc or event_dt > cutoff:
                continue

            country = item.get("country", "").upper()
            currency_map = {
                "USD": ["USD", "EUR_USD", "GBP_USD", "USD_JPY", "AUD_USD",
                        "BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT"],
                "EUR": ["EUR_USD", "GBP_JPY", "BTCUSDT"],
                "GBP": ["GBP_USD", "GBP_JPY"],
                "JPY": ["USD_JPY", "GBP_JPY"],
                "AUD": ["AUD_USD"],
            }
            affected = currency_map.get(country, [country])

            minutes_until = (event_dt - now_utc).total_seconds() / 60

            events.append(NewsEvent(
                name=item.get("title", "Economic Event"),
                time_utc=event_dt,
                currencies=affected,
                impact="CRITICAL" if impact == "HIGH" and country == "USD" else impact,
                minutes_until=round(minutes_until, 1),
            ))

    except Exception as e:
        log.errors.warning(f"[Calendar] Live fetch failed: {e} — using fallback")

    return sorted(events, key=lambda e: e.time_utc)


def _check_recurring_events(symbol: str) -> Optional[NewsEvent]:
    """
    Check hardcoded recurring events based on day/time.
    Includes logic to check if a Friday is strictly the FIRST Friday of the month.
    """
    now_utc = datetime.now(timezone.utc)
    weekday = now_utc.weekday()  # 0=Mon, 4=Fri

    for ev in RECURRING_EVENTS:
        if ev["weekday"] != weekday:
            continue

        # If event is NFP, ensure it is strictly the FIRST Friday of the month (day <= 7)
        if "NFP" in ev["name"]:
            if now_utc.day > 7:
                continue

        # Check if we are within the event's window
        ev_start = now_utc.replace(hour=ev["hour"], minute=ev["minute"],
                                   second=0, microsecond=0)
        ev_end   = ev_start + timedelta(minutes=ev["duration_min"])

        if ev_start - timedelta(minutes=MINUTES_BEFORE) <= now_utc <= ev_end:
            affects = ev["currencies"]
            # Exclude crypto from hardcoded forex news blocks
            if any(c in symbol for c in ["BTC","ETH","SOL","BNB","XRP"]):
                continue

            if any(c in symbol for c in affects):
                return NewsEvent(
                    name=ev["name"], time_utc=ev_start,
                    currencies=affects, impact=ev["impact"],
                    minutes_until=(ev_start - now_utc).total_seconds() / 60,
                )

    return None


def _is_weekend_gap(symbol: str) -> Tuple[bool, str]:
    """Check if we're in a Forex weekend gap (market closed)."""
    if not any(c in symbol for c in ["EUR", "GBP", "USD_JPY", "AUD", "GBP_JPY"]):
        return False, ""  # Crypto is 24/7

    now_utc = datetime.now(timezone.utc)
    weekday = now_utc.weekday()
    hour    = now_utc.hour

    # Forex market closed: Friday 21:00 UTC to Sunday 21:00 UTC
    if weekday == 4 and hour >= 21:
        return True, "Forex market closed (Friday close)"
    if weekday == 5:
        return True, "Forex market closed (Saturday)"
    if weekday == 6 and hour < 21:
        return True, "Forex market closed (Sunday pre-open)"

    return False, ""


# Cache live events for 30 mins to avoid hammering the API
_cache: dict = {"events": [], "fetched_at": 0}
CACHE_DURATION = 1800  # 30 minutes


def check_calendar(symbol: str) -> CalendarStatus:
    """
    Main function. Call before every trade entry.
    Returns CalendarStatus.safe_to_trade = False if news event imminent.
    """
    global _cache

    # ── Weekend check ───────────────────────────────────────────────
    is_weekend, weekend_reason = _is_weekend_gap(symbol)
    if is_weekend:
        return CalendarStatus(
            safe_to_trade=False,
            reason=weekend_reason,
        )

    # ── Refresh live calendar cache ─────────────────────────────────
    now = time.time()
    if now - _cache["fetched_at"] > CACHE_DURATION:
        _cache["events"]     = _fetch_live_calendar(hours_ahead=6)
        _cache["fetched_at"] = now
        log.runtime.info(f"[Calendar] Refreshed — {len(_cache['events'])} events in next 6h")

    events = _cache["events"]

    # ── Check if any event affects this symbol ──────────────────────
    now_utc = datetime.now(timezone.utc)

    for ev in events:
        symbol_affected = False
        for currency in ev.currencies:
            if currency.upper() in symbol.upper() or currency == "all_crypto":
                symbol_affected = True
                break

        if not symbol_affected:
            continue

        # Is the event within the blackout window?
        event_blackout_start = ev.time_utc - timedelta(minutes=MINUTES_BEFORE)
        event_blackout_end   = ev.time_utc + timedelta(minutes=MINUTES_AFTER)

        if event_blackout_start <= now_utc <= event_blackout_end:
            blackout_until = event_blackout_end
            mins_left = (blackout_until - now_utc).total_seconds() / 60

            log.runtime.warning(
                f"[Calendar] BLACKOUT {symbol} — {ev.name} "
                f"({ev.impact}) — resume in {mins_left:.0f} min"
            )
            return CalendarStatus(
                safe_to_trade=False,
                reason=f"{ev.impact} NEWS: {ev.name} — blackout for {mins_left:.0f} more minutes",
                next_event=ev,
                blackout_until=blackout_until,
                events_today=events,
            )

        # Is a HIGH impact event coming up very soon? (within 15 min)
        if 0 < ev.minutes_until <= MINUTES_BEFORE and ev.impact in ("HIGH", "CRITICAL"):
            return CalendarStatus(
                safe_to_trade=False,
                reason=f"⚠ {ev.impact} event in {ev.minutes_until:.0f}min: {ev.name} — standing down",
                next_event=ev,
                events_today=events,
            )

    # ── Fallback: check hardcoded recurring events ──────────────────
    recurring = _check_recurring_events(symbol)
    if recurring:
        return CalendarStatus(
            safe_to_trade=False,
            reason=f"RECURRING {recurring.impact}: {recurring.name} — blackout active",
            next_event=recurring,
        )

    # ── All clear ───────────────────────────────────────────────────
    next_ev = events[0] if events else None
    reason  = "Clear"
    if next_ev:
        reason = f"Clear — next event in {next_ev.minutes_until:.0f}min: {next_ev.name}"

    return CalendarStatus(
        safe_to_trade=True,
        reason=reason,
        next_event=next_ev,
        events_today=events,
    )
