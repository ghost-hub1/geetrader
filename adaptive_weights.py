"""
GeeTools Trader v4.0 — Adaptive Weight Engine
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Upgrade #1 + #2: Adaptive regime strategy + performance-based weight adaptation

What this does:
  Instead of fixed weights (trend always 0.28, momentum always 0.22),
  this engine maintains THREE scoring profiles — one per regime — and
  continuously adjusts them based on which indicators have been RIGHT
  recently. If RSI has been calling it correctly 70% of the time in the
  last 20 trades, RSI gets more weight. If MACD keeps failing, it gets less.

  Premium bots call this "online learning" — we do it simply and transparently
  without any ML library.
"""

import json
import os
from typing import Dict, List
from dataclasses import dataclass, field, asdict
import logger as log

DATA_DIR    = os.path.join(os.path.dirname(__file__), "data")
WEIGHTS_FILE = os.path.join(DATA_DIR, "adaptive_weights.json")

# ── Base weights per regime ──────────────────────────────────────────────────
# These are calibrated starting points. The engine adjusts from here.
BASE_WEIGHTS = {
    "Trending": {
        "trend":      0.35,  # trend matters most in trending markets
        "momentum":   0.22,
        "volume":     0.12,
        "structure":  0.12,
        "volatility": 0.10,
        "stoch":      0.09,
    },
    "Ranging": {
        "trend":      0.15,  # trend is less reliable in ranging markets
        "momentum":   0.20,
        "volume":     0.15,
        "structure":  0.25,  # structure (VWAP/BB) matters more in ranges
        "volatility": 0.12,
        "stoch":      0.13,  # stoch reversals more useful in ranges
    },
    "Volatile": {
        "trend":      0.20,
        "momentum":   0.18,
        "volume":     0.20,  # volume confirmation critical in volatile markets
        "structure":  0.18,
        "volatility": 0.14,
        "stoch":      0.10,
    },
    "Low Volume": {
        "trend":      0.25,
        "momentum":   0.20,
        "volume":     0.08,  # volume signal unreliable in low-vol
        "structure":  0.22,
        "volatility": 0.15,
        "stoch":      0.10,
    },
}

DIMENSION_NAMES = ["trend", "momentum", "volume", "structure", "volatility", "stoch"]
ADAPTATION_RATE = 0.04   # how much to shift weights per feedback (4%)
MIN_WEIGHT      = 0.04   # no dimension goes below 4%
MAX_WEIGHT      = 0.50   # no dimension goes above 50%
RESET_AFTER     = 60     # reset weights toward base after this many trades


@dataclass
class WeightState:
    regime: str
    weights: Dict[str, float]
    indicator_accuracy: Dict[str, List[int]]  # 1=correct, 0=wrong, last 20 per indicator
    trades_since_reset: int = 0
    total_adaptations: int = 0


def _normalize(weights: Dict[str, float]) -> Dict[str, float]:
    """Ensure weights sum to 1.0 and stay within bounds."""
    total = sum(weights.values())
    if total == 0:
        return {k: 1/len(weights) for k in weights}
    normalized = {k: max(MIN_WEIGHT, min(MAX_WEIGHT, v / total)) for k, v in weights.items()}
    # Renormalize after clamping
    total2 = sum(normalized.values())
    return {k: round(v / total2, 4) for k, v in normalized.items()}


