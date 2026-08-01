#!/usr/bin/env python3
"""
GeeTools Trader — Patch: $500 daily profit cap with same-day bypass
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Run this from your project folder:

    python apply_patch_profit_cap_bypass.py

Two changes, both configurable:

1. The daily profit cap now defaults to a FIXED $500/day instead of
   scaling with risk-per-trade (was: risk_usd × 3.0, which moved around
   as your position sizing changed). You can switch back to the old
   scaling behavior any time via config, or change the fixed number.

2. The moment that cap trips, you now get an actual choice — both on
   Telegram and the dashboard — instead of just a notice: continue
   trading for the rest of today, or stop and lock in the day's profit.
   The daily LOSS cap is untouched and still a hard stop either way —
   this bypass only applies to the profit side, on purpose.

Config (config.yaml, under risk:):
    daily_profit_cap_mode: fixed   # fixed | multiplier
    daily_profit_target_usd: 500.0

Every touched file is backed up first as <file>.bak_<timestamp>.
Safe to re-run — already-applied edits are detected and skipped.
"""
import os
import shutil
import sys
from datetime import datetime

STAMP = datetime.now().strftime("%Y%m%d_%H%M%S")
ROOT = os.path.dirname(os.path.abspath(__file__))

FAILURES = []
APPLIED  = []
SKIPPED  = []


def backup(path):
    shutil.copy2(path, f"{path}.bak_{STAMP}")


def read(path):
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def write(path, content):
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)


def patch_file(filename, edits, marker):
    path = os.path.join(ROOT, filename)
    if not os.path.exists(path):
        FAILURES.append(f"{filename}: file not found in {ROOT}")
        return

    content = read(path)
    if marker in content:
        SKIPPED.append(f"{filename}: already patched, skipping")
        return

    backup(path)
    working = content
    for old, new, label in edits:
        if old not in working:
            FAILURES.append(f"{filename}: could not find anchor for '{label}' — skipped this edit.")
            continue
        working = working.replace(old, new, 1)

    if working == content:
        FAILURES.append(f"{filename}: no edits applied (all anchors missing)")
        return

    write(path, working)
    APPLIED.append(filename)


def patch_config_yaml():
    edits = [
        (
            "  daily_profit_mult: 3.0   # e.g. $100 risked/trade -> stop trading at +$300/day\n",

            "  daily_profit_mult: 3.0   # e.g. $100 risked/trade -> stop trading at +$300/day\n"
            "  # --- FIXED DAILY PROFIT CAP + BYPASS (added) ------------------------\n"
            "  daily_profit_cap_mode: fixed  # fixed | multiplier — fixed uses the $ amount below\n"
            "  daily_profit_target_usd: 500.0\n",

            "fixed daily profit cap config",
        ),
    ]
    patch_file("config.yaml", edits, marker="FIXED DAILY PROFIT CAP + BYPASS (added)")


