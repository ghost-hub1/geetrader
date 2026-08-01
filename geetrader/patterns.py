from volume_guard import apply_volume_weighted_pattern_score, is_valid_reversal_pattern
"""
GeeTools Trader v3.0 — Candlestick Pattern Recognition
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
WHY THIS MATTERS:
  Candlestick patterns are visual footprints of market psychology.
  A "bullish engulfing" pattern — where a big green candle completely
  swallows the previous red candle — is one of the most reliable
  reversal signals in all of trading. It means buyers stepped in hard.

  We detect:
  BULLISH patterns (support BUY signals):
    - Bullish Engulfing     → reversal from downtrend, very reliable
    - Hammer                → long lower wick, rejection of lower prices
    - Morning Star          → 3-candle reversal pattern
    - Bullish Marubozu      → strong pure buying candle
    - Piercing Line         → partial engulfing, moderate strength

  BEARISH patterns (support SELL signals):
    - Bearish Engulfing     → reversal from uptrend, very reliable
    - Shooting Star         → long upper wick, rejection of higher prices
    - Evening Star          → 3-candle bearish reversal
    - Bearish Marubozu      → strong pure selling candle
    - Dark Cloud Cover      → partial bearish engulfing

  NEUTRAL/INDECISION:
    - Doji                  → market undecided, signals often fail
    - Spinning Top          → weak directional bias
"""

from dataclasses import dataclass, field
from typing import List, Dict, Optional


@dataclass
class PatternResult:
    name: str
    direction: str      # "BULLISH", "BEARISH", "NEUTRAL"
    strength: int       # 1-3 (1=weak, 2=moderate, 3=strong)
    description: str    # plain English what this means


@dataclass
class PatternContext:
    bullish_patterns: List[PatternResult]
    bearish_patterns: List[PatternResult]
    neutral_patterns: List[PatternResult]
    net_bias: str           # "BULLISH", "BEARISH", "NEUTRAL"
    pattern_score: float    # contribution to trade quality 0-100
    strongest_pattern: Optional[PatternResult]


def _body(c: Dict) -> float:
    return abs(c["close"] - c["open"])

def _range(c: Dict) -> float:
    return c["high"] - c["low"]

def _upper_wick(c: Dict) -> float:
    return c["high"] - max(c["open"], c["close"])

def _lower_wick(c: Dict) -> float:
    return min(c["open"], c["close"]) - c["low"]

def _is_bullish(c: Dict) -> bool:
    return c["close"] > c["open"]

def _is_bearish(c: Dict) -> bool:
    return c["close"] < c["open"]

def _is_doji(c: Dict) -> bool:
    return _body(c) <= _range(c) * 0.1

def _avg_body(candles: List[Dict]) -> float:
    if not candles:
        return 0
    return sum(_body(c) for c in candles) / len(candles)


