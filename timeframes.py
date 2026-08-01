"""
GeeTools Trader v4.0 — Multi-Timeframe Confirmation Engine
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Scalping & Day Trading Structure:
    1H  → Sets the MACRO TREND DIRECTION.
    15M → Entry timing & setup structure.
    5M  → Execution. The signal generated from the main loop.
"""

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple
from indicators import compute_all, ema, rsi as calc_rsi, macd
import logger as log


# Broker interval mapping
INTERVAL_MAP = {
    "1H":  "60",
    "15M": "15",
    "5M":  "5",
}

# --- Configurable MTF context timeframes (added by patch v22) -----------
# Previously hardcoded to 1H/15M for every trading style. RiskEngine.
# set_trading_style() calls set_mtf_timeframes() to project the active
# style's own context timeframes here.
_MTF_MACRO_LABEL, _MTF_MACRO_CODE = "1H", "60"
_MTF_SETUP_LABEL, _MTF_SETUP_CODE = "15M", "15"


def set_mtf_timeframes(setup_label: str, setup_code: str, macro_label: str, macro_code: str):
    """Added by patch v22."""
    global _MTF_MACRO_LABEL, _MTF_MACRO_CODE, _MTF_SETUP_LABEL, _MTF_SETUP_CODE
    _MTF_MACRO_LABEL, _MTF_MACRO_CODE = macro_label, macro_code
    _MTF_SETUP_LABEL, _MTF_SETUP_CODE = setup_label, setup_code


@dataclass
class TimeframeSignal:
    interval: str       # "1H", "15M", "5M"
    trend: str          # "BULLISH", "BEARISH", "NEUTRAL"
    strength: float     # 0-100
    ema_cross: float    # positive = bullish
    rsi: float
    macd_hist: float
    adx: float


@dataclass
class MTFResult:
    aligned: bool                # True if TFs agree with entry direction
    direction: str               # "BUY" or "SELL" supported
    alignment_score: float       # 0-100 alignment confidence
    signals: List[TimeframeSignal]
    reason: str                  # Human-readable status
    bias_1h: str                 # 1H Macro Direction
    bias_15m: str                # 15M Setup Direction


def _trend_from_indicators(ind: Dict) -> Tuple[str, float]:
    """Determine trend direction and strength from indicators."""
    bull_score = 0
    bear_score = 0

    # EMA cross
    if ind["ema_cross"] > 0:
        bull_score += 35
    else:
        bear_score += 35

    # RSI
    rsi = ind["rsi"]
    if rsi > 55:
        bull_score += 20
    elif rsi < 45:
        bear_score += 20
    else:
        bull_score += 10
        bear_score += 10

    # MACD histogram
    if ind["macd_hist"] > 0:
        bull_score += 25
    else:
        bear_score += 25

    # ADX + DI lines
    if ind["adx"] > 20:
        if ind["di_plus"] > ind["di_minus"]:
            bull_score += 20
        else:
            bear_score += 20

    total = bull_score + bear_score
    if total == 0:
        return "NEUTRAL", 0.0

    if bull_score > bear_score * 1.3:
        return "BULLISH", round(bull_score / total * 100, 1)
    elif bear_score > bull_score * 1.3:
        return "BEARISH", round(bear_score / total * 100, 1)
    return "NEUTRAL", 50.0


def _candles_to_dicts(candles) -> List[Dict]:
    """Convert Candle objects to plain dicts for indicators."""
    if not candles:
        return []
    if isinstance(candles[0], dict):
        return candles
    return [
        {"time": c.time, "open": c.open, "high": c.high,
         "low": c.low, "close": c.close, "volume": c.volume}
        for c in candles
    ]


def analyze_timeframe(broker, symbol: str, interval_label: str,
                      interval_code: str, limit: int = 100) -> Optional[TimeframeSignal]:
    """Fetch and analyze a single timeframe for a symbol."""
    try:
        candles_raw = broker.fetch_candles(symbol, interval_code, limit=limit)
        if not candles_raw or len(candles_raw) < 30:
            return None

        candles = _candles_to_dicts(candles_raw)
        ind = compute_all(candles)
        trend, strength = _trend_from_indicators(ind)

        return TimeframeSignal(
            interval=interval_label,
            trend=trend,
            strength=strength,
            ema_cross=ind["ema_cross"],
            rsi=ind["rsi"],
            macd_hist=ind["macd_hist"],
            adx=ind["adx"],
        )
    except Exception as e:
        log.errors.warning(f"[MTF] {symbol} {interval_label}: {e}")
        return None