def patch_risk_py():
    edits = [
        # ── init: bypass flag ────────────────────────────────────────────────────
        (
            "        self.symbol_cooldowns      = {}    # added — symbol -> cooldown expiry datetime\n",

            "        self.symbol_cooldowns      = {}    # added — symbol -> cooldown expiry datetime\n"
            "        self.profit_cap_bypassed_today = False  # added — bypass for the profit cap only\n",

            "init profit_cap_bypassed_today",
        ),
        # ── daily reset: also clear the bypass flag ─────────────────────────────
        (
            "            self.daily_cap_notified = False  # added by patch v2\n",

            "            self.daily_cap_notified = False  # added by patch v2\n"
            "            self.profit_cap_bypassed_today = False  # added — fresh choice each new day\n",

            "reset bypass flag on new day",
        ),
        # ── check_daily_cap: fixed-mode target + bypass skip ────────────────────
        (
            "        risk_usd = self.last_risk_usd or (self.balance * (cfg.risk_pct / 100))\n"
            "        profit_target = risk_usd * getattr(cfg, 'daily_profit_mult', 3.0)\n"
            "        loss_limit    = risk_usd * getattr(cfg, 'daily_loss_mult', 2.0)\n"
            "        if self.daily_gain >= profit_target:\n"
            "            return True, f\"Daily profit target reached (+${self.daily_gain:.2f} >= +${profit_target:.2f})\"\n",

            "        risk_usd = self.last_risk_usd or (self.balance * (cfg.risk_pct / 100))\n"
            "        # Added — fixed-dollar profit cap mode alongside the original scaling one\n"
            "        if getattr(cfg, 'daily_profit_cap_mode', 'multiplier') == 'fixed':\n"
            "            profit_target = getattr(cfg, 'daily_profit_target_usd', 500.0)\n"
            "        else:\n"
            "            profit_target = risk_usd * getattr(cfg, 'daily_profit_mult', 3.0)\n"
            "        loss_limit    = risk_usd * getattr(cfg, 'daily_loss_mult', 2.0)\n"
            "        if self.daily_gain >= profit_target and not self.profit_cap_bypassed_today:  # added bypass check\n"
            "            return True, f\"Daily profit target reached (+${self.daily_gain:.2f} >= +${profit_target:.2f})\"\n",

            "add fixed-mode target and bypass check to profit cap",
        ),
        # ── new methods: bypass / decline ────────────────────────────────────────
        (
            "    def should_notify_daily_cap(self) -> bool:\n",

            "    def bypass_profit_cap_today(self):\n"
            "        \"\"\"Added. Lets today's profit cap be bypassed for the rest of the\n"
            "        day — chosen explicitly via Telegram or the dashboard, never\n"
            "        automatic. Resets fresh at the next daily rollover. The daily LOSS\n"
            "        cap is untouched by this — it stays a hard stop regardless.\"\"\"\n"
            "        self.profit_cap_bypassed_today = True\n"
            "        self.daily_cap_notified = False  # allow a fresh notice if it's hit again today\n"
            "        log.runtime.info(\"[Risk] Daily profit cap bypassed for the rest of today (manual)\")\n"
            "        self._persist_state()\n"
            "\n"
            "    def decline_profit_cap_bypass(self):\n"
            "        \"\"\"Added. Explicit 'stop for today' choice — the block was already in\n"
            "        place; this just acknowledges it and logs the deliberate choice.\"\"\"\n"
            "        log.runtime.info(\"[Risk] Chose to stop trading for today at the profit cap (manual)\")\n"
            "        self._persist_state()\n"
            "\n"
            "    def should_notify_daily_cap(self) -> bool:\n",

            "add bypass_profit_cap_today and decline_profit_cap_bypass methods",
        ),
        # ── persist / restore the bypass flag ────────────────────────────────────
        (
            "                \"daily_loss_reset_at\":   self.daily_loss_reset_at.isoformat() if self.daily_loss_reset_at else None,      # added\n",

            "                \"daily_loss_reset_at\":   self.daily_loss_reset_at.isoformat() if self.daily_loss_reset_at else None,      # added\n"
            "                \"profit_cap_bypassed_today\": self.profit_cap_bypassed_today,  # added\n",

            "persist profit_cap_bypassed_today",
        ),
        (
            "            if _state.get(\"daily_loss_reset_at\"):  # added\n"
            "                self.daily_loss_reset_at = datetime.fromisoformat(_state[\"daily_loss_reset_at\"])\n",

            "            if _state.get(\"daily_loss_reset_at\"):  # added\n"
            "                self.daily_loss_reset_at = datetime.fromisoformat(_state[\"daily_loss_reset_at\"])\n"
            "            if _state.get(\"profit_cap_bypassed_today\") is not None:  # added\n"
            "                self.profit_cap_bypassed_today = bool(_state[\"profit_cap_bypassed_today\"])\n",

            "restore profit_cap_bypassed_today on startup",
        ),
    ]
    patch_file("risk.py", edits, marker="Added. Lets today's profit cap be bypassed for the rest of the")


