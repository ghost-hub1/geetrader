from volume_guard import apply_volume_weighted_pattern_score, is_valid_reversal_pattern
from patterns import is_bullish_pinbar, is_bearish_pinbar
"""
GeeTools Trader v4.0 — Signal Engine (Rebuilt Clean)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Lessons from v4 testing:
  - DO NOT hard-skip ranging — crypto is often ranging and still tradeable
  - DO NOT use vol_ratio < 0.4 threshold for LOW_VOL — weekend volume is
    always lower, this killed all crypto signals on weekends
  - Regime multipliers should reduce confidence, not eliminate signals
  - Weekly filter is useful but should reduce confidence, not hard-block
  - Keep it clean: score each direction, pick the stronger one, apply regime
"""

from typing import Dict, Optional, List
from collections import deque
from enum import Enum
import config
import logger as log
import adaptive_weights
from divergence import detect_divergence
from session import get_session

class Signal(str, Enum):
    BUY   = "BUY"
    SELL  = "SELL"
    HOLD  = "HOLD"
    WATCH = "WATCH"

class Regime(str, Enum):
    TRENDING = "Trending"
    RANGING  = "Ranging"
    VOLATILE = "Volatile"
    LOW_VOL  = "Low Volume"

_history: Dict[str, deque] = {}

def _get_history(key: str) -> deque:
    if key not in _history:
        _history[key] = deque(maxlen=5)
    return _history[key]

def detect_regime(ind: Dict) -> Regime:
    """
    Fixed thresholds — ADX > 18 → Trending (was too strict at higher values).
    LOW_VOL only fires when volume is truly dead (< 0.3, not 0.4).
    """
    adx       = ind.get("adx", 0)
    bb_width  = ind.get("bb_width", 2.0)
    vol_ratio = ind.get("vol_ratio", 1.0)

    if vol_ratio < 0.30:           return Regime.LOW_VOL   # genuinely dead market
    if adx > 30 and bb_width > 5:  return Regime.VOLATILE
    if adx >= 18:                   return Regime.TRENDING
    return Regime.RANGING

# ── Dimension scorers ─────────────────────────────────────────────────────────

def _score_trend(ind: Dict, direction: str) -> float:
    cross = ind.get("ema_cross", 0)
    prev  = ind.get("ema_cross_prev", 0)
    adx   = ind.get("adx", 0)
    dip   = ind.get("di_plus", 0)
    dim   = ind.get("di_minus", 0)

    if direction == "BUY":
        ema_s = 1.0 if (cross > 0 and prev <= 0) else 0.75 if cross > 0 else 0.1
        adx_s = (1.0 if adx > 25 and dip > dim else
                 0.75 if adx > 15 and dip > dim else
                 0.4  if adx > 15 else 0.2)
    else:
        ema_s = 1.0 if (cross < 0 and prev >= 0) else 0.75 if cross < 0 else 0.1
        adx_s = (1.0 if adx > 25 and dim > dip else
                 0.75 if adx > 15 and dim > dip else
                 0.4  if adx > 15 else 0.2)

    return round(ema_s * 0.6 + adx_s * 0.4, 4)


def _score_momentum(ind: Dict, direction: str) -> float:
    rsi  = ind.get("rsi", 50)
    macd = ind.get("macd_hist", 0)
    mom  = ind.get("momentum", 0)

    if direction == "BUY":
        rsi_s  = (1.0 if rsi < 35 else 0.85 if rsi < 45 else
                  0.65 if rsi < 55 else 0.35 if rsi < 65 else 0.05)
        macd_s = 1.0 if macd > 0 else 0.15
        mom_s  = (1.0 if mom > 1.5 else 0.8 if mom > 0.5 else
                  0.55 if mom > 0 else 0.1)
    else:
        rsi_s  = (1.0 if rsi > 65 else 0.85 if rsi > 55 else
                  0.65 if rsi > 45 else 0.35 if rsi > 35 else 0.05)
        macd_s = 1.0 if macd < 0 else 0.15
        mom_s  = (1.0 if mom < -1.5 else 0.8 if mom < -0.5 else
                  0.55 if mom < 0 else 0.1)

    return round(rsi_s * 0.40 + macd_s * 0.35 + mom_s * 0.25, 4)


def _score_volume(ind: Dict) -> float:
    r = ind.get("vol_ratio", 1.0)
    if r >= 2.5:   return 1.0
    elif r >= 1.8: return 0.90
    elif r >= 1.3: return 0.75
    elif r >= 0.8: return 0.60   # slightly below average is still fine
    elif r >= 0.5: return 0.45
    return 0.25


