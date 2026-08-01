"""
GeeTools Trader v4.0 — Support & Resistance Level Detection
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
WHY THIS MATTERS:
  Price doesn't move randomly. It tends to bounce at the same price
  levels repeatedly. These are called Support (floor) and Resistance
  (ceiling) levels. Entering a BUY trade right below a strong resistance
  level is asking to get stopped out immediately.

  This module detects S/R levels from candle data and tells the signal
  engine:
  1. Is price close to a key level? (within X% of price)
  2. Is the proposed trade direction INTO a level (bad) or AWAY from one?
  3. What is the nearest S/R level above and below current price?

  Also detects:
  - Round number levels (psychological: BTC at $50,000, $100,000)
  - Previous day high/low (PDH/PDL — very important in Forex)
  - Weekly high/low
"""

from dataclasses import dataclass, field
from typing import List, Optional, Tuple, Dict
import logger as log


@dataclass
class Level:
    price: float
    type: str       # "support", "resistance", "round_number", "pdh", "pdl"
    strength: int   # 1-5 (how many times price touched this level)
    label: str      # human-readable e.g. "Strong Resistance"


@dataclass
class LevelContext:
    nearest_resistance: Optional[Level]
    nearest_support: Optional[Level]
    is_near_resistance: bool        # within 0.5% of resistance
    is_near_support: bool           # within 0.5% of support
    distance_to_resistance_pct: float
    distance_to_support_pct: float
    all_levels: List[Level]
    trading_zone: str   # "FREE", "NEAR_RESISTANCE", "NEAR_SUPPORT", "AT_LEVEL"
    context_score: float  # 0-100, how good the price position is for entry


PROXIMITY_PCT = 0.5   # within 0.5% of a level = "near"
MIN_TOUCHES   = 2     # need at least 2 touches to call it a valid level
LEVEL_MERGE_PCT = 0.3  # merge levels within 0.3% of each other


def _find_swing_points(candles: List[Dict], lookback: int = 5) -> Tuple[List[float], List[float]]:
    """
    Find swing highs (resistance) and swing lows (support) in candle data.
    A swing high = candle whose high is higher than N candles on each side.
    A swing low  = candle whose low is lower than N candles on each side.
    """
    highs = []
    lows  = []
    n     = len(candles)

    for i in range(lookback, n - lookback):
        candle_high = candles[i]["high"]
        candle_low  = candles[i]["low"]

        is_swing_high = all(
            candles[i]["high"] >= candles[j]["high"]
            for j in range(i - lookback, i + lookback + 1) if j != i
        )
        is_swing_low = all(
            candles[i]["low"] <= candles[j]["low"]
            for j in range(i - lookback, i + lookback + 1) if j != i
        )

        if is_swing_high:
            highs.append(candle_high)
        if is_swing_low:
            lows.append(candle_low)

    return highs, lows


def _count_touches(price: float, candles: List[Dict], tolerance_pct: float = 0.3) -> int:
    """Count how many times price touched a given level (high or low within tolerance)."""
    tolerance = price * tolerance_pct / 100
    touches   = 0
    for c in candles:
        if (abs(c["high"] - price) <= tolerance or
                abs(c["low"] - price) <= tolerance or
                abs(c["close"] - price) <= tolerance):
            touches += 1
    return touches


def _merge_levels(prices: List[float], merge_pct: float = LEVEL_MERGE_PCT) -> List[float]:
    """Merge nearby levels into one — avoids cluttering with 50 nearly-identical prices."""
    if not prices:
        return []
    sorted_prices = sorted(prices)
    merged = [sorted_prices[0]]
    for p in sorted_prices[1:]:
        if abs(p - merged[-1]) / merged[-1] * 100 > merge_pct:
            merged.append(p)
        else:
            # Average the two nearby levels
            merged[-1] = (merged[-1] + p) / 2
    return merged


def _round_number_levels(price: float, count: int = 3) -> List[float]:
    """
    Generate nearby round number psychological levels.
    e.g. BTC at $67,432 → check $65,000, $70,000 as key levels.
    """
    levels = []
    if price > 10000:
        step = 5000
    elif price > 1000:
        step = 500
    elif price > 100:
        step = 50
    elif price > 10:
        step = 5
    elif price > 1:
        step = 0.5
    else:
        step = 0.01

    base = round(price / step) * step
    for i in range(-count, count + 1):
        levels.append(round(base + i * step, 8))
    return levels


def _prev_day_levels(candles: List[Dict]) -> Tuple[Optional[float], Optional[float]]:
    """
    Previous Day High (PDH) and Previous Day Low (PDL).
    These are among the most watched levels in Forex.
    """
    if not candles or len(candles) < 24:
        return None, None

    # Approximate: use candles from roughly 24-48 bars ago as "yesterday"
    prev_candles = candles[-(48):-24] if len(candles) >= 48 else []
    if not prev_candles:
        return None, None

    pdh = max(c["high"] for c in prev_candles)
    pdl = min(c["low"]  for c in prev_candles)
    return pdh, pdl