def patch_telegram_notify_py():
    edits = [
        (
            "def _send_raw(token: str, chat_id: str, text: str) -> bool:\n"
            "    \"\"\"Send a message via Telegram Bot API. Returns True on success.\"\"\"\n"
            "    try:\n"
            "        url  = f\"{TELEGRAM_API}{token}/sendMessage\"\n"
            "        resp = requests.post(url, json={\n"
            "            \"chat_id\":    chat_id,\n"
            "            \"text\":       text,\n"
            "            \"parse_mode\": \"HTML\",\n"
            "        }, timeout=8)\n"
            "        return resp.status_code == 200\n"
            "    except Exception as e:\n"
            "        log.errors.warning(f\"[Telegram] Send failed: {e}\")\n",

            "def _send_raw(token: str, chat_id: str, text: str, keyboard: dict = None) -> bool:\n"
            "    \"\"\"Send a message via Telegram Bot API. Returns True on success.\n"
            "    keyboard added — optional inline keyboard, same as command-reply messages.\"\"\"\n"
            "    try:\n"
            "        url  = f\"{TELEGRAM_API}{token}/sendMessage\"\n"
            "        _payload = {\n"
            "            \"chat_id\":    chat_id,\n"
            "            \"text\":       text,\n"
            "            \"parse_mode\": \"HTML\",\n"
            "        }\n"
            "        if keyboard:  # added\n"
            "            _payload[\"reply_markup\"] = keyboard\n"
            "        resp = requests.post(url, json=_payload, timeout=8)\n"
            "        return resp.status_code == 200\n"
            "    except Exception as e:\n"
            "        log.errors.warning(f\"[Telegram] Send failed: {e}\")\n",

            "add keyboard param to _send_raw",
        ),
        (
            "def send(message: str, key: str = \"general\", rate_limit: int = 0):\n"
            "    \"\"\"\n"
            "    Send a Telegram message. Non-blocking — uses background thread.\n"
            "    key: used for rate limiting (same key won't send twice within rate_limit seconds)\n"
            "    \"\"\"\n"
            "    token, chat_id, enabled = _get_config()\n"
            "    if not enabled:\n"
            "        return\n"
            "\n"
            "    if rate_limit > 0 and _rate_limited(key, rate_limit):\n"
            "        return\n"
            "\n"
            "    threading.Thread(\n"
            "        target=_send_raw, args=(token, chat_id, message), daemon=True\n"
            "    ).start()\n",

            "def send(message: str, key: str = \"general\", rate_limit: int = 0):\n"
            "    \"\"\"\n"
            "    Send a Telegram message. Non-blocking — uses background thread.\n"
            "    key: used for rate limiting (same key won't send twice within rate_limit seconds)\n"
            "    \"\"\"\n"
            "    token, chat_id, enabled = _get_config()\n"
            "    if not enabled:\n"
            "        return\n"
            "\n"
            "    if rate_limit > 0 and _rate_limited(key, rate_limit):\n"
            "        return\n"
            "\n"
            "    threading.Thread(\n"
            "        target=_send_raw, args=(token, chat_id, message), daemon=True\n"
            "    ).start()\n"
            "\n"
            "\n"
            "def send_with_keyboard(message: str, keyboard: dict, key: str = \"general\", rate_limit: int = 0):\n"
            "    \"\"\"Added. Same as send(), but with an inline keyboard attached — for\n"
            "    notifications that need the person to make an actual choice.\"\"\"\n"
            "    token, chat_id, enabled = _get_config()\n"
            "    if not enabled:\n"
            "        return\n"
            "    if rate_limit > 0 and _rate_limited(key, rate_limit):\n"
            "        return\n"
            "    threading.Thread(\n"
            "        target=_send_raw, args=(token, chat_id, message, keyboard), daemon=True\n"
            "    ).start()\n",

            "add send_with_keyboard module-level function",
        ),
        (
            "                 get_symbol_stats_fn: Optional[Callable] = None): # added\n",

            "                 get_symbol_stats_fn: Optional[Callable] = None,  # added\n"
            "                 bypass_profit_cap_fn: Optional[Callable] = None,   # added\n"
            "                 decline_profit_cap_fn: Optional[Callable] = None): # added\n",

            "constructor bypass_profit_cap params",
        ),
        (
            "        self.get_symbol_stats_fn = get_symbol_stats_fn    # added\n",

            "        self.get_symbol_stats_fn = get_symbol_stats_fn    # added\n"
            "        self.bypass_profit_cap_fn = bypass_profit_cap_fn    # added\n"
            "        self.decline_profit_cap_fn = decline_profit_cap_fn  # added\n",

            "store bypass_profit_cap callbacks",
        ),
        (
            "        elif data.startswith(\"dreset:\") and self.reset_daily_loss_fn:  # added\n"
            "            _when = data.split(\":\", 1)[1]\n"
            "            self.reset_daily_loss_fn(_when)\n"
            "            _label = {\"now\": \"immediately\"}.get(_when, f\"in {_when}h\")\n"
            "            if cb_id:\n"
            "                self._answer_callback(cb_id)\n"
            "            if message_id:\n"
            "                self._edit_message(message_id, f\"✅ <b>Daily loss cap will clear {_label}.</b>\", None)\n"
            "            return\n",

            "        elif data.startswith(\"dreset:\") and self.reset_daily_loss_fn:  # added\n"
            "            _when = data.split(\":\", 1)[1]\n"
            "            self.reset_daily_loss_fn(_when)\n"
            "            _label = {\"now\": \"immediately\"}.get(_when, f\"in {_when}h\")\n"
            "            if cb_id:\n"
            "                self._answer_callback(cb_id)\n"
            "            if message_id:\n"
            "                self._edit_message(message_id, f\"✅ <b>Daily loss cap will clear {_label}.</b>\", None)\n"
            "            return\n"
            "        elif data == \"profitcap:continue\" and self.bypass_profit_cap_fn:  # added\n"
            "            self.bypass_profit_cap_fn()\n"
            "            if cb_id:\n"
            "                self._answer_callback(cb_id)\n"
            "            if message_id:\n"
            "                self._edit_message(message_id, \"✅ <b>Continuing to trade for the rest of today.</b>\", None)\n"
            "            return\n"
            "        elif data == \"profitcap:stop\" and self.decline_profit_cap_fn:  # added\n"
            "            self.decline_profit_cap_fn()\n"
            "            if cb_id:\n"
            "                self._answer_callback(cb_id)\n"
            "            if message_id:\n"
            "                self._edit_message(message_id, \"🛑 <b>Stopped for today — today's profit is locked in.</b>\", None)\n"
            "            return\n",

            "callback dispatch for profit cap bypass",
        ),
        (
            "def notify_risk_warning(reason: str):\n",

            "def notify_profit_cap_reached(reason: str, balance: float):\n"
            "    \"\"\"Added. Sent once when the daily profit cap trips, offering an\n"
            "    explicit choice instead of just a notice.\"\"\"\n"
            "    kb = {\n"
            "        \"inline_keyboard\": [\n"
            "            [{\"text\": \"✅ Continue Trading Today\", \"callback_data\": \"profitcap:continue\"}],\n"
            "            [{\"text\": \"🛑 Stop for Today\", \"callback_data\": \"profitcap:stop\"}],\n"
            "        ]\n"
            "    }\n"
            "    msg = (\n"
            "        f\"🎯 <b>DAILY PROFIT TARGET REACHED</b>\\n\"\n"
            "        f\"{DIVIDER}\\n\\n\"\n"
            "        f\"{reason}\\n\\n\"\n"
            "        f\"⚖️ Balance: <b>${balance:,.2f}</b>\\n\\n\"\n"
            "        f\"Lock in today's profit and stop, or keep trading for the rest\\n\"\n"
            "        f\"of today?\"\n"
            "    )\n"
            "    send_with_keyboard(msg, kb, key=\"profit_cap\", rate_limit=60)\n"
            "\n"
            "\n"
            "def notify_risk_warning(reason: str):\n",

            "add notify_profit_cap_reached function",
        ),
    ]
    patch_file("telegram_notify.py", edits, marker="Added. Sent once when the daily profit cap trips, offering an")


