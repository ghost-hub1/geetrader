"""
GeeTools Trader — Session Engine & Risk Guard
"""
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Dict, Tuple, Optional

@dataclass
class SessionInfo:
    name: str
    quality: str  # "HIGH", "MEDIUM", "LOW"
    description: str

# Standard Trading Sessions
SESSIONS = {
    "LONDON": SessionInfo("London Session", "HIGH", "High volume, clean directional moves"),
    "NEW_YORK": SessionInfo("New York Session", "HIGH", "High volume, news-driven momentum"),
    "OVERLAP": SessionInfo("London/NY Overlap", "HIGH", "Peak liquidity and lowest spreads"),
    "ASIAN": SessionInfo("Asian Session", "LOW", "Ranging, low volume, potential chop"),
    "OFF_HOURS": SessionInfo("Off Hours", "LOW", "Low liquidity"),
}

def get_session(dt: Optional[datetime] = None) -> SessionInfo:
    """Returns the active trading session based on current UTC time."""
    if dt is None:
        dt = datetime.now(timezone.utc)
    hour = dt.hour

    if 7 <= hour < 12:
        return SESSIONS["LONDON"]
    elif 12 <= hour < 16:
        return SESSIONS["OVERLAP"]
    elif 16 <= hour < 21:
        return SESSIONS["NEW_YORK"]
    elif 0 <= hour < 7:
        return SESSIONS["ASIAN"]
    else:
        return SESSIONS["OFF_HOURS"]

# -------------------------------------------------------------------
# DAILY RISK LIMITS & SCHEDULE GUARDS
# -------------------------------------------------------------------
DAILY_PROFIT_TARGET_USD = 300.0
DAILY_MAX_LOSS_USD = -200.0
_daily_pnl_tracker = {"date": None, "pnl": 0.0}

def update_daily_pnl(trade_pnl: float):
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if _daily_pnl_tracker["date"] != today:
        _daily_pnl_tracker["date"] = today
        _daily_pnl_tracker["pnl"] = 0.0
    _daily_pnl_tracker["pnl"] += trade_pnl

def is_daily_target_reached() -> Tuple[bool, str]:
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if _daily_pnl_tracker["date"] == today:
        current_pnl = _daily_pnl_tracker["pnl"]
        if current_pnl >= DAILY_PROFIT_TARGET_USD:
            return True, f"🎯 Daily Profit Target Reached (+${current_pnl:.2f})."
        if current_pnl <= DAILY_MAX_LOSS_USD:
            return True, f"🛑 Daily Loss Limit Reached (${current_pnl:.2f})."
    return False, ""

def is_symbol_allowed_now(symbol: str) -> bool:
    """
    Checks if a symbol is allowed to be scanned right now:
    - Crypto (BTC, ETH, etc.): Allowed 7 days/week during daytime (07:00-21:00 UTC).
    - Forex/Metals: Mon-Fri daytime (07:00-20:30 UTC). Blocked weekends.
    """
    now = datetime.now(timezone.utc)
    weekday = now.weekday()
    hour = now.hour
    minute = now.minute

    is_crypto = any(c in symbol.upper() for c in ["BTC", "ETH", "SOL", "BNB", "XRP", "USDT"])
    
    limit_reached, _ = is_daily_target_reached()
    if limit_reached:
        return False

    if is_crypto:
        return 7 <= hour < 21

    # Forex Weekend Guard
    if weekday == 4 and (hour > 20 or (hour == 20 and minute >= 30)):
        return False
    if weekday == 5:
        return False
    if weekday == 6 and hour < 21:
        return False

    return 7 <= hour < 21

def should_skip_session(*args, **kwargs) -> bool:
    """
    Accepts arbitrary arguments passed by bot.py (session, symbol, etc.).
    Returns True if trading should be skipped for the given parameters.
    """
    symbol = None
    session = None

    for arg in args:
        if isinstance(arg, str):
            symbol = arg
        elif isinstance(arg, SessionInfo):
            session = arg

    if "symbol" in kwargs:
        symbol = kwargs["symbol"]
    if "session" in kwargs:
        session = kwargs["session"]

    # If a symbol is passed, use symbol-specific schedule rules
    if symbol:
        return not is_symbol_allowed_now(symbol)

    # Fallback to session quality check
    if session is None:
        session = get_session()
    return session.quality == "LOW" and session.name == "Off Hours"