def _score_structure(ind: Dict, direction: str) -> float:
    pvwap  = ind.get("price_vs_vwap", 0)
    close  = ind.get("close", ind.get("bb_mid", 0))
    bb_mid = ind.get("bb_mid", close)
    bb_hi  = ind.get("bb_upper", close * 1.02)
    bb_lo  = ind.get("bb_lower", close * 0.98)

    if direction == "BUY":
        vwap_s = 0.85 if pvwap >= 0 else 0.25
        bb_s   = (1.0 if close <= bb_lo else 0.75 if close < bb_mid else
                  0.45 if close < bb_mid + (bb_hi-bb_mid)*0.5 else 0.20)
    else:
        vwap_s = 0.85 if pvwap <= 0 else 0.25
        bb_s   = (1.0 if close >= bb_hi else 0.75 if close > bb_mid else
                  0.45 if close > bb_mid - (bb_mid-bb_lo)*0.5 else 0.20)

    return round(vwap_s * 0.6 + bb_s * 0.4, 4)


def _score_volatility(ind: Dict, regime: Regime) -> float:
    if regime == Regime.VOLATILE: return 0.35
    if regime == Regime.LOW_VOL:  return 0.60
    bb_w = ind.get("bb_width", 2.0)
    if bb_w < 1.0:   return 0.85
    elif bb_w < 2.5: return 1.0
    elif bb_w < 4.0: return 0.75
    elif bb_w < 6.0: return 0.45
    return 0.15


def _score_stoch(ind: Dict, direction: str) -> float:
    k = ind.get("stoch_k", 50)
    if direction == "BUY":
        return (1.0 if k < 20 else 0.80 if k < 35 else
                0.60 if k < 50 else 0.30 if k < 65 else 0.05)
    else:
        return (1.0 if k > 80 else 0.80 if k > 65 else
                0.60 if k > 50 else 0.30 if k > 35 else 0.05)


def _persistence_score(symbol: str, direction: str, raw: float) -> float:
    key  = f"{symbol}:{direction}"
    hist = _get_history(key)
    hist.append(raw)
    if len(hist) < 2:
        return 0.50
    recent = list(hist)[-3:]
    consec = sum(1 for v in recent if v >= 50.0)
    if consec >= 3: return 1.0
    if consec >= 2: return 0.75
    if consec >= 1: return 0.55
    return 0.25


# ── Master signal function ─────────────────────────────────────────────────────