def patch_start_command_listener():
    """Separate function — this is exactly the mistake made twice before:
    adding callbacks to the CLASS constructor but not to the separate
    module-level start_command_listener() function bot.py actually calls.
    Doing this explicitly and testing the real call path this time."""
    edits = [
        (
            "                            get_symbol_stats_fn: Optional[Callable] = None): # added\n"
            "    \"\"\"Initializes and starts the Telegram Command Listener.\"\"\"\n"
            "    global _cmd_handler\n"
            "    token, chat_id, enabled = _get_config()\n"
            "    if not enabled:\n"
            "        return\n"
            "    if _cmd_handler is None:\n"
            "        _cmd_handler = TelegramCommandHandler(\n"
            "            token, chat_id, get_trade_context_fn, close_trade_fn, get_dashboard_fn,\n"
            "            pause_fn=pause_fn, resume_fn=resume_fn, get_settings_fn=get_settings_fn,\n"
            "            toggle_scalp_fn=toggle_scalp_fn, toggle_schedule_fn=toggle_schedule_fn,\n"
            "            toggle_pause_fn=toggle_pause_fn,\n"
            "            force_scan_fn=force_scan_fn,\n"
            "            cycle_style_fn=cycle_style_fn,\n"
            "            reset_losses_fn=reset_losses_fn,  # added by fixup\n"
            "            cycle_market_mode_fn=cycle_market_mode_fn,\n"
            "            reset_daily_loss_fn=reset_daily_loss_fn,    # added\n"
            "            exclude_symbol_fn=exclude_symbol_fn,        # added\n"
            "            include_symbol_fn=include_symbol_fn,        # added\n"
            "            get_symbol_stats_fn=get_symbol_stats_fn,    # added\n"
            "        )\n",

            "                            get_symbol_stats_fn: Optional[Callable] = None,  # added\n"
            "                            bypass_profit_cap_fn: Optional[Callable] = None,   # added\n"
            "                            decline_profit_cap_fn: Optional[Callable] = None): # added\n"
            "    \"\"\"Initializes and starts the Telegram Command Listener.\"\"\"\n"
            "    global _cmd_handler\n"
            "    token, chat_id, enabled = _get_config()\n"
            "    if not enabled:\n"
            "        return\n"
            "    if _cmd_handler is None:\n"
            "        _cmd_handler = TelegramCommandHandler(\n"
            "            token, chat_id, get_trade_context_fn, close_trade_fn, get_dashboard_fn,\n"
            "            pause_fn=pause_fn, resume_fn=resume_fn, get_settings_fn=get_settings_fn,\n"
            "            toggle_scalp_fn=toggle_scalp_fn, toggle_schedule_fn=toggle_schedule_fn,\n"
            "            toggle_pause_fn=toggle_pause_fn,\n"
            "            force_scan_fn=force_scan_fn,\n"
            "            cycle_style_fn=cycle_style_fn,\n"
            "            reset_losses_fn=reset_losses_fn,  # added by fixup\n"
            "            cycle_market_mode_fn=cycle_market_mode_fn,\n"
            "            reset_daily_loss_fn=reset_daily_loss_fn,    # added\n"
            "            exclude_symbol_fn=exclude_symbol_fn,        # added\n"
            "            include_symbol_fn=include_symbol_fn,        # added\n"
            "            get_symbol_stats_fn=get_symbol_stats_fn,    # added\n"
            "            bypass_profit_cap_fn=bypass_profit_cap_fn,    # added\n"
            "            decline_profit_cap_fn=decline_profit_cap_fn,  # added\n"
            "        )\n",

            "add bypass_profit_cap params to start_command_listener signature + pass-through",
        ),
    ]
    patch_file("telegram_notify.py", edits, marker="bypass_profit_cap_fn=bypass_profit_cap_fn,    # added")