class AdaptiveWeightEngine:
    def __init__(self):
        self.states: Dict[str, WeightState] = {}
        self._load()

    def _load(self):
        """Load saved weights from disk, fall back to base weights."""
        os.makedirs(DATA_DIR, exist_ok=True)
        try:
            if os.path.exists(WEIGHTS_FILE):
                with open(WEIGHTS_FILE) as f:
                    data = json.load(f)
                for regime, state_data in data.items():
                    self.states[regime] = WeightState(
                        regime=regime,
                        weights=state_data["weights"],
                        indicator_accuracy=state_data.get("indicator_accuracy",
                            {d: [] for d in DIMENSION_NAMES}),
                        trades_since_reset=state_data.get("trades_since_reset", 0),
                        total_adaptations=state_data.get("total_adaptations", 0),
                    )
                log.runtime.info(f"[Adaptive] Loaded weights for {list(self.states.keys())}")
                return
        except Exception as e:
            log.runtime.warning(f"[Adaptive] Could not load weights: {e} — using defaults")

        # Initialize from base weights
        for regime, weights in BASE_WEIGHTS.items():
            self.states[regime] = WeightState(
                regime=regime,
                weights=dict(weights),
                indicator_accuracy={d: [] for d in DIMENSION_NAMES},
            )

    def _save(self):
        """Persist current weights to disk."""
        try:
            data = {}
            for regime, state in self.states.items():
                data[regime] = {
                    "weights": state.weights,
                    "indicator_accuracy": state.indicator_accuracy,
                    "trades_since_reset": state.trades_since_reset,
                    "total_adaptations": state.total_adaptations,
                }
            tmp = WEIGHTS_FILE + ".tmp"
            with open(tmp, "w") as f:
                json.dump(data, f, indent=2)
            os.replace(tmp, WEIGHTS_FILE)
        except Exception as e:
            log.errors.warning(f"[Adaptive] Could not save weights: {e}")

    def get_weights(self, regime: str) -> Dict[str, float]:
        """Get current weights for the given regime."""
        if regime not in self.states:
            self.states[regime] = WeightState(
                regime=regime,
                weights=dict(BASE_WEIGHTS.get(regime, BASE_WEIGHTS["Trending"])),
                indicator_accuracy={d: [] for d in DIMENSION_NAMES},
            )
        return self.states[regime].weights

    def record_trade_outcome(self, regime: str, breakdown: Dict, direction: str,
                              was_win: bool):
        """
        After a trade closes, record which dimensions were correctly predicting
        the direction and adapt weights accordingly.

        breakdown: the signal breakdown dict for the direction taken
        was_win:   True if trade was profitable
        """
        if regime not in self.states:
            return

        state = self.states[regime]
        state.trades_since_reset += 1
        state.total_adaptations  += 1

        bd = breakdown.get(direction, {})

        for dim in DIMENSION_NAMES:
            dim_score = bd.get(dim, 50.0)  # 0-100

            # Was this dimension correctly predicting the direction?
            # We consider it "correct" if it scored above 60 for a win
            # or below 40 for a loss (meaning it was warning us)
            if was_win:
                correct = dim_score >= 55
            else:
                correct = dim_score < 45  # it was warning us but we ignored it

            acc = state.indicator_accuracy.get(dim, [])
            acc.append(1 if correct else 0)
            if len(acc) > 20:
                acc = acc[-20:]
            state.indicator_accuracy[dim] = acc

            # Adapt weight based on recent accuracy
            if len(acc) >= 5:
                recent_accuracy = sum(acc[-10:]) / len(acc[-10:])
                current_weight  = state.weights.get(dim, 0.15)

                if recent_accuracy >= 0.70:
                    # Dimension is working well — increase weight
                    new_weight = current_weight * (1 + ADAPTATION_RATE)
                elif recent_accuracy <= 0.40:
                    # Dimension is unreliable — decrease weight
                    new_weight = current_weight * (1 - ADAPTATION_RATE)
                else:
                    new_weight = current_weight

                state.weights[dim] = new_weight

        # Re-normalize weights
        state.weights = _normalize(state.weights)

        # Periodically pull back toward base to avoid extreme drift
        if state.trades_since_reset >= RESET_AFTER:
            self._drift_toward_base(regime)
            state.trades_since_reset = 0

        self._save()

        log.runtime.info(
            f"[Adaptive] {regime} weights updated after {'WIN' if was_win else 'LOSS'}: "
            f"trend={state.weights.get('trend',0):.2f} "
            f"mom={state.weights.get('momentum',0):.2f} "
            f"str={state.weights.get('structure',0):.2f}"
        )

    def _drift_toward_base(self, regime: str):
        """Gently pull weights back toward base values to prevent extreme drift."""
        state    = self.states[regime]
        base     = BASE_WEIGHTS.get(regime, BASE_WEIGHTS["Trending"])
        drift    = 0.20   # 20% drift back toward base per reset

        for dim in DIMENSION_NAMES:
            current = state.weights.get(dim, base.get(dim, 0.15))
            target  = base.get(dim, 0.15)
            state.weights[dim] = current + (target - current) * drift

        state.weights = _normalize(state.weights)
        log.runtime.info(f"[Adaptive] Weights for {regime} drifted toward base (reset cycle)")

    def get_accuracy_summary(self, regime: str) -> Dict:
        """Return accuracy stats per dimension for display."""
        if regime not in self.states:
            return {}
        state  = self.states[regime]
        result = {}
        for dim in DIMENSION_NAMES:
            acc = state.indicator_accuracy.get(dim, [])
            result[dim] = {
                "weight":   round(state.weights.get(dim, 0) * 100, 1),
                "accuracy": round(sum(acc) / len(acc) * 100, 1) if acc else 50.0,
                "samples":  len(acc),
            }
        return result

    def to_dict(self) -> Dict:
        return {
            regime: {
                "weights":    state.weights,
                "adaptations": state.total_adaptations,
                "accuracy":   self.get_accuracy_summary(regime),
            }
            for regime, state in self.states.items()
        }


# Module-level singleton
_engine = AdaptiveWeightEngine()

def get_weights(regime: str) -> Dict[str, float]:
    return _engine.get_weights(regime)

def record_outcome(regime: str, breakdown: Dict, direction: str, was_win: bool):
    _engine.record_trade_outcome(regime, breakdown, direction, was_win)

def get_engine() -> AdaptiveWeightEngine:
    return _engine
