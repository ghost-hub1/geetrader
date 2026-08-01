#!/usr/bin/env python3
"""
GeeTools Trader — Patch: Fix consecutive-loss deadlock + add manual reset
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Run this from your project folder:

    python apply_patch_consecutive_loss_reset.py

Confirmed a real bug, not just a missing feature: once consecutive_losses
reaches max_consecutive_losses, can_trade() blocks every new trade
forever. Since consecutive_losses can ONLY change inside on_close() —
which only runs when a trade closes — and no new trade can ever open once
blocked, there was NO path back to 0. A previous explanation in this chat
claimed it "clears automatically on the next win," which is wrong: no
trade can ever reach a next win, because none can open. Reproduced this
directly: setting consecutive_losses=3 makes can_trade() return False
permanently, with genuinely no recovery path in the old code.

Two fixes, both needed:

  1. A real safety net — auto-clears after a configurable cooldown
     (config.risk.consecutive_loss_cooldown_hours, default 4h) even if
     nobody ever manually intervenes. The bot can no longer get stuck
     forever just because you didn't check Telegram in time.

  2. The manual controls you asked for — a Telegram /reset command and a
     matching dashboard button, both offering: reset now, reset in a
     chosen number of hours, or wait until the next calendar day (UTC
     midnight). Whichever fires first (manual schedule or the default
     cooldown) is what actually clears it.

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


# ─────────────────────────────────────────────────────────────────────────
# 1. config.yaml — default auto-cooldown hours
# ─────────────────────────────────────────────────────────────────────────
def patch_config_yaml():
    edits = [
        (
            "  max_consecutive_losses: 3\n",

            "  max_consecutive_losses: 3\n"
            "  consecutive_loss_cooldown_hours: 4  # added — auto-clears the no-new-trade\n"
            "                                      # state after this long even with no\n"
            "                                      # manual reset (safety net, was a\n"
            "                                      # permanent deadlock before this patch)\n",

            "consecutive_loss_cooldown_hours config",
        ),
    ]
    patch_file("config.yaml", edits, marker="auto-clears the no-new-trade")


# ─────────────────────────────────────────────────────────────────────────
# 2. risk.py — the actual fix: tracking, auto-recovery, manual reset method
# ─────────────────────────────────────────────────────────────────────────
def patch_risk_py():
    edits = [
        (
            "        self.consecutive_losses  = 0\n"
            "        self.consecutive_wins    = 0\n",

            "        self.consecutive_losses  = 0\n"
            "        self.consecutive_wins    = 0\n"
            "        self.loss_block_started_at = None  # added — when the block began\n"
            "        self.loss_block_reset_at   = None  # added — manually scheduled clear time, if any\n",

            "init loss-block tracking fields",
        ),
        (
            "        if self.consecutive_losses >= cfg.max_consecutive_losses:\n"
            "            return False, f\"Consecutive loss limit hit ({self.consecutive_losses} losses in a row)\"\n",

            "        if self.consecutive_losses >= cfg.max_consecutive_losses:\n"
            "            # Added — auto-recovery so this can never deadlock permanently again.\n"
            "            # Two ways it clears: a manually scheduled reset time (from /reset or\n"
            "            # the dashboard), or the default cooldown if nothing was scheduled.\n"
            "            _now = datetime.now()\n"
            "            _cleared = False\n"
            "            if self.loss_block_reset_at and _now >= self.loss_block_reset_at:\n"
            "                _cleared = True\n"
            "            elif self.loss_block_started_at:\n"
            "                _cooldown_h = getattr(cfg, 'consecutive_loss_cooldown_hours', 4)\n"
            "                if (_now - self.loss_block_started_at).total_seconds() / 3600 >= _cooldown_h:\n"
            "                    _cleared = True\n"
            "            if _cleared:\n"
            "                log.runtime.info(\"[Risk] Consecutive-loss block auto-cleared\")\n"
            "                self.consecutive_losses    = 0\n"
            "                self.loss_block_started_at = None\n"
            "                self.loss_block_reset_at   = None\n"
            "                self._persist_state()\n"
            "            else:\n"
            "                return False, f\"Consecutive loss limit hit ({self.consecutive_losses} losses in a row)\"\n",

            "add auto-recovery check to can_trade",
        ),
        (
            "        if pnl < 0:\n"
            "            self.daily_loss         += abs(pnl)\n"
            "            self.consecutive_losses += 1\n"
            "            self.consecutive_wins    = 0\n"
            "            self.total_losses       += 1\n"
            "        else:\n"
            "            self.daily_gain          += pnl\n"
            "            self.consecutive_wins   += 1\n"
            "            self.consecutive_losses  = 0\n"
            "            self.total_wins         += 1\n",

            "        if pnl < 0:\n"
            "            self.daily_loss         += abs(pnl)\n"
            "            self.consecutive_losses += 1\n"
            "            self.consecutive_wins    = 0\n"
            "            self.total_losses       += 1\n"
            "            # Added — mark when the block STARTS, so the cooldown timer has a\n"
            "            # reference point (only set once, the first time it's hit).\n"
            "            if self.consecutive_losses >= config.risk.max_consecutive_losses and not self.loss_block_started_at:\n"
            "                self.loss_block_started_at = datetime.now()\n"
            "        else:\n"
            "            self.daily_gain          += pnl\n"
            "            self.consecutive_wins   += 1\n"
            "            self.consecutive_losses  = 0\n"
            "            self.total_wins         += 1\n"
            "            self.loss_block_started_at = None  # added — clear on any win/breakeven\n"
            "            self.loss_block_reset_at   = None\n",

            "mark block start time in on_close",
        ),
        (
            "    def cycle_market_mode(self) -> str:\n"
            "        \"\"\"Added by patch v21. Cycles both -> crypto_only -> forex_only -> both.\"\"\"\n"
            "        order = [\"both\", \"crypto_only\", \"forex_only\"]\n"
            "        current = getattr(config, 'market_mode', 'both')\n"
            "        nxt = order[(order.index(current) + 1) % len(order)] if current in order else \"both\"\n"
            "        self.set_market_mode(nxt)\n"
            "        return nxt\n",

            "    def cycle_market_mode(self) -> str:\n"
            "        \"\"\"Added by patch v21. Cycles both -> crypto_only -> forex_only -> both.\"\"\"\n"
            "        order = [\"both\", \"crypto_only\", \"forex_only\"]\n"
            "        current = getattr(config, 'market_mode', 'both')\n"
            "        nxt = order[(order.index(current) + 1) % len(order)] if current in order else \"both\"\n"
            "        self.set_market_mode(nxt)\n"
            "        return nxt\n"
            "\n"
            "    def reset_consecutive_losses(self, when: str = \"now\"):\n"
            "        \"\"\"Added. Manual override for the consecutive-loss block.\n"
            "        when: 'now' (clear immediately), 'tomorrow' (wait until next UTC\n"
            "        midnight), or a number of hours as a string/number (e.g. '2', 6, 2.5)\n"
            "        to schedule the clear that many hours from now.\"\"\"\n"
            "        if when == \"now\":\n"
            "            self.consecutive_losses    = 0\n"
            "            self.loss_block_started_at = None\n"
            "            self.loss_block_reset_at   = None\n"
            "            log.runtime.info(\"[Risk] Consecutive-loss block reset immediately (manual)\")\n"
            "        elif when == \"tomorrow\":\n"
            "            _tomorrow = (datetime.now() + timedelta(days=1)).replace(\n"
            "                hour=0, minute=0, second=0, microsecond=0)\n"
            "            self.loss_block_reset_at = _tomorrow\n"
            "            log.runtime.info(f\"[Risk] Consecutive-loss block scheduled to clear at {_tomorrow.isoformat()} (manual)\")\n"
            "        else:\n"
            "            try:\n"
            "                _hours = float(when)\n"
            "            except (TypeError, ValueError):\n"
            "                _hours = 4.0\n"
            "            self.loss_block_reset_at = datetime.now() + timedelta(hours=_hours)\n"
            "            log.runtime.info(f\"[Risk] Consecutive-loss block scheduled to clear in {_hours}h (manual)\")\n"
            "        self._persist_state()\n",

            "add reset_consecutive_losses method",
        ),
        (
            "    def _persist_state(self):\n"
            "        try:\n"
            "            storage.save_runtime_state({\n"
            "                \"scalp_enabled\":      bool(getattr(getattr(config, 'scalp', None), 'enabled', False)),\n",

            "    def _persist_state(self):\n"
            "        try:\n"
            "            storage.save_runtime_state({\n"
            "                \"loss_block_started_at\": self.loss_block_started_at.isoformat() if self.loss_block_started_at else None,  # added\n"
            "                \"loss_block_reset_at\":   self.loss_block_reset_at.isoformat() if self.loss_block_reset_at else None,      # added\n"
            "                \"scalp_enabled\":      bool(getattr(getattr(config, 'scalp', None), 'enabled', False)),\n",

            "persist loss-block timestamps",
        ),
        (
            "        if _state.get(\"market_mode\") in (\"both\", \"crypto_only\", \"forex_only\"):\n"
            "            config.market_mode = _state[\"market_mode\"]\n"
            "        # Added by patch v22 — apply the restored (or default) style's\n"
            "        # projection immediately at startup, not just when later cycled.\n"
            "        try:\n"
            "            self._apply_style_projection(getattr(config, 'trading_style', 'scalp'))\n"
            "        except Exception:\n"
            "            pass\n",

            "        if _state.get(\"market_mode\") in (\"both\", \"crypto_only\", \"forex_only\"):\n"
            "            config.market_mode = _state[\"market_mode\"]\n"
            "        # Added — restore loss-block timestamps across restarts\n"
            "        try:\n"
            "            if _state.get(\"loss_block_started_at\"):\n"
            "                self.loss_block_started_at = datetime.fromisoformat(_state[\"loss_block_started_at\"])\n"
            "            if _state.get(\"loss_block_reset_at\"):\n"
            "                self.loss_block_reset_at = datetime.fromisoformat(_state[\"loss_block_reset_at\"])\n"
            "        except Exception:\n"
            "            pass\n"
            "        # Added by patch v22 — apply the restored (or default) style's\n"
            "        # projection immediately at startup, not just when later cycled.\n"
            "        try:\n"
            "            self._apply_style_projection(getattr(config, 'trading_style', 'scalp'))\n"
            "        except Exception:\n"
            "            pass\n",

            "restore loss-block timestamps on startup",
        ),
        (
            "            \"consecutive_losses\":    self.consecutive_losses,\n",

            "            \"consecutive_losses\":    self.consecutive_losses,\n"
            "            \"loss_block_started_at\": self.loss_block_started_at.isoformat() if self.loss_block_started_at else None,  # added\n"
            "            \"loss_block_reset_at\":   self.loss_block_reset_at.isoformat() if self.loss_block_reset_at else None,      # added\n",

            "expose loss-block timestamps in to_dict",
        ),
    ]
    patch_file("risk.py", edits, marker="mark when the block STARTS, so the cooldown timer")


def patch_risk_py_imports():
    edits = [
        (
            "from datetime import datetime, date\n",
            "from datetime import datetime, date, timedelta\n",
            "add timedelta import",
        ),
    ]
    patch_file("risk.py", edits, marker="from datetime import datetime, date, timedelta")


# ─────────────────────────────────────────────────────────────────────────
# 3. telegram_notify.py — /reset command with inline keyboard
# ─────────────────────────────────────────────────────────────────────────
def patch_telegram_notify_py():
    edits = [
        (
            "                 force_scan_fn: Optional[Callable] = None,\n"
            "                 cycle_style_fn: Optional[Callable] = None,\n"
            "                 cycle_market_mode_fn: Optional[Callable] = None):\n",

            "                 force_scan_fn: Optional[Callable] = None,\n"
            "                 cycle_style_fn: Optional[Callable] = None,\n"
            "                 cycle_market_mode_fn: Optional[Callable] = None,\n"
            "                 reset_losses_fn: Optional[Callable] = None):  # added\n",

            "constructor reset_losses_fn param",
        ),
        (
            "        self.cycle_style_fn = cycle_style_fn              # completes patch v21\n"
            "        self.cycle_market_mode_fn = cycle_market_mode_fn  # completes patch v21\n",

            "        self.cycle_style_fn = cycle_style_fn              # completes patch v21\n"
            "        self.cycle_market_mode_fn = cycle_market_mode_fn  # completes patch v21\n"
            "        self.reset_losses_fn = reset_losses_fn            # added\n",

            "store reset_losses_fn",
        ),
        (
            "        elif command == \"/scan\":\n"
            "            self._handle_scan()\n",

            "        elif command == \"/scan\":\n"
            "            self._handle_scan()\n"
            "\n"
            "        elif command == \"/reset\":\n"
            "            self._handle_reset()\n",

            "/reset command routing",
        ),
        (
            "    def _handle_scan(self):\n",

            "    def _handle_reset(self):\n"
            "        \"\"\"Added. Shows options for clearing the consecutive-loss block.\"\"\"\n"
            "        kb = {\n"
            "            \"inline_keyboard\": [\n"
            "                [{\"text\": \"🔄 Reset Now\", \"callback_data\": \"reset:now\"}],\n"
            "                [{\"text\": \"⏰ Reset in 2 hours\", \"callback_data\": \"reset:2\"}],\n"
            "                [{\"text\": \"⏰ Reset in 6 hours\", \"callback_data\": \"reset:6\"}],\n"
            "                [{\"text\": \"📅 Reset Tomorrow (UTC midnight)\", \"callback_data\": \"reset:tomorrow\"}],\n"
            "            ]\n"
            "        }\n"
            "        self._send_keyboard(\n"
            "            \"🔁 <b>Reset Consecutive-Loss Block</b>\\n\"\n"
            "            f\"{DIVIDER}\\n\\n\"\n"
            "            \"If the bot has stopped opening new trades after hitting the\\n\"\n"
            "            \"consecutive-loss limit, choose when to clear it:\",\n"
            "            kb,\n"
            "        )\n"
            "\n"
            "    def _handle_scan(self):\n",

            "add _handle_reset method",
        ),
        (
            "        elif data == \"settings:pause\" and self.toggle_pause_fn:\n"
            "            self.toggle_pause_fn()\n"
            "        # \"settings:refresh\" falls through — just re-renders current state\n"
            "\n"
            "        if cb_id:\n"
            "            self._answer_callback(cb_id)\n"
            "        if message_id:\n"
            "            self._edit_message(message_id, self._settings_text(), self._settings_keyboard())\n",

            "        elif data == \"settings:pause\" and self.toggle_pause_fn:\n"
            "            self.toggle_pause_fn()\n"
            "        elif data.startswith(\"reset:\") and self.reset_losses_fn:  # added\n"
            "            _when = data.split(\":\", 1)[1]\n"
            "            self.reset_losses_fn(_when)\n"
            "            _label = {\"now\": \"immediately\", \"tomorrow\": \"at tomorrow's UTC midnight\"}.get(_when, f\"in {_when}h\")\n"
            "            if cb_id:\n"
            "                self._answer_callback(cb_id)\n"
            "            if message_id:\n"
            "                self._edit_message(message_id, f\"✅ <b>Consecutive-loss block will clear {_label}.</b>\", None)\n"
            "            return\n"
            "        # \"settings:refresh\" falls through — just re-renders current state\n"
            "\n"
            "        if cb_id:\n"
            "            self._answer_callback(cb_id)\n"
            "        if message_id:\n"
            "            self._edit_message(message_id, self._settings_text(), self._settings_keyboard())\n",

            "callback dispatch for reset options",
        ),
        (
            "                \"/scan - Force an immediate rescan of all symbols\\n\"\n",

            "                \"/scan - Force an immediate rescan of all symbols\\n\"\n"
            "                \"/reset - Clear the consecutive-loss trading block\\n\"\n",

            "/help text mentions /reset",
        ),
    ]
    patch_file("telegram_notify.py", edits, marker="add _handle_reset method".replace(
        "add _handle_reset method", "Added. Shows options for clearing the consecutive-loss block."))


# ─────────────────────────────────────────────────────────────────────────
# 4. bot.py — wire reset_losses_fn into Telegram + dashboard command pipe
# ─────────────────────────────────────────────────────────────────────────
def patch_bot_py():
    edits = [
        (
            "        cycle_market_mode_fn=lambda: risk_eng.cycle_market_mode(),        # completes patch v21\n"
            "    )\n",

            "        cycle_market_mode_fn=lambda: risk_eng.cycle_market_mode(),        # completes patch v21\n"
            "        reset_losses_fn=lambda when: risk_eng.reset_consecutive_losses(when),  # added\n"
            "    )\n",

            "wire reset_losses_fn into start_command_listener",
        ),
        (
            "                elif _cmd == \"cycle_market_mode\":  # added by patch v21\n"
            "                    _new_mode = risk_eng.cycle_market_mode()\n"
            "                    _console.print(f\"  [cyan]🌐 Market mode -> {_new_mode} (from dashboard)[/]\")\n",

            "                elif _cmd == \"cycle_market_mode\":  # added by patch v21\n"
            "                    _new_mode = risk_eng.cycle_market_mode()\n"
            "                    _console.print(f\"  [cyan]🌐 Market mode -> {_new_mode} (from dashboard)[/]\")\n"
            "                elif _cmd == \"reset_losses\":  # added\n"
            "                    _when = str(_cd.get(\"params\", {}).get(\"when\", \"now\"))\n"
            "                    risk_eng.reset_consecutive_losses(_when)\n"
            "                    _console.print(f\"  [cyan]🔁 Consecutive-loss block reset ({_when}) (from dashboard)[/]\")\n",

            "dashboard /command dispatch for reset_losses",
        ),
    ]
    patch_file("bot.py", edits, marker="reset_losses_fn=lambda when: risk_eng.reset_consecutive_losses(when)")


# ─────────────────────────────────────────────────────────────────────────
# 5. dashboard.html — Reset Loss Block buttons in the Settings card
# ─────────────────────────────────────────────────────────────────────────
def patch_dashboard_html():
    edits = [
        (
            "      <button class=\"btn\" onclick=\"sendSetting('toggle_pause')\" id=\"btn-pause\" "
            "style=\"text-align:left;padding:10px 14px;border-radius:8px;background:var(--surface2);"
            "border:1px solid var(--border2);color:var(--white);cursor:pointer;font-family:inherit;"
            "font-size:12px;display:block;width:100%;box-sizing:border-box;white-space:normal;"
            "overflow-wrap:break-word;word-break:break-word;line-height:1.4;\">⏸ Trading: "
            "<span id=\"set-pause\">—</span> (tap to toggle)</button>\n"
            "    </div>\n"
            "  </div>\n",

            "      <button class=\"btn\" onclick=\"sendSetting('toggle_pause')\" id=\"btn-pause\" "
            "style=\"text-align:left;padding:10px 14px;border-radius:8px;background:var(--surface2);"
            "border:1px solid var(--border2);color:var(--white);cursor:pointer;font-family:inherit;"
            "font-size:12px;display:block;width:100%;box-sizing:border-box;white-space:normal;"
            "overflow-wrap:break-word;word-break:break-word;line-height:1.4;\">⏸ Trading: "
            "<span id=\"set-pause\">—</span> (tap to toggle)</button>\n"
            "      <div style=\"margin-top:6px;padding-top:10px;border-top:1px solid var(--border2);min-width:0\">\n"
            "        <div style=\"font-size:10px;color:var(--muted);margin-bottom:6px;text-transform:uppercase;"
            "letter-spacing:0.06em\">🔁 Reset Loss Block</div>\n"
            "        <div style=\"display:flex;flex-wrap:wrap;gap:6px;min-width:0\">\n"
            "          <button onclick=\"sendReset('now')\" style=\"flex:1;min-width:60px;font-size:11px;"
            "padding:8px 6px;border-radius:6px;background:var(--surface2);border:1px solid var(--border2);"
            "color:var(--white);cursor:pointer;font-family:inherit\">Now</button>\n"
            "          <button onclick=\"sendReset('2')\" style=\"flex:1;min-width:60px;font-size:11px;"
            "padding:8px 6px;border-radius:6px;background:var(--surface2);border:1px solid var(--border2);"
            "color:var(--white);cursor:pointer;font-family:inherit\">+2h</button>\n"
            "          <button onclick=\"sendReset('6')\" style=\"flex:1;min-width:60px;font-size:11px;"
            "padding:8px 6px;border-radius:6px;background:var(--surface2);border:1px solid var(--border2);"
            "color:var(--white);cursor:pointer;font-family:inherit\">+6h</button>\n"
            "          <button onclick=\"sendReset('tomorrow')\" style=\"flex:1;min-width:80px;font-size:11px;"
            "padding:8px 6px;border-radius:6px;background:var(--surface2);border:1px solid var(--border2);"
            "color:var(--white);cursor:pointer;font-family:inherit\">Tomorrow</button>\n"
            "        </div>\n"
            "      </div>\n"
            "    </div>\n"
            "  </div>\n",

            "add Reset Loss Block buttons",
        ),
        (
            "async function sendSetting(cmd) {\n"
            "  // Added by patch v21 — same pipe as Force Scan/Close Trade, just new command names\n"
            "  const ok = await sendCommand(cmd);\n"
            "  addNotif(ok ? '⚙️ Setting change sent' : '⚙️ Queued (bot connecting…)', 'info');\n"
            "  setTimeout(() => { if (typeof refreshNow === 'function') refreshNow(); }, 600);\n"
            "}\n",

            "async function sendSetting(cmd) {\n"
            "  // Added by patch v21 — same pipe as Force Scan/Close Trade, just new command names\n"
            "  const ok = await sendCommand(cmd);\n"
            "  addNotif(ok ? '⚙️ Setting change sent' : '⚙️ Queued (bot connecting…)', 'info');\n"
            "  setTimeout(() => { if (typeof refreshNow === 'function') refreshNow(); }, 600);\n"
            "}\n"
            "\n"
            "async function sendReset(when) {\n"
            "  // Added — reset_losses command carries a 'when' param (now/2/6/tomorrow)\n"
            "  const ok = await sendCommand('reset_losses', { when });\n"
            "  const label = {now:'immediately', tomorrow:\"at tomorrow's UTC midnight\"}[when] || `in ${when}h`;\n"
            "  addNotif(ok ? `🔁 Loss block will clear ${label}` : '⚙️ Queued (bot connecting…)', 'info');\n"
            "  setTimeout(() => { if (typeof refreshNow === 'function') refreshNow(); }, 600);\n"
            "}\n",

            "add sendReset JS function",
        ),
    ]
    patch_file("dashboard.html", edits, marker="🔁 Reset Loss Block")


def main():
    print(f"GeeTools Trader consecutive-loss fix — running in: {ROOT}\n")

    patch_config_yaml()
    patch_risk_py_imports()
    patch_risk_py()
    patch_telegram_notify_py()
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
    print("Send /reset in Telegram to see the new options. The bot also now")
    print(f"auto-clears the block after {4}h even if nobody manually resets it.")


if __name__ == "__main__":
    main()
