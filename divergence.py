"""
GeeTools Trader v4.0 — RSI & MACD Divergence Detection
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Upgrade #5: Divergence detection

What divergence means in plain terms:
  BULLISH DIVERGENCE: Price makes a lower low, but RSI makes a higher low.
  Translation — price dropped but the selling pressure WEAKENED. That's a
  strong signal that the downtrend is losing steam and a reversal upward
  is likely. One of the most reliable signals in technical analysis.

  BEARISH DIVERGENCE: Price makes a higher high, but RSI makes a lower high.
  Translation — price rose but buying pressure WEAKENED. Uptrend is fading.

We detect both RSI divergence and MACD divergence for extra confirmation.
When divergence aligns with the signal direction, it adds a significant
confidence boost. When it contradicts, it reduces confidence.
"""

from dataclasses import dataclass, field
from typing import List, Dict, Optional, Tuple


@dataclass
class DivergenceResult:
    has_bullish_divergence: bool = False
    has_bearish_divergence: bool = False
    rsi_divergence: str = "none"    # "bullish", "bearish", "none"
    macd_divergence: str = "none"
    strength: float = 0.0           # 0-100 how strong the divergence is
    description: str = ""
    confidence_adjustment: float = 0.0  # positive=boost, negative=penalty


def _find_recent_pivots(values: List[float], lookback: int = 5,
                         count: int = 3) -> Tuple[List[int], List[int]]:
    """
    Find the most recent swing highs and lows in a value series.
    Returns (high_indices, low_indices).
    """
    n     = len(values)
    highs = []
    lows  = []

    for i in range(lookback, n - lookback):
        window = values[i - lookback: i + lookback + 1]
        if values[i] == max(window):
            highs.append(i)
        if values[i] == min(window):
            lows.append(i)

    return highs[-count:], lows[-count:]


