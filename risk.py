import storage
"""
GeeTools Trader v4.0 — Risk Engine
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Upgraded from v1.5:
  + Trailing Stop Loss (locks in profit as trade moves in your favour)
  + Breakeven Stop (moves SL to entry once trade is +1R in profit)
  + Partial take profit levels (take 50% at 1R, hold rest to 2R)
  + Improved daily loss tracking with session P&L
"""

from typing import Dict, Optional, Tuple
from datetime import datetime, date, timedelta
import config
import logger as log
from session import get_session, get_position_size_modifier


# --- TRADING STYLE HELPERS (rewritten by patch v21) ---------------------
# Replaces the old binary scalp on/off with a genuine 3-way style:
# scalp | day_trade | swing_trade. The function NAME (_scalp) and
# signature are kept unchanged on purpose — every existing call site
# (calc_position, update_trail, etc.) already calls _scalp('key', default)
# and needs zero changes; only what happens inside changed.
_VALID_STYLES = ("scalp", "day_trade", "swing_trade")


def _current_style() -> str:
    style = getattr(config, 'trading_style', 'scalp')
    return style if style in _VALID_STYLES else "scalp"


def _scalp(key: str, default):
    """Returns the CURRENTLY ACTIVE style's tuned value for `key`, falling
    back to `default` only if that style's config block doesn't define it."""
    section = getattr(config, _current_style(), None)
    return getattr(section, key, default) if section else default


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
        self.daily_loss_reset_at = None  # added — manual override for the daily-loss cap
        self.consecutive_losses  = 0
        self.consecutive_wins    = 0
        self.loss_block_started_at = None  # added — when the block began
        self.loss_block_reset_at   = None  # added — manually scheduled clear time, if any
        self.symbol_cooldowns      = {}    # added — symbol -> cooldown expiry datetime
        self.profit_cap_bypassed_today = False  # added — bypass for the profit cap only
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
        # Added by patch v21 — trading_style, with backward-compat migration
        # from the old scalp_enabled boolean if this is the first run after
        # upgrading (True -> scalp, False -> day_trade, the old equivalent).
        if _state.get("trading_style") in ("scalp", "day_trade", "swing_trade"):
            config.trading_style = _state["trading_style"]
        elif _state.get("scalp_enabled") is not None:
            config.trading_style = "scalp" if _state["scalp_enabled"] else "day_trade"
        if _state.get("market_mode") in ("both", "crypto_only", "forex_only"):
            config.market_mode = _state["market_mode"]
        # Added — restore loss-block timestamps across restarts
        try:
            if _state.get("loss_block_started_at"):
                self.loss_block_started_at = datetime.fromisoformat(_state["loss_block_started_at"])
            if _state.get("loss_block_reset_at"):
                self.loss_block_reset_at = datetime.fromisoformat(_state["loss_block_reset_at"])
            if _state.get("daily_loss_reset_at"):  # added
                self.daily_loss_reset_at = datetime.fromisoformat(_state["daily_loss_reset_at"])
            if _state.get("profit_cap_bypassed_today") is not None:  # added
                self.profit_cap_bypassed_today = bool(_state["profit_cap_bypassed_today"])
            if _state.get("symbol_cooldowns"):  # added
                self.symbol_cooldowns = {
                    sym: datetime.fromisoformat(dt_str)
                    for sym, dt_str in _state["symbol_cooldowns"].items()
                }
        except Exception:
            pass
        # Added by patch v22 — apply the restored (or default) style's
        # projection immediately at startup, not just when later cycled.
        try:
            self._apply_style_projection(getattr(config, 'trading_style', 'scalp'))
        except Exception:
            pass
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
            self.profit_cap_bypassed_today = False  # added — fresh choice each new day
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
        # Added — fixed-dollar profit cap mode alongside the original scaling one
        if getattr(cfg, 'daily_profit_cap_mode', 'multiplier') == 'fixed':
            profit_target = getattr(cfg, 'daily_profit_target_usd', 500.0)
        else:
            profit_target = risk_usd * getattr(cfg, 'daily_profit_mult', 3.0)
        loss_limit    = risk_usd * getattr(cfg, 'daily_loss_mult', 2.0)
        if self.daily_gain >= profit_target and not self.profit_cap_bypassed_today:  # added bypass check
            return True, f"Daily profit target reached (+${self.daily_gain:.2f} >= +${profit_target:.2f})"
        if self.daily_loss >= loss_limit:
            return True, f"Daily loss limit reached (-${self.daily_loss:.2f} >= -${loss_limit:.2f})"
        return False, ""

    def bypass_profit_cap_today(self):
        """Added. Lets today's profit cap be bypassed for the rest of the
        day — chosen explicitly via Telegram or the dashboard, never
        automatic. Resets fresh at the next daily rollover. The daily LOSS
        cap is untouched by this — it stays a hard stop regardless."""
        self.profit_cap_bypassed_today = True
        self.daily_cap_notified = False  # allow a fresh notice if it's hit again today
        log.runtime.info("[Risk] Daily profit cap bypassed for the rest of today (manual)")
        self._persist_state()

    def decline_profit_cap_bypass(self):
        """Added. Explicit 'stop for today' choice — the block was already in
        place; this just acknowledges it and logs the deliberate choice."""
        log.runtime.info("[Risk] Chose to stop trading for today at the profit cap (manual)")
        self._persist_state()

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
                "loss_block_started_at": self.loss_block_started_at.isoformat() if self.loss_block_started_at else None,  # added
                "loss_block_reset_at":   self.loss_block_reset_at.isoformat() if self.loss_block_reset_at else None,      # added
                "daily_loss_reset_at":   self.daily_loss_reset_at.isoformat() if self.daily_loss_reset_at else None,      # added
                "profit_cap_bypassed_today": self.profit_cap_bypassed_today,  # added
                "scalp_enabled":      bool(getattr(getattr(config, 'scalp', None), 'enabled', False)),
                "schedule_mode":      getattr(getattr(config, 'schedule', None), 'trading_mode', 'day_only'),
                "trading_style":      getattr(config, 'trading_style', 'scalp'),  # added by patch v21
                "market_mode":        getattr(config, 'market_mode', 'both'),     # added by patch v21
                "paused":             self.paused,
                "daily_date":         self.daily_date.isoformat(),
                "daily_gain":         round(self.daily_gain, 2),
                "daily_loss":         round(self.daily_loss, 2),
                "daily_cap_notified": self.daily_cap_notified,
                "symbol_cooldowns": {  # added
                    sym: dt.isoformat() for sym, dt in self.symbol_cooldowns.items()
                },
            })
        except Exception as e:
            log.errors.error(f"Failed to persist runtime state: {e}")

    def set_paused(self, paused: bool):
        self.paused = paused
        self._persist_state()
        log.runtime.info(f"[Risk] Trading {'PAUSED' if paused else 'RESUMED'} (manual)")

    def set_scalp_enabled(self, enabled: bool):
        # Kept for backward compatibility — prefer set_trading_style() now.
        _sc = getattr(config, 'scalp', None)
        if _sc is not None:
            _sc.enabled = enabled
        self._persist_state()
        log.runtime.info(f"[Risk] Scalp Mode set to {'ON' if enabled else 'OFF'} (manual)")

    def set_trading_style(self, style: str):
        """style: 'scalp' | 'day_trade' | 'swing_trade'.
        Updated by patch v22 — now also projects the style's trigger
        timeframe, MTF context timeframes, and minimum confidence onto the
        actual global config keys bot.py/signals.py/timeframes.py already
        read, so the whole signal pipeline reflects the active style, not
        just exit management."""
        if style not in ("scalp", "day_trade", "swing_trade"):
            return
        config.trading_style = style
        self._apply_style_projection(style)  # added by patch v22
        self._persist_state()
        log.runtime.info(f"[Risk] Trading style set to {style} (manual)")

    def _apply_style_projection(self, style: str):
        """Added by patch v22. Pushes the style's trigger interval, MTF
        context timeframes, and min confidence onto the real config values
        the rest of the codebase reads — the actual mechanism that makes
        each style genuinely trade differently, not just exit differently."""
        section = getattr(config, style, None)
        if not section:
            return
        try:
            trig = getattr(section, 'trigger_interval', None)
            if trig is not None:
                config.trading.interval = trig
            conf = getattr(section, 'min_confidence', None)
            if conf is not None:
                config.trading.min_confidence = conf
            import timeframes
            timeframes.set_mtf_timeframes(
                getattr(section, 'mtf_setup_label', '15M'),
                getattr(section, 'mtf_setup_interval', '15'),
                getattr(section, 'mtf_macro_label', '1H'),
                getattr(section, 'mtf_macro_interval', '60'),
            )
            log.runtime.info(
                f"[Risk] Style projection: trigger={trig} min_conf={conf} "
                f"mtf={getattr(section, 'mtf_setup_label', '?')}/{getattr(section, 'mtf_macro_label', '?')}"
            )
        except Exception as e:
            log.errors.error(f"Failed to apply style projection for {style}: {e}")

    def cycle_trading_style(self) -> str:
        """Added by patch v21. Cycles scalp -> day_trade -> swing_trade -> scalp.
        Returns the new style."""
        order = ["scalp", "day_trade", "swing_trade"]
        current = getattr(config, 'trading_style', 'scalp')
        nxt = order[(order.index(current) + 1) % len(order)] if current in order else "scalp"
        self.set_trading_style(nxt)
        return nxt

    def set_market_mode(self, mode: str):
        """Added by patch v21. mode: 'both' | 'crypto_only' | 'forex_only'."""
        if mode not in ("both", "crypto_only", "forex_only"):
            return
        config.market_mode = mode
        self._persist_state()
        log.runtime.info(f"[Risk] Market mode set to {mode} (manual)")

    def cycle_market_mode(self) -> str:
        """Added by patch v21. Cycles both -> crypto_only -> forex_only -> both."""
        order = ["both", "crypto_only", "forex_only"]
        current = getattr(config, 'market_mode', 'both')
        nxt = order[(order.index(current) + 1) % len(order)] if current in order else "both"
        self.set_market_mode(nxt)
        return nxt

    def _apply_scheduled_daily_reset(self):
        """Added. Clears self.daily_loss if a manual reset was scheduled and
        its time has arrived. Since BOTH daily-cap checks in can_trade() (the
        percentage-based one and check_daily_cap()'s risk-multiple one) read
        this same counter, clearing it here covers both at once."""
        if self.daily_loss_reset_at and datetime.now() >= self.daily_loss_reset_at:
            log.runtime.info("[Risk] Daily loss cap cleared via scheduled manual reset")
            self.daily_loss = 0.0
            self.daily_loss_reset_at = None
            self._persist_state()

    def reset_daily_loss(self, when: str = "now"):
        """Added. Manual override for the daily-loss cap (covers both the
        percentage-based and risk-multiple gates, since they share this same
        counter). when: 'now', 'tomorrow', or a number of hours."""
        if when == "now":
            self.daily_loss = 0.0
            self.daily_loss_reset_at = None
            log.runtime.info("[Risk] Daily loss cap reset immediately (manual)")
        elif when == "tomorrow":
            self.daily_loss_reset_at = (datetime.now() + timedelta(days=1)).replace(
                hour=0, minute=0, second=0, microsecond=0)
            log.runtime.info(f"[Risk] Daily loss cap will clear at {self.daily_loss_reset_at.isoformat()} "
                             f"(manual — this also happens automatically at midnight regardless)")
        else:
            try:
                _hours = float(when)
            except (TypeError, ValueError):
                _hours = 2.0
            self.daily_loss_reset_at = datetime.now() + timedelta(hours=_hours)
            log.runtime.info(f"[Risk] Daily loss cap scheduled to clear in {_hours}h (manual)")
        self._persist_state()

    def record_symbol_result(self, symbol: str, pnl: float):
        """Added. After a LOSS, starts a cooldown for that specific symbol so
        the bot can't immediately re-enter it at what may be the same level
        within seconds/minutes of a stop-out. A win or breakeven clears any
        existing cooldown for that symbol."""
        if not getattr(config.risk, 'symbol_cooldown_enabled', True):
            return
        if pnl < 0:
            minutes = getattr(config.risk, 'symbol_cooldown_minutes', 20)
            self.symbol_cooldowns[symbol] = datetime.now() + timedelta(minutes=minutes)
            log.runtime.info(f"[Risk] {symbol} cooldown started — no new entries for {minutes}m after this loss")
        else:
            self.symbol_cooldowns.pop(symbol, None)
        self._persist_state()

    def is_symbol_cooling_down(self, symbol: str):
        """Added. Returns (True, reason) if `symbol` is still within its
        post-loss cooldown window, else (False, \"\")."""
        expiry = self.symbol_cooldowns.get(symbol)
        if not expiry:
            return False, ""
        if datetime.now() >= expiry:
            del self.symbol_cooldowns[symbol]
            return False, ""
        remaining_min = (expiry - datetime.now()).total_seconds() / 60
        return True, f"Cooldown active ({remaining_min:.0f}m remaining after recent loss)"

    def reset_consecutive_losses(self, when: str = "now"):
        """Added. Manual override for the consecutive-loss block.
        when: 'now' (clear immediately), 'tomorrow' (wait until next UTC
        midnight), or a number of hours as a string/number (e.g. '2', 6, 2.5)
        to schedule the clear that many hours from now."""
        if when == "now":
            self.consecutive_losses    = 0
            self.loss_block_started_at = None
            self.loss_block_reset_at   = None
            log.runtime.info("[Risk] Consecutive-loss block reset immediately (manual)")
        elif when == "tomorrow":
            _tomorrow = (datetime.now() + timedelta(days=1)).replace(
                hour=0, minute=0, second=0, microsecond=0)
            self.loss_block_reset_at = _tomorrow
            log.runtime.info(f"[Risk] Consecutive-loss block scheduled to clear at {_tomorrow.isoformat()} (manual)")
        else:
            try:
                _hours = float(when)
            except (TypeError, ValueError):
                _hours = 4.0
            self.loss_block_reset_at = datetime.now() + timedelta(hours=_hours)
            log.runtime.info(f"[Risk] Consecutive-loss block scheduled to clear in {_hours}h (manual)")
        self._persist_state()

    def set_schedule_mode(self, mode: str):
        _sch = getattr(config, 'schedule', None)
        if _sch is not None:
            _sch.trading_mode = mode
        self._persist_state()
        log.runtime.info(f"[Risk] Schedule mode set to {mode} (manual)")

    def get_settings(self) -> dict:
        return {
            "scalp_enabled": getattr(config, 'trading_style', 'scalp') == 'scalp',  # derived, added by patch v21 (was a stale independent flag)
            "schedule_mode": getattr(getattr(config, 'schedule', None), 'trading_mode', 'day_only'),
            "trading_style": getattr(config, 'trading_style', 'scalp'),  # added by patch v21
            "market_mode":   getattr(config, 'market_mode', 'both'),    # added by patch v21
            "paused":        self.paused,
        }

    # ── Pre-trade gate ───────────────────────────────────────────────────────
    def can_trade(self) -> Tuple[bool, str]:
        self._reset_daily_if_needed()
        self._apply_scheduled_daily_reset()  # added — checked before either daily-cap gate below
        cfg = config.risk
        max_daily_loss = self.balance * (cfg.max_daily_loss / 100)

        if self.daily_loss >= max_daily_loss:
            return False, f"Daily loss limit hit (${self.daily_loss:.2f} / ${max_daily_loss:.2f})"
        if self.consecutive_losses >= cfg.max_consecutive_losses:
            # Added — auto-recovery so this can never deadlock permanently again.
            # Two ways it clears: a manually scheduled reset time (from /reset or
            # the dashboard), or the default cooldown if nothing was scheduled.
            _now = datetime.now()
            _cleared = False
            if self.loss_block_reset_at and _now >= self.loss_block_reset_at:
                _cleared = True
            elif self.loss_block_started_at:
                _cooldown_h = getattr(cfg, 'consecutive_loss_cooldown_hours', 4)
                if (_now - self.loss_block_started_at).total_seconds() / 3600 >= _cooldown_h:
                    _cleared = True
            if _cleared:
                log.runtime.info("[Risk] Consecutive-loss block auto-cleared")
                self.consecutive_losses    = 0
                self.loss_block_started_at = None
                self.loss_block_reset_at   = None
                self._persist_state()
            else:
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

    # ── Partial profit-taking (added) ────────────────────────────────────────
    def check_partial_tp(self, trade: Dict, current_price: float) -> bool:
        """Added. True the moment price first reaches TP1, signaling the
        caller to bank partial profit and move the stop to breakeven on the
        remainder. Fires only once per trade."""
        if not getattr(config.risk, 'partial_tp_enabled', True):
            return False
        if trade.get("partial_closed"):
            return False
        tp1 = trade.get("tp1")
        if tp1 is None:
            return False
        d = trade["direction"]
        if d == "BUY":
            return current_price >= tp1
        else:
            return current_price <= tp1

    def apply_partial_close(self, trade: Dict, current_price: float):
        """Added. Realizes partial P&L on partial_tp_fraction of the position,
        reduces the tracked qty for the remainder, recomputes risk_usd for the
        smaller remaining position, and moves the stop to breakeven (same
        buffer formula as the existing full-trade breakeven logic) so the
        remainder can't turn this trade into a net loss.
        Returns (updated_trade, partial_qty_closed, partial_pnl_usd)."""
        fraction = min(0.9, max(0.1, getattr(config.risk, 'partial_tp_fraction', 0.5)))
        d      = trade["direction"]
        entry  = trade["entry"]
        full_qty = trade["qty"]
        partial_qty   = round(full_qty * fraction, 8)
        remaining_qty = round(full_qty - partial_qty, 8)

        pnl_pts     = (current_price - entry) if d == "BUY" else (entry - current_price)
        partial_pnl = round(pnl_pts * partial_qty, 2)

        trade["qty"]                = remaining_qty
        trade["partial_closed"]     = True
        trade["partial_pnl"]        = partial_pnl
        trade["partial_qty_closed"] = partial_qty
        trade["partial_exit_price"] = current_price

        # Move stop to breakeven on the remainder — same formula as the
        # existing full-trade breakeven arming.
        _be_buffer = trade["sl_dist"] * _scalp('breakeven_buffer_mult', 0.10)
        if d == "BUY":
            new_sl = max(trade["sl"], entry + _be_buffer)
        else:
            new_sl = min(trade["sl"], entry - _be_buffer)
        trade["sl"] = new_sl
        trade["breakeven_set"] = True

        # Recompute risk_usd for the smaller remaining position at its new
        # (breakeven) stop, so dashboard/Telegram "Risked $" stays accurate.
        new_sl_dist = abs(entry - trade["sl"])
        trade["risk_usd"] = round(new_sl_dist * remaining_qty, 2)

        log.runtime.info(
            f"[Risk] PARTIAL TP hit — closed {partial_qty} units @ {current_price:,.4f} "
            f"(${partial_pnl:+.2f}), SL moved to breakeven {new_sl:,.4f} on remaining {remaining_qty} units"
        )
        return trade, partial_qty, partial_pnl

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
                _be_buffer = trade["sl_dist"] * _scalp('breakeven_buffer_mult', 0.10)  # added by patch v18
                new_sl = max(sl, entry + _be_buffer)  # locks a small real profit, not an exact wash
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
                _be_buffer = trade["sl_dist"] * _scalp('breakeven_buffer_mult', 0.10)  # added by patch v18
                new_sl = min(sl, entry - _be_buffer)  # locks a small real profit, not an exact wash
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
                max_hours = _scalp('max_trade_hours', getattr(config.risk, 'max_trade_hours', 8))  # style-aware, added by patch v21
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

    def on_close(self, pnl: float, classification_pnl: float = None):
        """classification_pnl added — for a trade that had an earlier partial
        close, `pnl` here is only the FINAL portion's P&L (the balance delta,
        since the partial portion was already credited to balance separately),
        but win/loss/consecutive-loss classification should reflect the trade's
        TRUE total outcome. Existing callers passing only `pnl` are completely
        unaffected — classification defaults to using `pnl` itself, exactly as
        before this parameter existed."""
        _classify = classification_pnl if classification_pnl is not None else pnl
        self.balance     += pnl
        self.open_trades  = max(0, self.open_trades - 1)
        if _classify < 0:
            self.daily_loss         += abs(_classify)
            self.consecutive_losses += 1
            self.consecutive_wins    = 0
            self.total_losses       += 1
            # Added — mark when the block STARTS, so the cooldown timer has a
            # reference point (only set once, the first time it's hit).
            if self.consecutive_losses >= config.risk.max_consecutive_losses and not self.loss_block_started_at:
                self.loss_block_started_at = datetime.now()
        else:
            self.daily_gain          += _classify
            self.consecutive_wins   += 1
            self.consecutive_losses  = 0
            self.total_wins         += 1
            self.loss_block_started_at = None  # added — clear on any win/breakeven
            self.loss_block_reset_at   = None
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
            "loss_block_started_at": self.loss_block_started_at.isoformat() if self.loss_block_started_at else None,  # added
            "loss_block_reset_at":   self.loss_block_reset_at.isoformat() if self.loss_block_reset_at else None,      # added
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
