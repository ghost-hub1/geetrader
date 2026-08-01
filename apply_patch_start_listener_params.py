#!/usr/bin/env python3
"""
GeeTools Trader — Fixup: start_command_listener() missing 4 new callbacks
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Run this from your project folder (the VPS):

    python apply_patch_start_listener_params.py

Same category of mistake as before, and I should have caught it the first
time given we'd already hit this exact failure mode once. The daily-reset
patch added reset_daily_loss_fn, exclude_symbol_fn, include_symbol_fn, and
get_symbol_stats_fn to the TelegramCommandHandler CLASS constructor — but
never to the separate module-level start_command_listener() FUNCTION that
bot.py actually calls. Confirmed directly from your traceback:

    TypeError: start_command_listener() got an unexpected keyword
    argument 'reset_daily_loss_fn'

This time I added all four to start_command_listener()'s signature and
pass-through at once, then tested by calling the actual real entry point
with every keyword argument bot.py uses (all 17 of them) — not just
checking the constructor in isolation, which is exactly the gap that
caused the previous version of this bug to slip through.

Every touched file is backed up first as <file>.bak_<timestamp>.
Safe to re-run — already-applied edit is detected and skipped.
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


def main():
    print(f"GeeTools Trader start_command_listener fixup — running in: {ROOT}\n")

    edits = [
        (
            "                            cycle_market_mode_fn: Optional[Callable] = None,\n"
            "                            reset_losses_fn: Optional[Callable] = None):  # added by fixup\n"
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
            "        )\n",

            "                            cycle_market_mode_fn: Optional[Callable] = None,\n"
            "                            reset_losses_fn: Optional[Callable] = None,  # added by fixup\n"
            "                            reset_daily_loss_fn: Optional[Callable] = None,  # added\n"
            "                            exclude_symbol_fn: Optional[Callable] = None,    # added\n"
            "                            include_symbol_fn: Optional[Callable] = None,    # added\n"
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

            "add 4 missing params to start_command_listener signature + pass-through",
        ),
    ]
    patch_file("telegram_notify.py", edits, marker="reset_daily_loss_fn=reset_daily_loss_fn,    # added")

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

    print(f"\nAll done. Original backed up as <file>.bak_{STAMP}.")
    print("Start the bot again: sudo systemctl start geetools")


if __name__ == "__main__":
    main()