def get_position_size_modifier(session: SessionInfo) -> float:
    """Scales position size based on session quality."""
    if session.quality == "HIGH":
        return 1.0
    elif session.quality == "MEDIUM":
        return 0.75
    else:
        return 0.50


# --- DAY/NIGHT + WEEKEND SCHEDULING (added by patch v2) -----------------
import config as _config


def _is_crypto_symbol(symbol: str) -> bool:
    return any(c in symbol.upper() for c in ["BTC", "ETH", "SOL", "BNB", "XRP", "USDT"])


def _schedule_cfg():
    return getattr(_config, 'schedule', None)


def trading_mode() -> str:
    sc = _schedule_cfg()
    return getattr(sc, 'trading_mode', 'day_only') if sc else 'day_only'


def day_window() -> Tuple[int, int]:
    sc = _schedule_cfg()
    start = getattr(sc, 'day_start_hour', 6) if sc else 6
    end   = getattr(sc, 'day_end_hour', 21) if sc else 21
    return start, end


def is_daytime_now() -> bool:
    start, end = day_window()
    hour = datetime.now(timezone.utc).hour
    return start <= hour < end


def is_forex_weekend_closed() -> bool:
    """True Fri 20:30 UTC through Sun 21:00 UTC — standard forex market hours."""
    now = datetime.now(timezone.utc)
    weekday = now.weekday()  # Mon=0 ... Sun=6
    hour, minute = now.hour, now.minute
    if weekday == 4 and (hour > 20 or (hour == 20 and minute >= 30)):
        return True
    if weekday == 5:
        return True
    if weekday == 6 and hour < 21:
        return True
    return False


def _market_mode() -> str:
    """Added by patch v21. Manual override, layered on top of the automatic
    weekend forex-closure rule below — not a replacement for it."""
    mode = getattr(_config, 'market_mode', 'both')
    return mode if mode in ("both", "crypto_only", "forex_only") else "both"


def is_symbol_excluded(symbol: str) -> bool:
    """Added. Manual per-symbol exclusion — checked before anything else."""
    excluded = getattr(_config, 'excluded_symbols', []) or []
    return symbol in excluded


def can_scan_symbol(symbol: str) -> bool:
    """Whether `symbol` should even be scanned right now (data gathering).
    Crypto: always, unless Market Mode is forex_only. Forex/Gold: not while
    the forex market is weekend-closed, and not if Market Mode is crypto_only."""
    if is_symbol_excluded(symbol):  # added — manual exclusion checked first
        return False
    is_crypto = _is_crypto_symbol(symbol)
    mode = _market_mode()  # added by patch v21
    if mode == "crypto_only" and not is_crypto:
        return False
    if mode == "forex_only" and is_crypto:
        return False
    if is_crypto:
        return True
    return not is_forex_weekend_closed()


def can_trade_now(symbol: str) -> Tuple[bool, str]:
    """Whether a NEW trade may be OPENED right now for `symbol`.
    Separate from can_scan_symbol — the bot can keep scanning/logging
    outside these hours, it just won't open new positions."""
    if is_symbol_excluded(symbol):  # added
        return False, "Symbol manually excluded"
    _is_crypto = _is_crypto_symbol(symbol)
    _mode = _market_mode()  # added by patch v21
    if _mode == "crypto_only" and not _is_crypto:
        return False, "Market Mode set to Crypto Only"
    if _mode == "forex_only" and _is_crypto:
        return False, "Market Mode set to Forex Only"
    if not _is_crypto_symbol(symbol) and is_forex_weekend_closed():
        return False, "Forex market closed for the weekend"
    if trading_mode() == "day_only" and not is_daytime_now():
        start, end = day_window()
        return False, f"Outside trading hours ({start:02d}:00-{end:02d}:00 UTC, day-only mode)"
    return True, "OK"

def is_weekend_pause() -> bool:
    now = datetime.now(timezone.utc)
    return now.hour < 7 or now.hour >= 21