def patch_bot_py():
    edits = [
        (
            "                        if \"Daily\" in reason and risk_eng.should_notify_daily_cap():  # added by patch v2\n"
            "                            tg.notify_risk_warning(\n"
            "                                f\"{reason} — no more trades today. Scanning continues for tomorrow's setup.\"\n"
            "                            )\n",

            "                        if \"Daily\" in reason and risk_eng.should_notify_daily_cap():  # added by patch v2\n"
            "                            if \"profit target\" in reason.lower():  # added — offer the bypass choice\n"
            "                                tg.notify_profit_cap_reached(reason, risk_eng.balance)\n"
            "                            else:\n"
            "                                tg.notify_risk_warning(\n"
            "                                    f\"{reason} — no more trades today. Scanning continues for tomorrow's setup.\"\n"
            "                                )\n",

            "route profit-cap notification to the new bypass-offer message",
        ),
        (
            "        reset_daily_loss_fn=lambda when: risk_eng.reset_daily_loss(when),  # added\n",

            "        reset_daily_loss_fn=lambda when: risk_eng.reset_daily_loss(when),  # added\n"
            "        bypass_profit_cap_fn=lambda: risk_eng.bypass_profit_cap_today(),  # added\n"
            "        decline_profit_cap_fn=lambda: risk_eng.decline_profit_cap_bypass(),  # added\n",

            "wire bypass_profit_cap callbacks into start_command_listener call",
        ),
        (
            "                elif _cmd == \"reset_losses\":  # added\n"
            "                    _when = str(_cd.get(\"params\", {}).get(\"when\", \"now\"))\n"
            "                    risk_eng.reset_consecutive_losses(_when)\n"
            "                    _console.print(f\"  [cyan]🔁 Consecutive-loss block reset ({_when}) (from dashboard)[/]\")\n",

            "                elif _cmd == \"reset_losses\":  # added\n"
            "                    _when = str(_cd.get(\"params\", {}).get(\"when\", \"now\"))\n"
            "                    risk_eng.reset_consecutive_losses(_when)\n"
            "                    _console.print(f\"  [cyan]🔁 Consecutive-loss block reset ({_when}) (from dashboard)[/]\")\n"
            "                elif _cmd == \"bypass_profit_cap\":  # added\n"
            "                    risk_eng.bypass_profit_cap_today()\n"
            "                    _console.print(f\"  [cyan]🎯 Daily profit cap bypassed for today (from dashboard)[/]\")\n"
            "                elif _cmd == \"decline_profit_cap\":  # added\n"
            "                    risk_eng.decline_profit_cap_bypass()\n"
            "                    _console.print(f\"  [cyan]🛑 Stopped trading for today at the profit cap (from dashboard)[/]\")\n",

            "dashboard command dispatch for bypass_profit_cap / decline_profit_cap",
        ),
    ]
    patch_file("bot.py", edits, marker="Daily profit cap bypassed for today (from dashboard)")