def check_mtf_alignment(broker, symbol: str, entry_direction: str) -> MTFResult:
    """
    v4.0 Scalp / Day Trading: Fetch 1H and 15M candles and check alignment.
    1H trend is the primary macro filter.
    """
    # Dynamic per-style timeframes, added by patch v22 (was hardcoded 1H/15M)
    tf_configs = [
        (_MTF_MACRO_LABEL, _MTF_MACRO_CODE, 100),   # Macro trend direction
        (_MTF_SETUP_LABEL, _MTF_SETUP_CODE, 100),   # Setup structure
    ]

    signals = []
    for label, code, limit in tf_configs:
        sig = analyze_timeframe(broker, symbol, label, code, limit)
        if sig:
            signals.append(sig)

    if not signals:
        return MTFResult(
            aligned=False, direction=entry_direction,
            alignment_score=0.0, signals=[],
            reason="Could not fetch higher timeframe data",
            bias_1h="UNKNOWN", bias_15m="UNKNOWN",
        )

    weights = {_MTF_MACRO_LABEL: 0.60, _MTF_SETUP_LABEL: 0.40}  # dynamic, added by patch v22
    alignment_score = 0.0
    conflicts = []
    agreements = []

    bias_1h = "UNKNOWN"
    bias_15m = "UNKNOWN"

    for sig in signals:
        w = weights.get(sig.interval, 0.30)

        if sig.interval == _MTF_MACRO_LABEL:  # dynamic, added by patch v22
            bias_1h = sig.trend
        elif sig.interval == _MTF_SETUP_LABEL:
            bias_15m = sig.trend

        if entry_direction == "BUY":
            if sig.trend == "BULLISH":
                alignment_score += w * sig.strength
                agreements.append(f"{sig.interval} ✓ ({sig.trend})")
            elif sig.trend == "BEARISH":
                alignment_score -= w * sig.strength * 0.5
                conflicts.append(f"{sig.interval} ✗ ({sig.trend})")
            else:
                alignment_score += w * 30
                agreements.append(f"{sig.interval} ~ (NEUTRAL)")
        else:  # SELL
            if sig.trend == "BEARISH":
                alignment_score += w * sig.strength
                agreements.append(f"{sig.interval} ✓ ({sig.trend})")
            elif sig.trend == "BULLISH":
                alignment_score -= w * sig.strength * 0.5
                conflicts.append(f"{sig.interval} ✗ ({sig.trend})")
            else:
                alignment_score += w * 30
                agreements.append(f"{sig.interval} ~ (NEUTRAL)")

    alignment_score = max(0.0, min(100.0, round(alignment_score, 1)))

    # Hard filter: 1H Macro Trend must not directly oppose entry signal
    hard_conflict = False
    one_hour = next((s for s in signals if s.interval == _MTF_MACRO_LABEL), None)  # dynamic, added by patch v22
    if one_hour:
        if entry_direction == "BUY" and one_hour.trend == "BEARISH":
            hard_conflict = True
        elif entry_direction == "SELL" and one_hour.trend == "BULLISH":
            hard_conflict = True

    aligned = (alignment_score >= 45.0 and not hard_conflict)

    if hard_conflict:
        reason = f"BLOCKED: {_MTF_MACRO_LABEL} trend ({bias_1h}) directly opposes {entry_direction}. Never fight the higher TF."
    elif aligned:
        reason = f"ALIGNED: {', '.join(agreements)}. Score {alignment_score:.0f}/100."
    else:
        reason = f"WEAK: {', '.join(conflicts or ['insufficient alignment'])}. Score {alignment_score:.0f}/100."

    log.runtime.info(
        f"[MTF] {symbol} {entry_direction} | 1H={bias_1h} 15M={bias_15m} | "
        f"Score={alignment_score:.0f} Aligned={aligned} | {reason[:80]}"
    )

    return MTFResult(
        aligned=aligned,
        direction=entry_direction,
        alignment_score=alignment_score,
        signals=signals,
        reason=reason,
        bias_1h=bias_1h,
        bias_15m=bias_15m,
    )