def detect_divergence(candles: List[Dict]) -> DivergenceResult:
    """
    Analyze recent candles for RSI and MACD divergence.
    Needs at least 40 candles for meaningful divergence detection.
    """
    result = DivergenceResult()

    if len(candles) < 40:
        return result

    closes = [c["close"] for c in candles]

    # ── Compute RSI series ─────────────────────────────────────────────────
    period   = 14
    rsi_vals = []
    for i in range(period, len(closes)):
        window = closes[i - period: i + 1]
        gains  = [max(window[j] - window[j-1], 0) for j in range(1, len(window))]
        losses = [max(window[j-1] - window[j], 0) for j in range(1, len(window))]
        avg_g  = sum(gains)  / period
        avg_l  = sum(losses) / period
        rs     = avg_g / avg_l if avg_l != 0 else 100
        rsi_vals.append(100 - 100 / (1 + rs))

    if len(rsi_vals) < 20:
        return result

    # ── Compute MACD histogram series ─────────────────────────────────────
    def ema_series(vals, p):
        k   = 2 / (p + 1)
        out = [vals[0]]
        for v in vals[1:]:
            out.append(v * k + out[-1] * (1 - k))
        return out

    if len(closes) >= 35:
        ema12  = ema_series(closes, 12)
        ema26  = ema_series(closes, 26)
        macd_l = [f - s for f, s in zip(ema12[25:], ema26[25:])]
        sig_l  = ema_series(macd_l, 9)
        macd_hist = [m - s for m, s in zip(macd_l, sig_l)]
    else:
        macd_hist = []

    # ── RSI divergence: use recent 30 candles ─────────────────────────────
    recent_closes  = closes[-30:]
    recent_rsi     = rsi_vals[-30:]

    price_highs, price_lows   = _find_recent_pivots(recent_closes)
    rsi_highs, rsi_lows       = _find_recent_pivots(recent_rsi)

    rsi_div = "none"
    rsi_strength = 0.0

    # Bullish: price lower low, RSI higher low
    if len(price_lows) >= 2 and len(rsi_lows) >= 2:
        p1_low = recent_closes[price_lows[-2]]
        p2_low = recent_closes[price_lows[-1]]
        r1_low = recent_rsi[rsi_lows[-2]]
        r2_low = recent_rsi[rsi_lows[-1]]

        if p2_low < p1_low and r2_low > r1_low:
            rsi_div = "bullish"
            # Strength: how large the divergence gap is
            price_drop = (p1_low - p2_low) / p1_low * 100
            rsi_rise   = r2_low - r1_low
            rsi_strength = min(100, (price_drop * 10 + rsi_rise * 2))

    # Bearish: price higher high, RSI lower high
    if len(price_highs) >= 2 and len(rsi_highs) >= 2 and rsi_div == "none":
        p1_hi = recent_closes[price_highs[-2]]
        p2_hi = recent_closes[price_highs[-1]]
        r1_hi = recent_rsi[rsi_highs[-2]]
        r2_hi = recent_rsi[rsi_highs[-1]]

        if p2_hi > p1_hi and r2_hi < r1_hi:
            rsi_div = "bearish"
            price_rise = (p2_hi - p1_hi) / p1_hi * 100
            rsi_drop   = r1_hi - r2_hi
            rsi_strength = min(100, (price_rise * 10 + rsi_drop * 2))

    result.rsi_divergence = rsi_div

    # ── MACD divergence ───────────────────────────────────────────────────
    macd_div = "none"
    if len(macd_hist) >= 20:
        recent_macd = macd_hist[-20:]
        macd_h, macd_l = _find_recent_pivots(recent_macd)

        if len(macd_l) >= 2 and len(price_lows) >= 2:
            m1 = recent_macd[macd_l[-2]]
            m2 = recent_macd[macd_l[-1]]
            p_recent_closes = recent_closes
            p1 = p_recent_closes[price_lows[-2]] if price_lows[-2] < len(p_recent_closes) else 0
            p2 = p_recent_closes[price_lows[-1]] if price_lows[-1] < len(p_recent_closes) else 0
            if p2 < p1 and m2 > m1:
                macd_div = "bullish"

        if len(macd_h) >= 2 and len(price_highs) >= 2 and macd_div == "none":
            m1 = recent_macd[macd_h[-2]]
            m2 = recent_macd[macd_h[-1]]
            p1 = recent_closes[price_highs[-2]] if price_highs[-2] < len(recent_closes) else 0
            p2 = recent_closes[price_highs[-1]] if price_highs[-1] < len(recent_closes) else 0
            if p2 > p1 and m2 < m1:
                macd_div = "bearish"

    result.macd_divergence = macd_div

    # ── Build final result ─────────────────────────────────────────────────
    # Both RSI and MACD confirm same divergence = very strong signal
    if rsi_div == "bullish" and macd_div == "bullish":
        result.has_bullish_divergence = True
        result.strength = min(100, rsi_strength * 1.3)
        result.description = "Strong bullish divergence — RSI + MACD both confirm reversal upward"
        result.confidence_adjustment = +12.0

    elif rsi_div == "bearish" and macd_div == "bearish":
        result.has_bearish_divergence = True
        result.strength = min(100, rsi_strength * 1.3)
        result.description = "Strong bearish divergence — RSI + MACD both confirm reversal downward"
        result.confidence_adjustment = +12.0

    elif rsi_div == "bullish":
        result.has_bullish_divergence = True
        result.strength = rsi_strength
        result.description = "Bullish RSI divergence — price weakening sellers"
        result.confidence_adjustment = +7.0

    elif rsi_div == "bearish":
        result.has_bearish_divergence = True
        result.strength = rsi_strength
        result.description = "Bearish RSI divergence — price rise losing momentum"
        result.confidence_adjustment = +7.0

    elif macd_div == "bullish":
        result.has_bullish_divergence = True
        result.strength = 40.0
        result.description = "Mild bullish MACD divergence"
        result.confidence_adjustment = +4.0

    elif macd_div == "bearish":
        result.has_bearish_divergence = True
        result.strength = 40.0
        result.description = "Mild bearish MACD divergence"
        result.confidence_adjustment = +4.0

    return result