def detect_patterns(candles: List[Dict]) -> PatternContext:
    """
    Analyze the most recent candles and return detected patterns.
    """
    if len(candles) < 4:
        return PatternContext(
            bullish_patterns=[], bearish_patterns=[], neutral_patterns=[],
            net_bias="NEUTRAL", pattern_score=50.0, strongest_pattern=None,
        )

    c0 = candles[-1]   # current (most recent)
    c1 = candles[-2]   # one before
    c2 = candles[-3]   # two before
    c3 = candles[-4]   # three before

    avg_body_size = _avg_body(candles[-10:]) or 1.0

    bullish = []
    bearish = []
    neutral = []

    # ── DOJI ─────────────────────────────────────────────────────────────────
    if _is_doji(c0):
        neutral.append(PatternResult(
            name="Doji",
            direction="NEUTRAL",
            strength=1,
            description="Market is undecided. Wait for next candle to confirm direction before entering.",
        ))

    # ── BULLISH ENGULFING ─────────────────────────────────────────────────────
    if (_is_bullish(c0) and _is_bearish(c1) and
            c0["open"] <= c1["close"] and
            c0["close"] >= c1["open"] and
            _body(c0) > _body(c1)):
        bullish.append(PatternResult(
            name="Bullish Engulfing",
            direction="BULLISH",
            strength=3,
            description="Strong buyers overpowered sellers completely. High probability reversal signal — buyers are in control.",
        ))

    # ── BEARISH ENGULFING ─────────────────────────────────────────────────────
    if (_is_bearish(c0) and _is_bullish(c1) and
            c0["open"] >= c1["close"] and
            c0["close"] <= c1["open"] and
            _body(c0) > _body(c1)):
        bearish.append(PatternResult(
            name="Bearish Engulfing",
            direction="BEARISH",
            strength=3,
            description="Strong sellers overpowered buyers completely. High probability reversal signal — sellers are in control.",
        ))

    # ── HAMMER (bullish) ─────────────────────────────────────────────────────
    if (_is_bullish(c0) and
            _lower_wick(c0) >= _body(c0) * 2.0 and
            _upper_wick(c0) <= _body(c0) * 0.5 and
            _body(c0) >= avg_body_size * 0.3):
        bullish.append(PatternResult(
            name="Hammer",
            direction="BULLISH",
            strength=2,
            description="Price dipped low but buyers rejected it and pushed back up. Sellers tried and failed — good reversal sign.",
        ))

    # ── SHOOTING STAR (bearish) ───────────────────────────────────────────────
    if (_is_bearish(c0) and
            _upper_wick(c0) >= _body(c0) * 2.0 and
            _lower_wick(c0) <= _body(c0) * 0.5 and
            _body(c0) >= avg_body_size * 0.3):
        bearish.append(PatternResult(
            name="Shooting Star",
            direction="BEARISH",
            strength=2,
            description="Price spiked high but got rejected hard. Buyers tried but sellers won — reversal signal downward.",
        ))

    # ── BULLISH MARUBOZU ─────────────────────────────────────────────────────
    if (_is_bullish(c0) and
            _lower_wick(c0) <= _body(c0) * 0.05 and
            _upper_wick(c0) <= _body(c0) * 0.05 and
            _body(c0) >= avg_body_size * 1.5):
        bullish.append(PatternResult(
            name="Bullish Marubozu",
            direction="BULLISH",
            strength=3,
            description="Powerful pure buy candle with no wicks. Buyers controlled the entire move from open to close. Very strong momentum.",
        ))

    # ── BEARISH MARUBOZU ─────────────────────────────────────────────────────
    if (_is_bearish(c0) and
            _upper_wick(c0) <= _body(c0) * 0.05 and
            _lower_wick(c0) <= _body(c0) * 0.05 and
            _body(c0) >= avg_body_size * 1.5):
        bearish.append(PatternResult(
            name="Bearish Marubozu",
            direction="BEARISH",
            strength=3,
            description="Powerful pure sell candle. Sellers controlled the entire move. Very strong downward momentum.",
        ))

    # ── MORNING STAR (bullish 3-candle) ─────────────────────────────────────
    if (len(candles) >= 3 and
            _is_bearish(c2) and _body(c2) >= avg_body_size and
            _body(c1) <= avg_body_size * 0.4 and
            _is_bullish(c0) and _body(c0) >= avg_body_size and
            c0["close"] > (c2["open"] + c2["close"]) / 2):
        bullish.append(PatternResult(
            name="Morning Star",
            direction="BULLISH",
            strength=3,
            description="Three-candle reversal: big drop, small indecision candle, strong recovery. Classic bottom reversal pattern.",
        ))

    # ── EVENING STAR (bearish 3-candle) ─────────────────────────────────────
    if (len(candles) >= 3 and
            _is_bullish(c2) and _body(c2) >= avg_body_size and
            _body(c1) <= avg_body_size * 0.4 and
            _is_bearish(c0) and _body(c0) >= avg_body_size and
            c0["close"] < (c2["open"] + c2["close"]) / 2):
        bearish.append(PatternResult(
            name="Evening Star",
            direction="BEARISH",
            strength=3,
            description="Three-candle reversal: big rise, small indecision candle, strong drop. Classic top reversal pattern.",
        ))

    # ── PIERCING LINE (moderate bullish) ─────────────────────────────────────
    if (_is_bearish(c1) and _is_bullish(c0) and
            c0["open"] < c1["low"] and
            c0["close"] > (c1["open"] + c1["close"]) / 2 and
            c0["close"] < c1["open"]):
        bullish.append(PatternResult(
            name="Piercing Line",
            direction="BULLISH",
            strength=2,
            description="Buyers pushed price above the midpoint of yesterday's drop. Moderate reversal signal — watch for confirmation.",
        ))

    # ── DARK CLOUD COVER (moderate bearish) ──────────────────────────────────
    if (_is_bullish(c1) and _is_bearish(c0) and
            c0["open"] > c1["high"] and
            c0["close"] < (c1["open"] + c1["close"]) / 2 and
            c0["close"] > c1["open"]):
        bearish.append(PatternResult(
            name="Dark Cloud Cover",
            direction="BEARISH",
            strength=2,
            description="Sellers pushed price below the midpoint of yesterday's rise. Moderate reversal signal — watch for confirmation.",
        ))

    # ── SPINNING TOP ─────────────────────────────────────────────────────────
    if (not _is_doji(c0) and
            _body(c0) <= avg_body_size * 0.5 and
            _upper_wick(c0) >= _body(c0) and
            _lower_wick(c0) >= _body(c0)):
        neutral.append(PatternResult(
            name="Spinning Top",
            direction="NEUTRAL",
            strength=1,
            description="Both buyers and sellers fought but neither won. Market indecision — avoid entering until clearer direction forms.",
        ))

    # ── Net bias and score ────────────────────────────────────────────────────
    bull_score = sum(p.strength for p in bullish)
    bear_score = sum(p.strength for p in bearish)

    if bull_score > bear_score:
        net_bias = "BULLISH"
        pattern_score = min(100, 50 + bull_score * 15)
    elif bear_score > bull_score:
        net_bias = "BEARISH"
        pattern_score = min(100, 50 + bear_score * 15)
    elif neutral:
        net_bias = "NEUTRAL"
        pattern_score = 35.0   # indecision penalizes score
    else:
        net_bias = "NEUTRAL"
        pattern_score = 50.0   # no pattern detected = neutral

    # Strongest pattern by strength
    all_directional = bullish + bearish
    strongest = max(all_directional, key=lambda p: p.strength) if all_directional else None

    return PatternContext(
        bullish_patterns=bullish,
        bearish_patterns=bearish,
        neutral_patterns=neutral,
        net_bias=net_bias,
        pattern_score=pattern_score,
        strongest_pattern=strongest,
    )


# --- SCALPING PATCH: PINBAR REJECTION DETECTORS ---
def is_bullish_pinbar(df, idx=-1, min_wick_ratio=0.60):
    if df is None or len(df) < abs(idx):
        return False
    candle = df.iloc[idx]
    total_range = candle['high'] - candle['low']
    if total_range == 0:
        return False
    lower_wick = min(candle['open'], candle['close']) - candle['low']
    body_size = abs(candle['close'] - candle['open'])
    return (lower_wick / total_range) >= min_wick_ratio and (body_size / total_range) <= 0.35

def is_bearish_pinbar(df, idx=-1, min_wick_ratio=0.60):
    if df is None or len(df) < abs(idx):
        return False
    candle = df.iloc[idx]
    total_range = candle['high'] - candle['low']
    if total_range == 0:
        return False
    upper_wick = candle['high'] - max(candle['open'], candle['close'])
    body_size = abs(candle['close'] - candle['open'])
    return (upper_wick / total_range) >= min_wick_ratio and (body_size / total_range) <= 0.35
