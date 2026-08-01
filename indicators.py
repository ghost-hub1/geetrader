"""
GeeTools Trader v4.0 — Indicators
EMA, RSI, ATR, ADX, MACD, Bollinger, VWAP, StochRSI, Momentum
"""
from typing import List, Dict, Optional
import config


def ema(values: List[float], period: int) -> List[float]:
    k = 2 / (period + 1)
    result = [values[0]]
    for v in values[1:]:
        result.append(v * k + result[-1] * (1 - k))
    return result


def sma(values: List[float], period: int) -> List[float]:
    result = []
    for i in range(len(values)):
        if i < period - 1:
            result.append(sum(values[:i+1]) / (i+1))
        else:
            result.append(sum(values[i-period+1:i+1]) / period)
    return result


def rsi(closes: List[float], period: int = 14) -> float:
    if len(closes) < period + 1:
        return 50.0
    gains, losses = [], []
    for i in range(1, len(closes)):
        diff = closes[i] - closes[i-1]
        gains.append(max(diff, 0))
        losses.append(max(-diff, 0))
    ag = sum(gains[-period:]) / period
    al = sum(losses[-period:]) / period
    if al == 0:
        return 100.0
    return round(100 - (100 / (1 + ag / al)), 2)


def atr(candles: List[Dict], period: int = 14) -> float:
    if len(candles) < 2:
        return 0.0
    trs = []
    for i in range(1, len(candles)):
        h = candles[i]["high"]
        l = candles[i]["low"]
        pc = candles[i-1]["close"]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    if not trs:
        return 0.0
    period = min(period, len(trs))
    # Wilder smoothing
    atr_val = sum(trs[:period]) / period
    for tr in trs[period:]:
        atr_val = (atr_val * (period - 1) + tr) / period
    return round(atr_val, 2)


def adx(candles: List[Dict], period: int = 14) -> Dict:
    if len(candles) < period + 2:
        return {"adx": 0.0, "di_plus": 0.0, "di_minus": 0.0}
    dm_plus, dm_minus, trs = [], [], []
    for i in range(1, len(candles)):
        h, l, pc = candles[i]["high"], candles[i]["low"], candles[i-1]["close"]
        ph, pl   = candles[i-1]["high"], candles[i-1]["low"]
        up   = h - ph
        down = pl - l
        dm_plus.append(max(up, 0)   if up > down  else 0)
        dm_minus.append(max(down, 0) if down > up else 0)
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))

    def wilder(vals, p):
        w = sum(vals[:p]) / p
        for v in vals[p:]:
            w = (w * (p-1) + v) / p
        return w

    atr_w   = wilder(trs, period)
    dip_w   = wilder(dm_plus,  period)
    dim_w   = wilder(dm_minus, period)
    if atr_w == 0:
        return {"adx": 0.0, "di_plus": 0.0, "di_minus": 0.0}
    di_plus  = 100 * dip_w / atr_w
    di_minus = 100 * dim_w / atr_w
    dx = 100 * abs(di_plus - di_minus) / (di_plus + di_minus + 1e-9)
    return {"adx": round(dx, 2), "di_plus": round(di_plus, 2), "di_minus": round(di_minus, 2)}


def macd(closes: List[float], fast=12, slow=26, signal_p=9) -> Dict:
    if len(closes) < slow + signal_p:
        return {"macd": 0.0, "signal": 0.0, "histogram": 0.0, "histogram_prev": 0.0}
    ema_fast   = ema(closes, fast)
    ema_slow   = ema(closes, slow)
    macd_line  = [f - s for f, s in zip(ema_fast, ema_slow)]
    signal_line = ema(macd_line, signal_p)
    hist       = macd_line[-1] - signal_line[-1]
    # Previous tick's histogram (added by patch v5) — needed to detect
    # whether the histogram is worsening, not just negative/positive.
    # Derived from the same EMA arrays already computed above, no new
    # state tracking needed.
    hist_prev  = (macd_line[-2] - signal_line[-2]) if len(macd_line) > 1 else hist
    return {
        "macd":           round(macd_line[-1], 2),
        "signal":         round(signal_line[-1], 2),
        "histogram":      round(hist, 2),
        "histogram_prev": round(hist_prev, 2),
    }