def compute_signal(ind: Dict, regime: Regime, symbol: str = "UNKNOWN",
                   candles: List[Dict] = None) -> Dict:
    """
    Clean v4.0 signal engine:
    - Uses adaptive per-regime weights
    - Regime reduces confidence but NEVER blocks signals outright
    - Session quality adjusts confidence
    - Divergence adds/removes confidence
    - RANGING/LOW_VOL get lower multiplier, not zero
    """
    best_breakdown: Dict = {}
    weights = adaptive_weights.get_weights(regime.value)

    for direction in ("BUY", "SELL"):
        trend_s  = _score_trend(ind, direction)
        mom_s    = _score_momentum(ind, direction)
        vol_s    = _score_volume(ind)
        struct_s = _score_structure(ind, direction)
        volat_s  = _score_volatility(ind, regime)
        stoch_s  = _score_stoch(ind, direction)

        raw = (
            trend_s  * weights.get("trend",      0.28) +
            mom_s    * weights.get("momentum",    0.22) +
            vol_s    * weights.get("volume",      0.12) +
            struct_s * weights.get("structure",   0.15) +
            volat_s  * weights.get("volatility",  0.10) +
            stoch_s  * weights.get("stoch",       0.08) +
            0.05
        ) * 100

        persist_s = _persistence_score(symbol, direction, raw)
        quality   = round(min(raw * 0.90 + persist_s * 100 * 0.10, 99.0), 1)

        best_breakdown[direction] = {
            "trend":       round(trend_s  * 100, 1),
            "momentum":    round(mom_s    * 100, 1),
            "volume":      round(vol_s    * 100, 1),
            "structure":   round(struct_s * 100, 1),
            "volatility":  round(volat_s  * 100, 1),
            "stoch":       round(stoch_s  * 100, 1),
            "persistence": round(persist_s * 100, 1),
            "raw":         round(raw, 1),
            "quality":     quality,
        }

    buy_qual  = best_breakdown["BUY"]["quality"]
    sell_qual = best_breakdown["SELL"]["quality"]

    # Regime multiplier — reduces but never eliminates
    regime_mult = {
        Regime.TRENDING: 1.00,
        Regime.RANGING:  0.82,   # reduce confidence in ranging, don't skip
        Regime.VOLATILE: 0.78,
        Regime.LOW_VOL:  0.70,
    }.get(regime, 0.82)

    buy_final  = round(buy_qual  * regime_mult, 1)
    sell_final = round(sell_qual * regime_mult, 1)

    # Session modifier
    try:
        session  = get_session()
        sess_mod = session.confidence_modifier
    except Exception:
        session  = type('S', (), {'name': '—', 'quality': 70,
                                   'confidence_modifier': 0})()
        sess_mod = 0.0

    buy_final  = round(min(buy_final  + sess_mod, 99.0), 1)
    sell_final = round(min(sell_final + sess_mod, 99.0), 1)

    # Divergence
    div_result = None
    div_adj    = 0.0
    if candles and len(candles) >= 40:
        try:
            div_result = detect_divergence(candles)
            div_adj    = div_result.confidence_adjustment
        except Exception:
            pass

    # Found and fixed by patch v22 — `threshold` was used below on lines that
    # run BEFORE it was ever assigned. Any time the RSI/Stoch exhaustion guard
    # actually fired (real market extremes — RSI>80 or <20), this crashed with
    # UnboundLocalError. Moved the assignment up so the guard can use it.
    threshold  = getattr(config.trading, "min_confidence", 62)
    watch_line = threshold * 0.82

    # --- PATCH v4.1: RSI & STOCHASTIC EXHAUSTION GUARD ---
    rsi_val = ind.get("rsi", 50.0)
    stoch_k = ind.get("stoch_k", 50.0)

    # Hard-block shorting extreme oversold bottoms
    if sell_final >= buy_final and (rsi_val < 20.0 or stoch_k < 10.0):
        log.signals.warning(f"[{symbol}] SELL signal suppressed due to extreme oversold exhaustion (RSI: {rsi_val:.1f}, StochK: {stoch_k:.1f})")
        sell_final = min(sell_final, threshold - 1.0)

    # Hard-block buying extreme overbought tops
    elif buy_final > sell_final and (rsi_val > 80.0 or stoch_k > 90.0):
        log.signals.warning(f"[{symbol}] BUY signal suppressed due to extreme overbought exhaustion (RSI: {rsi_val:.1f}, StochK: {stoch_k:.1f})")
        buy_final = min(buy_final, threshold - 1.0)
    # ----------------------------------------------------
    best_score = max(buy_final, sell_final)

    if buy_final >= sell_final and buy_final >= threshold:
        sig, quality = Signal.BUY, buy_final
        if div_result:
            if div_result.has_bullish_divergence:
                quality = round(min(quality + div_adj, 99.0), 1)
            elif div_result.has_bearish_divergence:
                quality = round(max(quality - div_adj * 0.5, 0.0), 1)
    elif sell_final > buy_final and sell_final >= threshold:
        sig, quality = Signal.SELL, sell_final
        if div_result:
            if div_result.has_bearish_divergence:
                quality = round(min(quality + div_adj, 99.0), 1)
            elif div_result.has_bullish_divergence:
                quality = round(max(quality - div_adj * 0.5, 0.0), 1)
    elif best_score >= watch_line:
        sig, quality = Signal.WATCH, best_score
    else:
        sig, quality = Signal.HOLD, best_score

    result = {
        "signal":      sig,
        "confidence":  quality,
        "buy_score":   buy_final,
        "sell_score":  sell_final,
        "regime":      regime,
        "breakdown":   best_breakdown,
        "regime_mult": regime_mult,
        "session":     {
            "name":     session.name,
            "quality":  session.quality,
            "modifier": sess_mod,
        },
        "divergence": {
            "bullish": div_result.has_bullish_divergence if div_result else False,
            "bearish": div_result.has_bearish_divergence if div_result else False,
            "desc":    div_result.description if div_result else "",
        } if div_result else None,
        "weights_used": weights,
    }

    log.signals.info(
        f"[{symbol}] {sig.value} | conf={quality}% | "
        f"regime={regime.value}(x{regime_mult}) | "
        f"session={session.name}({sess_mod:+.0f}) | "
        f"buy={buy_final} sell={sell_final} | "
        f"rsi={ind.get('rsi',0):.1f} adx={ind.get('adx',0):.1f} "
        f"vol={ind.get('vol_ratio',0):.2f}"
    )
    return result