def patch_dashboard_html():
    edits = [
        (
            "          <button onclick=\"sendReset('tomorrow')\" style=\"flex:1;min-width:80px;font-size:11px;padding:8px 6px;border-radius:6px;background:var(--surface2);border:1px solid var(--border2);color:var(--white);cursor:pointer;font-family:inherit\">Tomorrow</button>\n"
            "        </div>\n"
            "      </div>\n"
            "    </div>\n"
            "  </div>\n",

            "          <button onclick=\"sendReset('tomorrow')\" style=\"flex:1;min-width:80px;font-size:11px;padding:8px 6px;border-radius:6px;background:var(--surface2);border:1px solid var(--border2);color:var(--white);cursor:pointer;font-family:inherit\">Tomorrow</button>\n"
            "        </div>\n"
            "      </div>\n"
            "      <div style=\"margin-top:6px;padding-top:10px;border-top:1px solid var(--border2);min-width:0\">\n"
            "        <div style=\"font-size:10px;color:var(--muted);margin-bottom:6px;text-transform:uppercase;letter-spacing:0.06em\">🎯 Daily Profit Cap</div>\n"
            "        <div style=\"display:flex;flex-wrap:wrap;gap:6px;min-width:0\">\n"
            "          <button onclick=\"sendProfitCapChoice('bypass_profit_cap')\" style=\"flex:1;min-width:100px;font-size:11px;padding:8px 6px;border-radius:6px;background:var(--surface2);border:1px solid var(--border2);color:var(--white);cursor:pointer;font-family:inherit\">✅ Continue Today</button>\n"
            "          <button onclick=\"sendProfitCapChoice('decline_profit_cap')\" style=\"flex:1;min-width:100px;font-size:11px;padding:8px 6px;border-radius:6px;background:var(--surface2);border:1px solid var(--border2);color:var(--white);cursor:pointer;font-family:inherit\">🛑 Stop for Today</button>\n"
            "        </div>\n"
            "      </div>\n"
            "    </div>\n"
            "  </div>\n",

            "add profit cap bypass buttons to dashboard settings card",
        ),
        (
            "async function sendReset(when) {\n"
            "  // Added — reset_losses command carries a 'when' param (now/2/6/tomorrow)\n"
            "  const ok = await sendCommand('reset_losses', { when });\n"
            "  const label = {now:'immediately', tomorrow:\"at tomorrow's UTC midnight\"}[when] || `in ${when}h`;\n"
            "  addNotif(ok ? `🔁 Loss block will clear ${label}` : '⚙️ Queued (bot connecting…)', 'info');\n"
            "  setTimeout(() => { if (typeof refreshNow === 'function') refreshNow(); }, 600);\n"
            "}\n",

            "async function sendReset(when) {\n"
            "  // Added — reset_losses command carries a 'when' param (now/2/6/tomorrow)\n"
            "  const ok = await sendCommand('reset_losses', { when });\n"
            "  const label = {now:'immediately', tomorrow:\"at tomorrow's UTC midnight\"}[when] || `in ${when}h`;\n"
            "  addNotif(ok ? `🔁 Loss block will clear ${label}` : '⚙️ Queued (bot connecting…)', 'info');\n"
            "  setTimeout(() => { if (typeof refreshNow === 'function') refreshNow(); }, 600);\n"
            "}\n"
            "\n"
            "async function sendProfitCapChoice(cmd) {\n"
            "  // Added — bypass_profit_cap or decline_profit_cap, no params needed\n"
            "  const ok = await sendCommand(cmd);\n"
            "  const label = cmd === 'bypass_profit_cap' ? '✅ Continuing to trade for the rest of today' : '🛑 Stopped for today — profit locked in';\n"
            "  addNotif(ok ? label : '⚙️ Queued (bot connecting…)', 'info');\n"
            "  setTimeout(() => { if (typeof refreshNow === 'function') refreshNow(); }, 600);\n"
            "}\n",

            "add sendProfitCapChoice JS function",
        ),
    ]
    patch_file("dashboard.html", edits, marker="Daily Profit Cap")


def main():
    print(f"GeeTools Trader profit-cap-bypass patch — running in: {ROOT}\n")

    patch_config_yaml()
    patch_risk_py()
    patch_telegram_notify_py()
    patch_start_command_listener()
    patch_bot_py()
    patch_dashboard_html()

    print("Applied:")
    for f in APPLIED:
        print(f"  ✅ {f}")
    if SKIPPED:
        print("\nSkipped (already patched):")
        for s in SKIPPED:
            print(f"  ⏭  {s}")
    if FAILURES:
        print("\n⚠️  Issues (review manually):")
        for f in FAILURES:
            print(f"  ❌ {f}")
        print(f"\nOriginals were backed up as <file>.bak_{STAMP} before any edits.")
        sys.exit(1)

    print(f"\nAll done. Originals backed up as <file>.bak_{STAMP}.")
    print("Daily profit cap is now a fixed $500 (configurable) with a same-day")
    print("bypass choice on both Telegram and the dashboard.")


if __name__ == "__main__":
    main()
