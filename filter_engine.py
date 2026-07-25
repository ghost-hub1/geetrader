from volume_guard import apply_volume_weighted_pattern_score, is_valid_reversal_pattern
"""
GeeTools Trader v3.0 — Smart Filter Engine
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
The old approach: every filter is a hard binary block.
Signal says BUY → MTF block → trade dies. End of story.

The problem with that:
  Five independent hard blocks stacked in series means the combined
  pass rate is roughly: 0.7 × 0.7 × 0.8 × 0.7 × 0.9 = ~24%.
  So 76% of valid signals get killed before a trade ever opens.
  That's why the bot sat idle for days.

The new approach — weighted scoring:
  Each filter contributes a score (0-100) instead of a yes/no.
  The scores combine into a GATE SCORE.
  Only two things are truly hard-blocked (non-negotiable):
    1. NEWS: Never trade during a high-impact event — too dangerous
    2. CORRELATION: Never double up on correlated pairs — doubles risk
  Everything else is weighted. A weak MTF reading doesn't kill the
  trade — it lowers the gate score. If the signal is strong enough
  to compensate, the trade still fires.

  Additionally, filters scale with signal confidence:
    High confidence signal (85%+) → filters relax slightly
    Low confidence signal (62-70%) → filters are strict
    This is the "smarter" behaviour that was promised.
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple
import logger as log


@dataclass
class FilterResult:
    name: str
    passed: bool
    score: float          # 0-100 contribution to gate score
    weight: float         # how much this filter matters
    reason: str
    hard_block: bool = False  # if True, ALWAYS blocks regardless of score


@dataclass
class GateDecision:
    approved: bool
    gate_score: float     # 0-100 combined weighted score
    threshold: float      # what was needed to pass
    filters: List[FilterResult]
    hard_blocked_by: Optional[str]
    summary: str          # one-line explanation


# ── Filter weights ─────────────────────────────────────────────────────────────
# These determine how much each filter contributes to the gate score.
# Weights must sum to 1.0 (excluding hard-block filters which are separate).
FILTER_WEIGHTS = {
    "mtf":      0.40,   # highest — timeframe alignment is most predictive
    "levels":   0.30,   # second — S/R position directly affects trade outcome
    "patterns": 0.20,   # third — candle pattern confirms or warns
    "news":     0.00,   # hard block — not weighted, always binary
    "corr":     0.00,   # hard block — not weighted, always binary
}

# Gate score threshold — above this the trade is approved
BASE_GATE_THRESHOLD = 52.0

# --- Entry-quality hard vetoes (added by patch v5) ----------------------
# These sit alongside news/correlation as non-negotiable rejects — a good
# score elsewhere can't compensate for a genuinely bad entry on any of these.
ADX_MIN_THRESHOLD        = 20.0  # below this, entry timeframe is flat chop
SR_EXTREME_PROXIMITY_PCT = 0.15   # matches evaluate_levels' existing 'very high risk' tier
SR_BREAKOUT_ADX_OVERRIDE = 30.0   # genuine breakout momentum can override the S/R veto

# How much to relax the gate when signal confidence is very high
# e.g. at 85% confidence the threshold drops by 8 points → needs 44 instead of 52
CONFIDENCE_RELAXATION = {
    85: 8,    # very strong signal → relax most
    78: 5,    # strong signal → relax moderately
    70: 2,    # decent signal → slight relax
    62: 0,    # minimum signal → no relaxation
}


def _confidence_relaxation(confidence: float) -> float:
    """How much to lower the gate threshold based on signal confidence."""
    for threshold, relaxation in sorted(CONFIDENCE_RELAXATION.items(), reverse=True):
        if confidence >= threshold:
            return relaxation
    return 0.0


# ── Individual filter evaluators ──────────────────────────────────────────────

def evaluate_news(cal_status) -> FilterResult:
    """
    News guard is ALWAYS a hard block during events.
    No amount of signal strength overrides an active news blackout.
    """
    if cal_status is None:
        return FilterResult("News Guard", True, 100, 0, "No calendar data — proceeding", False)

    if not cal_status.safe_to_trade:
        return FilterResult(
            name="News Guard",
            passed=False,
            score=0,
            weight=0,
            reason=cal_status.reason,
            hard_block=True,
        )
    return FilterResult("News Guard", True, 100, 0, cal_status.reason, False)


def evaluate_mtf(mtf_result) -> FilterResult:
    """
    MTF is weighted, not binary.
    A neutral 1H doesn't kill the trade — it lowers the gate score.
    A directly opposing 1H IS a hard block (too risky to fight).
    """
    if mtf_result is None:
        # No MTF data available — give neutral score, don't block
        return FilterResult("MTF", True, 55, FILTER_WEIGHTS["mtf"],
                           "No MTF data — neutral", False)

    score     = mtf_result.alignment_score
    bias_1h   = mtf_result.bias_1h
    direction = mtf_result.direction

    # Hard block: 1H DIRECTLY opposes entry direction
    hard_oppose = (
        (direction == "BUY"  and bias_1h == "BEARISH") or
        (direction == "SELL" and bias_1h == "BULLISH")
    )
    if hard_oppose:
        return FilterResult(
            name="MTF",
            passed=False,
            score=0,
            weight=FILTER_WEIGHTS["mtf"],
            reason=f"1H {bias_1h} directly opposes {direction} — hard block",
            hard_block=True,
        )

    # 1H is neutral or agrees — score based on alignment
    if score >= 70:
        gate_score = 90
        reason     = f"Strong alignment ({score:.0f}%) — 1H={bias_1h}"
    elif score >= 50:
        gate_score = 70
        reason     = f"Moderate alignment ({score:.0f}%) — 1H={bias_1h}"
    elif score >= 30:
        gate_score = 45
        reason     = f"Weak alignment ({score:.0f}%) — neutral 1H, proceeding with caution"
    else:
        gate_score = 20
        reason     = f"Poor alignment ({score:.0f}%) — low confidence in direction"

    return FilterResult(
        name="MTF", passed=True,
        score=gate_score, weight=FILTER_WEIGHTS["mtf"],
        reason=reason, hard_block=False,
    )


def evaluate_levels(level_ctx, direction: str, adx_val: float = 0.0) -> FilterResult:
    """
    S/R levels are weighted by proximity and strength.
    Being near a level doesn't always block — it depends on
    how close and how strong that level is.

    Added by patch v5: extreme proximity (< SR_EXTREME_PROXIMITY_PCT) is now
    a hard block instead of just a heavy score penalty, unless ADX shows
    genuine breakout momentum (>= SR_BREAKOUT_ADX_OVERRIDE).
    """
    if level_ctx is None:
        return FilterResult("S/R Levels", True, 65, FILTER_WEIGHTS["levels"],
                           "No level data — neutral", False)

    zone     = level_ctx.trading_zone
    res_pct  = level_ctx.distance_to_resistance_pct
    sup_pct  = level_ctx.distance_to_support_pct

    if direction == "BUY":
        if zone == "NEAR_RESISTANCE":
            # How close matters — very close is worse than somewhat close
            if res_pct < SR_EXTREME_PROXIMITY_PCT and adx_val < SR_BREAKOUT_ADX_OVERRIDE:
                return FilterResult(
                    name="S/R Levels", passed=False, score=0, weight=FILTER_WEIGHTS["levels"],
                    reason=(f"Right at resistance ({res_pct:.2f}% away) with ADX {adx_val:.1f} "
                            f"— no breakout momentum to justify it"),
                    hard_block=True,
                )
            if res_pct < 0.15:
                score  = 40
                reason = f"At resistance ({res_pct:.2f}%) but ADX {adx_val:.1f} shows breakout momentum"
            elif res_pct < 0.30:
                score  = 25
                reason = f"Very near resistance ({res_pct:.2f}%) — limited upside"
            else:
                score  = 45
                reason = f"Near resistance ({res_pct:.2f}%) — some room, proceed cautiously"
        elif zone == "NEAR_SUPPORT":
            score  = 95
            reason = f"Near support ({sup_pct:.2f}%) — ideal BUY zone, bounce potential"
        elif zone == "FREE":
            score  = 75
            reason = f"Open space — res={res_pct:.2f}% away, good room to run"
        else:  # AT_LEVEL
            score  = 30
            reason = "At a key level — avoid entering here"
    else:  # SELL
        if zone == "NEAR_SUPPORT":
            if sup_pct < SR_EXTREME_PROXIMITY_PCT and adx_val < SR_BREAKOUT_ADX_OVERRIDE:
                return FilterResult(
                    name="S/R Levels", passed=False, score=0, weight=FILTER_WEIGHTS["levels"],
                    reason=(f"Right at support ({sup_pct:.2f}% away) with ADX {adx_val:.1f} "
                            f"— no breakout momentum to justify it"),
                    hard_block=True,
                )
            if sup_pct < 0.15:
                score  = 40
                reason = f"At support ({sup_pct:.2f}%) but ADX {adx_val:.1f} shows breakout momentum"
            elif sup_pct < 0.30:
                score  = 25
                reason = f"Very near support ({sup_pct:.2f}%) — limited downside"
            else:
                score  = 45
                reason = f"Near support ({sup_pct:.2f}%) — some room"
        elif zone == "NEAR_RESISTANCE":
            score  = 95
            reason = f"Near resistance ({res_pct:.2f}%) — ideal SELL zone"
        elif zone == "FREE":
            score  = 75
            reason = f"Open space — sup={sup_pct:.2f}% away"
        else:
            score  = 30
            reason = "At a key level — caution"

    return FilterResult(
        name="S/R Levels", passed=True,
        score=score, weight=FILTER_WEIGHTS["levels"],
        reason=reason, hard_block=False,
    )


def evaluate_patterns(pat_ctx, direction: str) -> FilterResult:
    """
    Patterns are weighted, not binary.
    A neutral pattern doesn't block — it gives a neutral score.
    Only a strong contradicting pattern significantly penalises.
    """
    if pat_ctx is None:
        return FilterResult("Patterns", True, 60, FILTER_WEIGHTS["patterns"],
                           "No pattern data — neutral", False)

    bias  = pat_ctx.net_bias
    score_val = pat_ctx.pattern_score
    strongest = pat_ctx.strongest_pattern

    if direction == "BUY":
        if bias == "BULLISH":
            gate_score = min(100, 60 + score_val * 0.4)
            reason = f"Pattern confirms BUY: {strongest.name if strongest else 'multiple patterns'}"
        elif bias == "BEARISH":
            # Contradicting pattern — penalise but don't hard block
            # unless it's a very strong pattern (strength 3)
            if strongest and strongest.strength >= 3:
                gate_score = 15
                reason = f"Strong bearish pattern: {strongest.name} — significant warning"
            else:
                gate_score = 35
                reason = f"Mild bearish pattern — slight concern, signal still valid"
        else:
            gate_score = 60
            reason = "No clear pattern — neutral"
    else:  # SELL
        if bias == "BEARISH":
            gate_score = min(100, 60 + score_val * 0.4)
            reason = f"Pattern confirms SELL: {strongest.name if strongest else 'multiple patterns'}"
        elif bias == "BULLISH":
            if strongest and strongest.strength >= 3:
                gate_score = 15
                reason = f"Strong bullish pattern: {strongest.name} — significant warning"
            else:
                gate_score = 35
                reason = "Mild bullish pattern — slight concern"
        else:
            gate_score = 60
            reason = "No clear pattern — neutral"

    return FilterResult(
        name="Patterns", passed=True,
        score=gate_score, weight=FILTER_WEIGHTS["patterns"],
        reason=reason, hard_block=False,
    )


def evaluate_adx_chop(ind: Optional[dict]) -> FilterResult:
    """Added by patch v5. Hard block: entry-timeframe ADX below threshold
    means the market is flat/consolidating — scalping chop mostly just pays
    fees for range noise. No exceptions; this is not weighted."""
    if not ind:
        return FilterResult("ADX/Chop", True, 100, 0, "No indicator data — proceeding", False)
    adx_val = ind.get("adx", 0.0)
    if adx_val < ADX_MIN_THRESHOLD:
        return FilterResult(
            name="ADX/Chop", passed=False, score=0, weight=0,
            reason=f"ADX {adx_val:.1f} < {ADX_MIN_THRESHOLD:.0f} — market in chop/consolidation",
            hard_block=True,
        )
    return FilterResult("ADX/Chop", True, 100, 0, f"ADX {adx_val:.1f} — sufficient trend strength", False)


def evaluate_macd_direction(ind: Optional[dict], direction: str) -> FilterResult:
    """Added by patch v5. Hard block: don't buy into a histogram that's both
    negative AND still falling (or sell into one that's positive and still
    rising) — that's fighting your own entry-timeframe momentum, not just a
    neutral reading. A negative-but-improving histogram is NOT blocked."""
    if not ind:
        return FilterResult("MACD Direction", True, 100, 0, "No indicator data — proceeding", False)
    hist      = ind.get("macd_hist", 0.0)
    hist_prev = ind.get("macd_hist_prev", hist)
    worsening = hist - hist_prev  # negative = histogram falling further

    if direction == "BUY" and hist < 0 and worsening < 0:
        return FilterResult(
            name="MACD Direction", passed=False, score=0, weight=0,
            reason=f"MACD histogram {hist:.4f} negative and still falling — fighting entry momentum",
            hard_block=True,
        )
    if direction == "SELL" and hist > 0 and worsening > 0:
        return FilterResult(
            name="MACD Direction", passed=False, score=0, weight=0,
            reason=f"MACD histogram {hist:.4f} positive and still rising — fighting entry momentum",
            hard_block=True,
        )
    return FilterResult("MACD Direction", True, 100, 0, f"MACD histogram {hist:.4f} — OK", False)


def evaluate_correlation(sym: str, direction: str, open_trades: list) -> FilterResult:
    """
    Correlation is always a hard block — never double up on correlated pairs.
    """
    from correlation import check_correlation
    allowed, reason = check_correlation(sym, direction, open_trades)
    if not allowed:
        return FilterResult("Correlation", False, 0, 0, reason, hard_block=True)
    return FilterResult("Correlation", True, 100, 0, reason, hard_block=False)


# ── Main gate function ────────────────────────────────────────────────────────

def run_gate(
    symbol: str,
    direction: str,
    confidence: float,
    cal_status,
    mtf_result,
    level_ctx,
    pat_ctx,
    open_trades: list,
    ind: Optional[dict] = None,   # added by patch v5 — needed for ADX/MACD vetoes
) -> GateDecision:
    """
    Run all filters, compute weighted gate score, decide approve/reject.

    Hard blocks (news, correlation) always reject regardless of score.
    Weighted filters (MTF, levels, patterns) combine into a gate score.
    Gate threshold relaxes when signal confidence is high.
    """
    filters = []

    # ── Hard blocks first ──────────────────────────────────────────────────────
    news_result = evaluate_news(cal_status)
    filters.append(news_result)
    if news_result.hard_block:
        return GateDecision(
            approved=False, gate_score=0,
            threshold=BASE_GATE_THRESHOLD,
            filters=filters,
            hard_blocked_by="News Guard",
            summary=f"📰 BLOCKED by news: {news_result.reason}",
        )

    corr_result = evaluate_correlation(symbol, direction, open_trades)
    filters.append(corr_result)
    if corr_result.hard_block:
        return GateDecision(
            approved=False, gate_score=0,
            threshold=BASE_GATE_THRESHOLD,
            filters=filters,
            hard_blocked_by="Correlation",
            summary=f"🔗 BLOCKED by correlation: {corr_result.reason}",
        )

    # ── Entry-quality hard vetoes (added by patch v5) ───────────────────────────
    adx_result = evaluate_adx_chop(ind)
    filters.append(adx_result)
    if adx_result.hard_block:
        return GateDecision(
            approved=False, gate_score=0,
            threshold=BASE_GATE_THRESHOLD,
            filters=filters,
            hard_blocked_by="ADX/Chop",
            summary=f"📉 BLOCKED by chop: {adx_result.reason}",
        )

    macd_dir_result = evaluate_macd_direction(ind, direction)
    filters.append(macd_dir_result)
    if macd_dir_result.hard_block:
        return GateDecision(
            approved=False, gate_score=0,
            threshold=BASE_GATE_THRESHOLD,
            filters=filters,
            hard_blocked_by="MACD Direction",
            summary=f"📉 BLOCKED by MACD: {macd_dir_result.reason}",
        )

    # ── Weighted filters ───────────────────────────────────────────────────────
    mtf_result_f = evaluate_mtf(mtf_result)
    filters.append(mtf_result_f)
    if mtf_result_f.hard_block:
        return GateDecision(
            approved=False, gate_score=0,
            threshold=BASE_GATE_THRESHOLD,
            filters=filters,
            hard_blocked_by="MTF (1H hard oppose)",
            summary=f"📊 BLOCKED by MTF: {mtf_result_f.reason}",
        )

    lvl_result  = evaluate_levels(level_ctx, direction, ind.get("adx", 0.0) if ind else 0.0)
    if lvl_result.hard_block:  # added by patch v5 — S/R can now hard-block too
        filters.append(lvl_result)
        return GateDecision(
            approved=False, gate_score=0,
            threshold=BASE_GATE_THRESHOLD,
            filters=filters,
            hard_blocked_by="S/R Levels",
            summary=f"🧱 BLOCKED by S/R: {lvl_result.reason}",
        )
    pat_result  = evaluate_patterns(pat_ctx, direction)
    filters += [lvl_result, pat_result]

    # ── Compute weighted gate score ────────────────────────────────────────────
    weighted_scores = [
        (mtf_result_f.score, FILTER_WEIGHTS["mtf"]),
        (lvl_result.score,   FILTER_WEIGHTS["levels"]),
        (pat_result.score,   FILTER_WEIGHTS["patterns"]),
    ]
    gate_score = sum(s * w for s, w in weighted_scores) / sum(w for _, w in weighted_scores)
    gate_score = round(gate_score, 1)

    # ── Confidence relaxation ──────────────────────────────────────────────────
    relaxation = _confidence_relaxation(confidence)
    threshold  = round(BASE_GATE_THRESHOLD - relaxation, 1)

    approved = gate_score >= threshold

    # Build summary
    filter_summary = " | ".join(
        f"{f.name}:{f.score:.0f}" for f in filters
        if f.weight > 0 or f.hard_block
    )
    if approved:
        summary = (
            f"✅ APPROVED gate={gate_score:.0f}/{threshold:.0f} "
            f"conf={confidence:.0f}% relax={relaxation:.0f} [{filter_summary}]"
        )
    else:
        # Find the weakest filter to help debug
        weakest = min(
            [f for f in filters if f.weight > 0],
            key=lambda f: f.score,
            default=None,
        )
        weak_note = f" — weakest: {weakest.name} ({weakest.score:.0f})" if weakest else ""
        summary = (
            f"❌ REJECTED gate={gate_score:.0f} < {threshold:.0f}"
            f"{weak_note} [{filter_summary}]"
        )

    log.runtime.info(f"[Gate] {symbol} {direction} | {summary}")

    return GateDecision(
        approved=approved,
        gate_score=gate_score,
        threshold=threshold,
        filters=filters,
        hard_blocked_by=None,
        summary=summary,
    )
