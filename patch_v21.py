#!/usr/bin/env python3
"""
GeeTools Trader — Fixup patch: restore missing force_scan wiring + finish v21
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Run this from your project folder (the VPS, in this case):

    python apply_patch_v21_fix.py

Root cause of v21's 4 failed edits, confirmed from your actual files: this
VPS's telegram_notify.py and bot.py never got patch v6's Telegram-side
`/scan` / force_scan_fn wiring applied at all (confirmed — `def force_scan`
doesn't exist in bot.py, and the constructor/start_command_listener
signatures stop one parameter short of where v6 and v21 both expected).
v21's callback DISPATCH code (self.cycle_style_fn / self.cycle_market_mode_fn
being *used* in _process_callback) did land correctly — it was only the
code that *defines* those attributes on the object that was missing,
which is exactly the crash risk I flagged: tapping Style/Market Mode in
Telegram would have raised AttributeError.

This patch is structured as independent pieces, each checking itself
separately — so it doesn't matter exactly which combination of previous
patches did or didn't land here; each piece lands if it's missing and
skips harmlessly if it's already there.

What this adds, if missing:
  1. bot.py — the force_scan() function itself (never existed here)
  2. bot.py — force_scan_fn / cycle_style_fn / cycle_market_mode_fn passed
     into tg.start_command_listener(...)
  3. telegram_notify.py — those three params added to the constructor and
     stored as attributes
  4. telegram_notify.py — /scan command routing + its handler method
  5. telegram_notify.py — start_command_listener()'s signature + pass-through
  6. telegram_notify.py — /help text mentions /scan

Every touched file is backed up first as <file>.bak_<timestamp>.
Safe to re-run — each piece is checked independently.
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


def backup(path, tag):
    # Only back up once per file per run, even across multiple pieces
    marker_path = path + f".bak_{STAMP}"
    if not os.path.exists(marker_path):
        shutil.copy2(path, marker_path)


def read(path):
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def write(path, content):
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)


def apply_piece(filename, old, new, marker, label):
    """Each piece is fully independent: checks its OWN marker, applies its
    OWN single edit, skips harmlessly if already present."""
    path = os.path.join(ROOT, filename)
    if not os.path.exists(path):
        FAILURES.append(f"{filename}: file not found")
        return

    content = read(path)
    if marker in content:
        SKIPPED.append(f"{filename}: {label} — already present, skipping")
        return
    if old not in content:
        FAILURES.append(f"{filename}: {label} — anchor not found, skipped")
        return

    backup(path, label)
    write(path, content.replace(old, new, 1))
    APPLIED.append(f"{filename}: {label}")


def main():
    print(f"GeeTools Trader fixup patch — running in: {ROOT}\n")

    # ── Piece 1: bot.py — force_scan() function ─────────────────────────────
    apply_piece(
        "bot.py",
        old=(
            "    tg.start_command_listener(\n"
            "        get_trade_context_fn=_get_trade_context,\n"
            "        close_trade_fn=execute_manual_close,\n"
            "        get_dashboard_fn=storage.get_dashboard,\n"
            "        pause_fn=lambda: risk_eng.set_paused(True),                       # added by patch v3\n"
            "        resume_fn=lambda: risk_eng.set_paused(False),                     # added by patch v3\n"
            "        get_settings_fn=lambda: risk_eng.get_settings(),                  # added by patch v3\n"
            "        toggle_scalp_fn=lambda: risk_eng.set_scalp_enabled(\n"
            "            not bool(getattr(getattr(config, 'scalp', None), 'enabled', False))),\n"
            "        toggle_schedule_fn=lambda: risk_eng.set_schedule_mode(\n"
            "            '24_7' if getattr(getattr(config, 'schedule', None), 'trading_mode', 'day_only') == 'day_only' else 'day_only'),\n"
            "        toggle_pause_fn=lambda: risk_eng.set_paused(not risk_eng.paused),\n"
            "    )\n"
        ),
        new=(
            "    def force_scan():\n"
            "        \"\"\"Restored by fixup patch (originally patch v6). Triggers an\n"
            "        immediate rescan next tick — same effect as the dashboard's Force\n"
            "        Scan button, exposed to Telegram.\"\"\"\n"
            "        nonlocal iteration\n"
            "        iteration = 1\n"
            "        _console.print(\"  [cyan]⚡ Force scan triggered from Telegram[/]\")\n"
            "\n"
            "    tg.start_command_listener(\n"
            "        get_trade_context_fn=_get_trade_context,\n"
            "        close_trade_fn=execute_manual_close,\n"
            "        get_dashboard_fn=storage.get_dashboard,\n"
            "        pause_fn=lambda: risk_eng.set_paused(True),                       # added by patch v3\n"
            "        resume_fn=lambda: risk_eng.set_paused(False),                     # added by patch v3\n"
            "        get_settings_fn=lambda: risk_eng.get_settings(),                  # added by patch v3\n"
            "        toggle_scalp_fn=lambda: risk_eng.set_scalp_enabled(\n"
            "            not bool(getattr(getattr(config, 'scalp', None), 'enabled', False))),\n"
            "        toggle_schedule_fn=lambda: risk_eng.set_schedule_mode(\n"
            "            '24_7' if getattr(getattr(config, 'schedule', None), 'trading_mode', 'day_only') == 'day_only' else 'day_only'),\n"
            "        toggle_pause_fn=lambda: risk_eng.set_paused(not risk_eng.paused),\n"
            "        force_scan_fn=force_scan,                                         # restored by fixup patch\n"
            "        cycle_style_fn=lambda: risk_eng.cycle_trading_style(),            # completes patch v21\n"
            "        cycle_market_mode_fn=lambda: risk_eng.cycle_market_mode(),        # completes patch v21\n"
            "    )\n"
        ),
        marker="def force_scan():",
        label="add force_scan() + wire force_scan_fn/cycle_style_fn/cycle_market_mode_fn into start_command_listener",
    )

    # ── Piece 2: telegram_notify.py — constructor params + attributes ──────
    apply_piece(
        "telegram_notify.py",
        old=(
            "    def __init__(self, token: str, allowed_chat_id: str, get_trade_context_fn: Optional[Callable] = None,\n"
            "                 close_trade_fn: Optional[Callable] = None, get_dashboard_fn: Optional[Callable] = None,\n"
            "                 pause_fn: Optional[Callable] = None, resume_fn: Optional[Callable] = None,\n"
            "                 get_settings_fn: Optional[Callable] = None, toggle_scalp_fn: Optional[Callable] = None,\n"
            "                 toggle_schedule_fn: Optional[Callable] = None, toggle_pause_fn: Optional[Callable] = None):\n"
            "        self.token = token\n"
            "        self.chat_id = str(allowed_chat_id)\n"
            "        self.get_trade_context_fn = get_trade_context_fn\n"
            "        self.close_trade_fn = close_trade_fn\n"
            "        self.get_dashboard_fn = get_dashboard_fn  # added by patch\n"
            "        self.pause_fn = pause_fn                          # added by patch v3\n"
            "        self.resume_fn = resume_fn                        # added by patch v3\n"
            "        self.get_settings_fn = get_settings_fn            # added by patch v3\n"
            "        self.toggle_scalp_fn = toggle_scalp_fn            # added by patch v3\n"
            "        self.toggle_schedule_fn = toggle_schedule_fn      # added by patch v3\n"
            "        self.toggle_pause_fn = toggle_pause_fn            # added by patch v3\n"
        ),
        new=(
            "    def __init__(self, token: str, allowed_chat_id: str, get_trade_context_fn: Optional[Callable] = None,\n"
            "                 close_trade_fn: Optional[Callable] = None, get_dashboard_fn: Optional[Callable] = None,\n"
            "                 pause_fn: Optional[Callable] = None, resume_fn: Optional[Callable] = None,\n"
            "                 get_settings_fn: Optional[Callable] = None, toggle_scalp_fn: Optional[Callable] = None,\n"
            "                 toggle_schedule_fn: Optional[Callable] = None, toggle_pause_fn: Optional[Callable] = None,\n"
            "                 force_scan_fn: Optional[Callable] = None,\n"
            "                 cycle_style_fn: Optional[Callable] = None,\n"
            "                 cycle_market_mode_fn: Optional[Callable] = None):\n"
            "        self.token = token\n"
            "        self.chat_id = str(allowed_chat_id)\n"
            "        self.get_trade_context_fn = get_trade_context_fn\n"
            "        self.close_trade_fn = close_trade_fn\n"
            "        self.get_dashboard_fn = get_dashboard_fn  # added by patch\n"
            "        self.pause_fn = pause_fn                          # added by patch v3\n"
            "        self.resume_fn = resume_fn                        # added by patch v3\n"
            "        self.get_settings_fn = get_settings_fn            # added by patch v3\n"
            "        self.toggle_scalp_fn = toggle_scalp_fn            # added by patch v3\n"
            "        self.toggle_schedule_fn = toggle_schedule_fn      # added by patch v3\n"
            "        self.toggle_pause_fn = toggle_pause_fn            # added by patch v3\n"
            "        self.force_scan_fn = force_scan_fn                # restored by fixup patch\n"
            "        self.cycle_style_fn = cycle_style_fn              # completes patch v21\n"
            "        self.cycle_market_mode_fn = cycle_market_mode_fn  # completes patch v21\n"
        ),
        marker="self.cycle_style_fn = cycle_style_fn              # completes patch v21",
        label="constructor: add force_scan_fn/cycle_style_fn/cycle_market_mode_fn",
    )

    # ── Piece 3: telegram_notify.py — /scan command routing ─────────────────
    apply_piece(
        "telegram_notify.py",
        old=(
            "        elif command == \"/settings\":\n"
            "            self._handle_settings()\n"
        ),
        new=(
            "        elif command == \"/settings\":\n"
            "            self._handle_settings()\n"
            "\n"
            "        elif command == \"/scan\":\n"
            "            self._handle_scan()\n"
        ),
        marker="elif command == \"/scan\":",
        label="/scan command routing",
    )

    # ── Piece 4: telegram_notify.py — _handle_scan() method ─────────────────
    apply_piece(
        "telegram_notify.py",
        old=(
            "    def _handle_settings(self):\n"
            "        self._send_keyboard(self._settings_text(), self._settings_keyboard())\n"
        ),
        new=(
            "    def _handle_settings(self):\n"
            "        self._send_keyboard(self._settings_text(), self._settings_keyboard())\n"
            "\n"
            "    def _handle_scan(self):\n"
            "        \"\"\"Restored by fixup patch (originally patch v6). Triggers an\n"
            "        immediate rescan — same as the dashboard's Force Scan button.\"\"\"\n"
            "        if self.force_scan_fn:\n"
            "            self.force_scan_fn()\n"
            "            self._reply(\"⚡ <b>Force scan triggered.</b> Next tick will rescan all symbols.\")\n"
            "        else:\n"
            "            self._reply(\"⚠️ Force scan not connected.\")\n"
        ),
        marker="def _handle_scan(self):",
        label="_handle_scan() method",
    )

    # ── Piece 5: telegram_notify.py — start_command_listener() signature ───
    apply_piece(
        "telegram_notify.py",
        old=(
            "def start_command_listener(get_trade_context_fn: Optional[Callable] = None, close_trade_fn: Optional[Callable] = None,\n"
            "                            get_dashboard_fn: Optional[Callable] = None, pause_fn: Optional[Callable] = None,\n"
            "                            resume_fn: Optional[Callable] = None, get_settings_fn: Optional[Callable] = None,\n"
            "                            toggle_scalp_fn: Optional[Callable] = None, toggle_schedule_fn: Optional[Callable] = None,\n"
            "                            toggle_pause_fn: Optional[Callable] = None):\n"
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
            "        )\n"
        ),
        new=(
            "def start_command_listener(get_trade_context_fn: Optional[Callable] = None, close_trade_fn: Optional[Callable] = None,\n"
            "                            get_dashboard_fn: Optional[Callable] = None, pause_fn: Optional[Callable] = None,\n"
            "                            resume_fn: Optional[Callable] = None, get_settings_fn: Optional[Callable] = None,\n"
            "                            toggle_scalp_fn: Optional[Callable] = None, toggle_schedule_fn: Optional[Callable] = None,\n"
            "                            toggle_pause_fn: Optional[Callable] = None,\n"
            "                            force_scan_fn: Optional[Callable] = None,\n"
            "                            cycle_style_fn: Optional[Callable] = None,\n"
            "                            cycle_market_mode_fn: Optional[Callable] = None):\n"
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
            "            cycle_market_mode_fn=cycle_market_mode_fn,\n"
            "        )\n"
        ),
        marker="cycle_market_mode_fn=cycle_market_mode_fn,\n        )",
        label="start_command_listener() signature + pass-through",
    )

    # ── Piece 6: telegram_notify.py — /help text mentions /scan (cosmetic) ──
    apply_piece(
        "telegram_notify.py",
        old=(
            "                \"/settings - Tap-to-toggle menu (scalp mode / schedule / pause)\\n\"\n"
        ),
        new=(
            "                \"/settings - Tap-to-toggle menu (scalp mode / schedule / pause)\\n\"\n"
            "                \"/scan - Force an immediate rescan of all symbols\\n\"\n"
        ),
        marker="/scan - Force an immediate rescan of all symbols",
        label="/help text mentions /scan",
    )

    print("Applied:")
    for a in APPLIED:
        print(f"  ✅ {a}")
    if SKIPPED:
        print("\nSkipped (already present):")
        for s in SKIPPED:
            print(f"  ⏭  {s}")
    if FAILURES:
        print("\n⚠️  Issues (review manually):")
        for f in FAILURES:
            print(f"  ❌ {f}")
        sys.exit(1)

    print(f"\nAll done. Backups saved as <file>.bak_{STAMP} (one per touched file).")
    print("Restart the bot, then test /scan and the Style/Market Mode buttons in")
    print("Telegram /settings — both should now actually work instead of erroring.")


if __name__ == "__main__":
    main()