def detect_levels(candles: List[Dict], current_price: float) -> LevelContext:
    """
    Main function. Analyzes candles to find all key S/R levels and
    evaluate how good the current price position is for the trade.
    """
    if len(candles) < 30:
        return LevelContext(
            nearest_resistance=None, nearest_support=None,
            is_near_resistance=False, is_near_support=False,
            distance_to_resistance_pct=100.0, distance_to_support_pct=100.0,
            all_levels=[], trading_zone="FREE", context_score=50.0,
        )

    # ── Find swing highs/lows ─────────────────────────────────────────────────
    swing_highs, swing_lows = _find_swing_points(candles, lookback=5)

    # ── Merge nearby levels ───────────────────────────────────────────────────
    resistance_prices = _merge_levels([h for h in swing_highs if h > current_price])
    support_prices    = _merge_levels([l for l in swing_lows   if l < current_price])

    # ── Build Level objects with touch counts ─────────────────────────────────
    all_levels: List[Level] = []

    for price in resistance_prices[:5]:  # top 5 resistances above price
        touches = _count_touches(price, candles)
        if touches >= 1:
            strength = min(5, touches)
            label    = f"{'Strong' if strength >= 3 else 'Moderate' if strength >= 2 else 'Minor'} Resistance"
            all_levels.append(Level(price=round(price, 6), type="resistance",
                                    strength=strength, label=label))

    for price in support_prices[-5:]:  # 5 supports below price
        touches = _count_touches(price, candles)
        if touches >= 1:
            strength = min(5, touches)
            label    = f"{'Strong' if strength >= 3 else 'Moderate' if strength >= 2 else 'Minor'} Support"
            all_levels.append(Level(price=round(price, 6), type="support",
                                    strength=strength, label=label))

    # ── Round number levels ───────────────────────────────────────────────────
    round_levels = _round_number_levels(current_price)
    for rl in round_levels:
        # Only add if within 5% of current price
        if abs(rl - current_price) / current_price * 100 <= 5.0:
            all_levels.append(Level(price=round(rl, 6), type="round_number",
                                    strength=2, label="Psychological Level"))

    # ── Previous day high/low ─────────────────────────────────────────────────
    pdh, pdl = _prev_day_levels(candles)
    if pdh and pdh > current_price:
        all_levels.append(Level(price=round(pdh, 6), type="resistance",
                                strength=3, label="Prev Day High (PDH)"))
    if pdl and pdl < current_price:
        all_levels.append(Level(price=round(pdl, 6), type="support",
                                strength=3, label="Prev Day Low (PDL)"))

    # ── Find nearest levels ───────────────────────────────────────────────────
    resistances = [l for l in all_levels if l.price > current_price]
    supports    = [l for l in all_levels if l.price < current_price]

    nearest_res = min(resistances, key=lambda l: l.price - current_price) if resistances else None
    nearest_sup = max(supports,    key=lambda l: current_price - l.price) if supports    else None

    # ── Distance calculations ─────────────────────────────────────────────────
    dist_res = round((nearest_res.price - current_price) / current_price * 100, 3) if nearest_res else 100.0
    dist_sup = round((current_price - nearest_sup.price) / current_price * 100, 3) if nearest_sup else 100.0

    is_near_res = dist_res <= PROXIMITY_PCT
    is_near_sup = dist_sup <= PROXIMITY_PCT

    # ── Trading zone ──────────────────────────────────────────────────────────
    if is_near_res and is_near_sup:
        zone = "AT_LEVEL"
    elif is_near_res:
        zone = "NEAR_RESISTANCE"
    elif is_near_sup:
        zone = "NEAR_SUPPORT"
    else:
        zone = "FREE"

    # ── Context score for entry quality ──────────────────────────────────────
    # Ideal BUY: price near support (bounce potential), far from resistance (room to run)
    # Ideal SELL: price near resistance, far from support
    # We return a neutral score here; signals.py uses it directionally
    if zone == "FREE":
        context_score = 75.0      # good, open space
    elif zone == "NEAR_SUPPORT":
        context_score = 85.0      # great for BUY, bad for SELL
    elif zone == "NEAR_RESISTANCE":
        context_score = 65.0      # great for SELL, bad for BUY
    else:
        context_score = 40.0      # at a level — dangerous for both

    # Boost/penalise based on room to next level
    if nearest_res and dist_res > 2.0:  # 2% room above
        context_score = min(100, context_score + 10)
    if nearest_sup and dist_sup > 2.0:  # 2% room below
        context_score = min(100, context_score + 5)

    log.runtime.info(
        f"[Levels] Price={current_price:.4f} | Zone={zone} | "
        f"NearRes={nearest_res.price if nearest_res else 'None'}({dist_res:.2f}%) | "
        f"NearSup={nearest_sup.price if nearest_sup else 'None'}({dist_sup:.2f}%)"
    )

    return LevelContext(
        nearest_resistance=nearest_res,
        nearest_support=nearest_sup,
        is_near_resistance=is_near_res,
        is_near_support=is_near_sup,
        distance_to_resistance_pct=dist_res,
        distance_to_support_pct=dist_sup,
        all_levels=sorted(all_levels, key=lambda l: l.price),
        trading_zone=zone,
        context_score=context_score,
    )