def bollinger(closes: List[float], period=20, std_mult=2.0) -> Dict:
    if len(closes) < period:
        mid = closes[-1]
        return {"upper": mid, "mid": mid, "lower": mid, "width": 0.0}
    window = closes[-period:]
    mid    = sum(window) / period
    var    = sum((x - mid)**2 for x in window) / period
    std    = var ** 0.5
    return {
        "upper": round(mid + std_mult * std, 2),
        "mid":   round(mid, 2),
        "lower": round(mid - std_mult * std, 2),
        "width": round((std_mult * 2 * std) / mid * 100, 2),
    }


def vwap(candles: List[Dict]) -> float:
    cum_pv = sum(((c["high"]+c["low"]+c["close"])/3) * c["volume"] for c in candles)
    cum_v  = sum(c["volume"] for c in candles)
    return round(cum_pv / cum_v, 2) if cum_v else 0.0


def stoch_rsi(closes: List[float], period=14) -> Dict:
    if len(closes) < period * 2:
        return {"k": 50.0, "d": 50.0}
    rsi_vals = []
    for i in range(period, len(closes)+1):
        rsi_vals.append(rsi(closes[:i], period))
    if len(rsi_vals) < period:
        return {"k": 50.0, "d": 50.0}
    window  = rsi_vals[-period:]
    low_r   = min(window)
    high_r  = max(window)
    k = (rsi_vals[-1] - low_r) / (high_r - low_r + 1e-9) * 100
    d = sum(window[-3:]) / 3
    return {"k": round(k, 2), "d": round(d, 2)}


def momentum(closes: List[float], period=10) -> float:
    if len(closes) < period + 1:
        return 0.0
    return round((closes[-1] / closes[-period-1] - 1) * 100, 4)


def avg_volume(candles: List[Dict], period=20) -> float:
    vols = [c["volume"] for c in candles[-period:]]
    return sum(vols) / len(vols) if vols else 0.0


def compute_all(candles: List[Dict]) -> Dict:
    """Compute every indicator and return as one dict."""
    closes  = [c["close"] for c in candles]
    cfg     = config.indicators

    ema_f   = ema(closes, cfg.ema_fast)
    ema_s   = ema(closes, cfg.ema_slow)
    vwap_v  = vwap(candles)
    adx_v   = adx(candles, cfg.adx_period)
    macd_v  = macd(closes, cfg.macd_fast, cfg.macd_slow, cfg.macd_signal)
    bb      = bollinger(closes, cfg.bb_period, cfg.bb_std)
    srsi    = stoch_rsi(closes, cfg.stoch_rsi_period)
    atr_v   = atr(candles, cfg.atr_period)
    rsi_v   = rsi(closes, cfg.rsi_period)
    mom     = momentum(closes, 10)
    avg_vol = avg_volume(candles, 20)
    cur_vol = candles[-1]["volume"]

    return {
        "ema_fast":    round(ema_f[-1], 2),
        "ema_slow":    round(ema_s[-1], 2),
        "ema_cross":   ema_f[-1] - ema_s[-1],          # positive = bullish
        "ema_cross_prev": ema_f[-2] - ema_s[-2],
        "rsi":         rsi_v,
        "atr":         atr_v,
        "adx":         adx_v["adx"],
        "di_plus":     adx_v["di_plus"],
        "di_minus":    adx_v["di_minus"],
        "macd":        macd_v["macd"],
        "macd_signal": macd_v["signal"],
        "macd_hist":   macd_v["histogram"],
        "macd_hist_prev": macd_v.get("histogram_prev", macd_v["histogram"]),  # added by patch v5
        "bb_upper":    bb["upper"],
        "bb_mid":      bb["mid"],
        "bb_lower":    bb["lower"],
        "bb_width":    bb["width"],
        "stoch_k":     srsi["k"],
        "stoch_d":     srsi["d"],
        "vwap":        vwap_v,
        "price_vs_vwap": round(closes[-1] - vwap_v, 2),
        "close":       round(closes[-1], 6),
        "momentum":    mom,
        "volume":      round(cur_vol, 2),
        "avg_volume":  round(avg_vol, 2),
        "vol_ratio":   round(cur_vol / avg_vol, 3) if avg_vol else 0,
    }
