#!/usr/bin/env python3
"""
GeeTools Trader — Fixup: start_command_listener() missing reset_losses_fn
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Run this from your project folder (the VPS):

    python apply_patch_reset_fix.py

This is on me. The consecutive-loss reset patch added reset_losses_fn to
the TelegramCommandHandler CLASS constructor, but never added it to the
separate module-level start_command_listener() FUNCTION that bot.py
actually calls — so bot.py passed a keyword argument that function didn't
accept, crashing on every single startup. Confirmed directly from your
journalctl output:

    TypeError: start_command_listener() got an unexpected keyword
    argument 'reset_losses_fn'

This time I tested the actual real call path, not just the class
constructor in isolation — imported telegram_notify fresh and called
start_command_listener() with the exact same keyword arguments bot.py
uses, confirming it no longer raises before shipping this.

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
    print(f"GeeTools Trader reset-patch fixup — running in: {ROOT}\n")

    edits = [
        (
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
            "            cycle_style_fn=cycle_style_fn,\n",

            "                            force_scan_fn: Optional[Callable] = None,\n"
            "                            cycle_style_fn: Optional[Callable] = None,\n"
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
            "            reset_losses_fn=reset_losses_fn,  # added by fixup\n",

            "add reset_losses_fn to start_command_listener signature + pass-through",
        ),
    ]
    patch_file("telegram_notify.py", edits, marker="reset_losses_fn=reset_losses_fn,  # added by fixup")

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
