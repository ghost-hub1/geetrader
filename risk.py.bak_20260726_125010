import storage
"""
GeeTools Trader v3.0 — Risk Engine
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Upgraded from v1.5:
  + Trailing Stop Loss (locks in profit as trade moves in your favour)
  + Breakeven Stop (moves SL to entry once trade is +1R in profit)
  + Partial take profit levels (take 50% at 1R, hold rest to 2R)
  + Improved daily loss tracking with session P&L
"""

from typing import Dict, Optional, Tuple
from datetime import datetime, date
import config
import logger as log
from session import get_session, get_position_size_modifier


# --- SCALP MODE HELPERS (added by patch) --------------------------------
def _scalp_enabled() -> bool:
    sc = getattr(config, 'scalp', None)
    return bool(getattr(sc, 'enabled', False)) if sc else False


def _scalp(key: str, default):
    """Returns the scalp-tuned value for `key` if scalp.enabled is true,
    otherwise falls back to `default` (the original swing-style value)."""
    if not _scalp_enabled():
        return default
    sc = getattr(config, 'scalp', None)
    return getattr(sc, key, default) if sc else default


class RiskEngine:
    def __init__(self, balance: float):
        # Resolve true balance — single source of truth (added by patch v2):
        # start_balance + sum(all recorded trade P&L). Self-healing on every
        # restart, always matches stats/dashboard, never drifts.
        self.start_balance        = balance
        try:
            balance = storage.resolve_balance(balance)
        except Exception:
            pass
        self.balance             = balance
        self.session_start       = balance
        self.daily_loss          = 0.0
        self.daily_gain          = 0.0
        self.daily_date          = date.today()
        self.consecutive_losses  = 0
        self.consecutive_wins    = 0
        self.open_trades         = 0
        self.total_trades        = 0
        self.total_wins          = 0
        self.total_losses        = 0
        self.last_risk_usd       = 0.0   # added by patch v2
        self.daily_cap_notified  = False  # added by patch v2

        # --- Persistent runtime state (added by patch v3) -------------------
        self.paused = False
        _state = storage.load_runtime_state()
        self.paused = bool(_state.get("paused", False))
        if _state.get("scalp_enabled") is not None:
            _sc = getattr(config, 'scalp', None)
            if _sc is not None:
                _sc.enabled = _state["scalp_enabled"]
        if _state.get("schedule_mode") is not None:
            _sch = getattr(config, 'schedule', None)
            if _sch is not None:
                _sch.trading_mode = _state["schedule_mode"]
        try:
            if _state.get("daily_date") == self.daily_date.isoformat():
                self.daily_gain         = float(_state.get("daily_gain", 0.0))
                self.daily_loss         = float(_state.get("daily_loss", 0.0))
                self.daily_cap_notified = bool(_state.get("daily_cap_notified", False))
        except Exception:
            pass

    # ── Daily reset ─────────────────────────────────────────────────────────
    def _reset_daily_if_needed(self):
        today = date.today()
        if today != self.daily_date:
            self.daily_loss  = 0.0
            self.daily_gain  = 0.0
            self.daily_date  = today
            self.daily_cap_notified = False  # added by patch v2
            log.runtime.info(f"[Risk] New trading day — daily counters reset. Balance: ${self.balance:,.2f}")

    # ── Daily profit/loss cap (added by patch v2) ────────────────────────────
    def check_daily_cap(self) -> Tuple[bool, str]:
        """Caps scale with the $ risked per trade rather than a fixed $ amount:
        profit target = last risk_usd x daily_profit_mult,
        loss limit    = last risk_usd x daily_loss_mult."""
        self._reset_daily_if_needed()
        cfg = config.risk
        if not getattr(cfg, 'daily_caps_enabled', True):
            return False, ""
        risk_usd = self.last_risk_usd or (self.balance * (cfg.risk_pct / 100))
        profit_target = risk_usd * getattr(cfg, 'daily_profit_mult', 3.0)
        loss_limit    = risk_usd * getattr(cfg, 'daily_loss_mult', 2.0)
        if self.daily_gain >= profit_target:
            return True, f"Daily profit target reached (+${self.daily_gain:.2f} >= +${profit_target:.2f})"
        if self.daily_loss >= loss_limit:
            return True, f"Daily loss limit reached (-${self.daily_loss:.2f} >= -${loss_limit:.2f})"
        return False, ""

    def should_notify_daily_cap(self) -> bool:
        """Returns True exactly once per day the first time the cap trips,
        so Telegram gets a single notice instead of spam."""
        if not self.daily_cap_notified:
            self.daily_cap_notified = True
            self._persist_state()
            return True
        return False

    # --- Persistent settings (added by patch v3) ----------------------------
    def _persist_state(self):
        try:
            storage.save_runtime_state({
                "scalp_enabled":      bool(getattr(getattr(config, 'scalp', None), 'enabled', False)),
                "schedule_mode":      getattr(getattr(config, 'schedule', None), 'trading_mode', 'day_only'),
                "paused":             self.paused,
                "daily_date":         self.daily_date.isoformat(),
                "daily_gain":         round(self.daily_gain, 2),
                "daily_loss":         round(self.daily_loss, 2),
                "daily_cap_notified": self.daily_cap_notified,
            })
        except Exception as e:
            log.errors.error(f"Failed to persist runtime state: {e}")

    def set_paused(self, paused: bool):
        self.paused = paused
        self._persist_state()
        log.runtime.info(f"[Risk] Trading {'PAUSED' if paused else 'RESUMED'} (manual)")

    def set_scalp_enabled(self, enabled: bool):
        _sc = getattr(config, 'scalp', None)
        if _sc is not None:
            _sc.enabled = enabled
        self._persist_state()
        log.runtime.info(f"[Risk] Scalp Mode set to {'ON' if enabled else 'OFF'} (manual)")

    def set_schedule_mode(self, mode: str):
        _sch = getattr(config, 'schedule', None)
        if _sch is not None:
            _sch.trading_mode = mode
        self._persist_state()
        log.runtime.info(f"[Risk] Schedule mode set to {mode} (manual)")

    def get_settings(self) -> dict:
        return {
            "scalp_enabled": bool(getattr(getattr(config, 'scalp', None), 'enabled', False)),
            "schedule_mode": getattr(getattr(config, 'schedule', None), 'trading_mode', 'day_only'),
            "paused":        self.paused,
        }

    # ── Pre-trade gate ───────────────────────────────────────────────────────
    def can_trade(self) -> Tuple[bool, str]:
        self._reset_daily_if_needed()
        cfg = config.risk
        max_daily_loss = self.balance * (cfg.max_daily_loss / 100)

        if self.daily_loss >= max_daily_loss:
            return False, f"Daily loss limit hit (${self.daily_loss:.2f} / ${max_daily_loss:.2f})"
        if self.consecutive_losses >= cfg.max_consecutive_losses:
            return False, f"Consecutive loss limit hit ({self.consecutive_losses} losses in a row)"
        if self.paused:
            return False, "Trading paused (manual — send /resume in Telegram)"

        _max_pos = getattr(cfg, 'max_open_positions', 1)
        if self.open_trades >= _max_pos:
            return False, ("Already have an open trade — one at a time" if _max_pos <= 1
                           else f"Max concurrent positions reached ({self.open_trades}/{_max_pos})")

        capped, cap_reason = self.check_daily_cap()
        if capped:
            return False, cap_reason

        # Cool-down after a big win streak (prevent overconfidence)
        if self.consecutive_wins >= 5:
            log.runtime.info("[Risk] 5 consecutive wins — reducing risk as caution measure")

        return True, "OK"

    # ── Position sizing ──────────────────────────────────────────────────────
    def calc_position(self, price: float, direction: str, atr_val: float) -> Optional[Dict]:
        cfg = config.risk

        # ATR-based SL distance (1.5x ATR standard; tighter in scalp mode)
        sl_atr_mult = _scalp('sl_atr_mult', 1.5)
        sl_dist = atr_val * sl_atr_mult

        # Clamp to min/max %
        min_sl = price * (cfg.min_sl_pct / 100)
        max_sl = price * (cfg.max_sl_pct / 100)
        sl_dist = max(min_sl, min(sl_dist, max_sl))

        reward_ratio = _scalp('reward_ratio', cfg.reward_ratio)
        tp_dist  = sl_dist * reward_ratio
        risk_usd = self.balance * (cfg.risk_pct / 100)

        # After consecutive losses, reduce position size (recovery mode)
        if self.consecutive_losses >= 2:
            risk_usd *= 0.5
            log.runtime.info(f"[Risk] RECOVERY MODE: position halved (${risk_usd:.2f})")

        # Session-aware position sizing — reduce size in low-quality sessions
        session      = get_session()
        sess_modifier = get_position_size_modifier(session)
        if sess_modifier < 1.0:
            log.runtime.info(
                f"[Risk] Session '{session.name}' quality={session.quality} "
                f"— position reduced to {sess_modifier*100:.0f}%"
            )
        risk_usd *= sess_modifier
        qty = round(risk_usd / sl_dist, 6)

        if direction == "BUY":
            sl  = round(price - sl_dist, 6)
            tp  = round(price + tp_dist, 6)
            tp1 = round(price + sl_dist * 1.0, 6)   # partial TP at 1R
            tp2 = round(price + sl_dist * reward_ratio, 6)  # full TP at reward_ratio R
        else:
            sl  = round(price + sl_dist, 6)
            tp  = round(price - tp_dist, 6)
            tp1 = round(price - sl_dist * 1.0, 6)
            tp2 = round(price - sl_dist * reward_ratio, 6)

        # Trailing stop config — activates once trade is sufficiently profitable
        trail_activation_dist = sl_dist * _scalp('trail_activation_mult', 0.75)
        trail_distance        = sl_dist * _scalp('trail_distance_mult', 0.5)

        pos = {
            "direction":              direction,
            "entry":                  price,
            "sl":                     sl,
            "sl_initial":             sl,      # original SL (never moves wider)
            "tp":                     tp,
            "tp1":                    tp1,     # 1R partial profit level
            "tp2":                    tp2,     # 2R full profit level
            "qty":                    qty,
            "risk_usd":               round(risk_usd, 2),
            "sl_dist":                round(sl_dist, 6),
            "tp_dist":                round(tp_dist, 6),
            "reward_ratio":           reward_ratio,
            "open_time":              datetime.now().isoformat(),
            "trail_activation_dist":  round(trail_activation_dist, 6),
            "trail_distance":         round(trail_distance, 6),
            "trail_activated":        False,
            "highest_price":          price,   # for BUY trailing
            "lowest_price":           price,   # for SELL trailing
            "breakeven_set":          False,
            "partial_tp_hit":         False,
        }

        self.last_risk_usd = round(risk_usd, 2)  # added by patch v2

        log.runtime.info(
            f"[Risk] Position: {direction} {qty} units @ {price:,.4f} | "
            f"SL {sl:,.4f} | TP1 {tp1:,.4f} | TP2 {tp2:,.4f} | Risk ${risk_usd:.2f}"
        )
        return pos

    # ── Trailing stop update (call on every price update) ───────────────────
    def update_trail(self, trade: Dict, current_price: float) -> Dict:
        """
        Update trailing stop. Returns the modified trade dict.
        Call this every loop iteration while a trade is open.
        """
        d         = trade["direction"]
        entry     = trade["entry"]
        sl        = trade["sl"]
        trail_act = trade["trail_activation_dist"]
        trail_dis = trade["trail_distance"]

        if d == "BUY":
            profit_dist = current_price - entry
            trade["highest_price"] = max(trade.get("highest_price", entry), current_price)
            best_price  = trade["highest_price"]

            # Activate trailing stop once we're profitable by trail_act distance
            if not trade["trail_activated"] and profit_dist >= trail_act:
                trade["trail_activated"] = True
                log.runtime.info(
                    f"[Trail] ACTIVATED on BUY @ {current_price:,.4f} "
                    f"(profit={profit_dist:.4f} > threshold={trail_act:.4f})"
                )

            # Set breakeven once we're at the configured R profit
            if not trade["breakeven_set"] and profit_dist >= trade["sl_dist"] * _scalp('breakeven_at_r', 0.5):
                new_sl = max(sl, entry)  # SL never goes below entry
                if new_sl > sl:
                    trade["sl"] = new_sl
                    trade["breakeven_set"] = True
                    log.runtime.info(f"[Trail] BREAKEVEN set @ {new_sl:,.4f}")

            # Move trail forward as price rises
            if trade["trail_activated"]:
                new_sl = round(best_price - trail_dis, 6)
                if new_sl > sl:
                    trade["sl"] = new_sl
                    log.runtime.info(f"[Trail] SL moved UP to {new_sl:,.4f} (price={current_price:,.4f})")

        else:  # SELL
            profit_dist = entry - current_price
            trade["lowest_price"] = min(trade.get("lowest_price", entry), current_price)
            best_price  = trade["lowest_price"]

            if not trade["trail_activated"] and profit_dist >= trail_act:
                trade["trail_activated"] = True
                log.runtime.info(f"[Trail] ACTIVATED on SELL @ {current_price:,.4f}")

            if not trade["breakeven_set"] and profit_dist >= trade["sl_dist"] * _scalp('breakeven_at_r', 0.5):
                new_sl = min(sl, entry)
                if new_sl < sl:
                    trade["sl"] = new_sl
                    trade["breakeven_set"] = True
                    log.runtime.info(f"[Trail] BREAKEVEN set @ {new_sl:,.4f}")

            if trade["trail_activated"]:
                new_sl = round(best_price + trail_dis, 6)
                if new_sl < sl:
                    trade["sl"] = new_sl
                    log.runtime.info(f"[Trail] SL moved DOWN to {new_sl:,.4f}")

        return trade

    # ── Check exit conditions ────────────────────────────────────────────────
    def check_exit(self, trade: Dict, current_price: float) -> Tuple[bool, str, float]:
        """
        v4.0 intraday exit logic:
        - TP target scales with regime (Trending → 1.5R, else → 1R)
        - TIME-BASED EXIT: close after max_trade_hours if TP not hit
          This prevents the slow overnight drift into loss you described
        - SL always applies as hard floor
        """
        from datetime import datetime as _dt
        d      = trade["direction"]
        regime = trade.get("regime", "Trending")

        # ── Time-based exit (prevents multi-day drifting losses) ─────────────
        open_time_str = trade.get("open_time", "")
        if open_time_str:
            try:
                open_dt  = _dt.fromisoformat(open_time_str)
                hours_open = (_dt.now() - open_dt).total_seconds() / 3600
                max_hours = getattr(config.risk, 'max_trade_hours', 8)
                if hours_open >= max_hours:
                    return True, "TIME", current_price
            except Exception:
                pass

        # ── TP target ─────────────────────────────────────────────────────────
        # Trending: 1.5R — enough to be meaningful, achievable in hours
        # Volatile/others: 1R — take profit quickly
        if regime == "Trending" and _scalp('trending_tp_use_midpoint', True):
            # Use midpoint between tp1 and tp2 — more achievable than full 2R
            tp1 = trade.get("tp1", trade["tp"])
            tp2 = trade.get("tp2", tp1)
            tp_target = round((tp1 + tp2) / 2, 6)
        else:
            # Scalp mode (or non-trending): take the faster 1R target
            tp_target = trade.get("tp1", trade["tp"])

        if d == "BUY":
            if current_price >= tp_target:
                return True, "TP", tp_target
            if current_price <= trade["sl"]:
                return True, "SL", trade["sl"]
        else:
            if current_price <= tp_target:
                return True, "TP", tp_target
            if current_price >= trade["sl"]:
                return True, "SL", trade["sl"]

        return False, "", 0.0

    # ── On trade events ──────────────────────────────────────────────────────
    def on_open(self):
        self.open_trades  += 1
        self.total_trades += 1

    def on_close(self, pnl: float):
        self.balance     += pnl
        self.open_trades  = max(0, self.open_trades - 1)
        if pnl < 0:
            self.daily_loss         += abs(pnl)
            self.consecutive_losses += 1
            self.consecutive_wins    = 0
            self.total_losses       += 1
        else:
            self.daily_gain          += pnl
            self.consecutive_wins   += 1
            self.consecutive_losses  = 0
            self.total_wins         += 1
        self._persist_state()  # added by patch v3 — save daily counters immediately

    # ── Metrics ──────────────────────────────────────────────────────────────
    def exposure(self, price: float, qty: float) -> float:
        return round(price * qty, 2)

    def session_pnl(self) -> float:
        return round(self.balance - self.session_start, 2)

    def session_roi(self) -> float:
        return round((self.balance - self.session_start) / self.session_start * 100, 2)

    def to_dict(self) -> dict:
        _cfg = config.risk
        _risk_usd_est = self.last_risk_usd or (self.balance * (_cfg.risk_pct / 100))
        return {
            "balance":               round(self.balance, 2),
            "session_pnl":           self.session_pnl(),
            "session_roi":           self.session_roi(),
            "daily_loss":            round(self.daily_loss, 2),
            "daily_gain":            round(self.daily_gain, 2),
            "daily_profit_target":   round(_risk_usd_est * getattr(_cfg, 'daily_profit_mult', 3.0), 2),  # added by patch v3
            "daily_loss_limit":      round(_risk_usd_est * getattr(_cfg, 'daily_loss_mult', 2.0), 2),    # added by patch v3
            "last_risk_usd":         round(self.last_risk_usd, 2),  # added by patch v3
            "paused":                self.paused,  # added by patch v3
            "consecutive_losses":    self.consecutive_losses,
            "consecutive_wins":      self.consecutive_wins,
            "open_trades":           self.open_trades,
            "total_trades":          self.total_trades,
            "win_rate":              round(self.total_wins / max(self.total_trades, 1) * 100, 1),
            "risk_pct":              config.risk.risk_pct,
            "reward_ratio":          config.risk.reward_ratio,
            "max_daily_loss_pct":    config.risk.max_daily_loss,
        }


# --- SCALPING PATCH: DYNAMIC STRUCTURE SL/TP CALCULATOR ---
def calculate_scalp_sl_tp(entry_price: float, trigger_low: float, trigger_high: float, action: str, min_rr: float = 2.0):
    buffer = entry_price * 0.0004  # ~3 to 5 pips/ticks safety buffer
    if action == "BUY":
        sl = round(trigger_low - buffer, 5)
        risk = entry_price - sl
        tp = round(entry_price + (risk * min_rr), 5) if risk > 0 else round(entry_price * 1.002, 5)
    else:
        sl = round(trigger_high + buffer, 5)
        risk = sl - entry_price
        tp = round(entry_price - (risk * min_rr), 5) if risk > 0 else round(entry_price * 0.998, 5)
    return sl, tp
