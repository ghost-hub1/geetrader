#!/usr/bin/env python3
"""
GeeTools Trader — Fixup: trade_stats.py's compute() got renamed by mistake
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Run this from your project folder (the VPS):

    python apply_patch_trade_stats_fix.py

This is entirely on me. The previous patch correctly found your real
compute() function to insert compute_stats_by_symbol() above it — but I'd
fixed the ANCHOR text to match the real function name earlier while
building that patch, and forgot to also fix the matching line at the END
of the replacement text. It still said the old, wrong name. So the patch
found the real function and replaced it with text that renamed it to
compute_stats() instead of leaving it as compute() — which is exactly
what bot.py needs to import, confirmed directly from your traceback:

    ImportError: cannot import name 'compute' from 'trade_stats'

This restores the original function name/signature exactly, with
compute_stats_by_symbol() (the new per-symbol function) still intact
right above it.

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
    print(f"GeeTools Trader trade_stats.py fixup — running in: {ROOT}\n")

    edits = [
        (
            "def compute_stats(trades, start_balance):\n",
            "def compute(trades: List[Dict], start_balance: float) -> Dict:  # fixed by fixup — was wrongly renamed\n",
            "restore original compute() function name/signature",
        ),
    ]
    patch_file("trade_stats.py", edits, marker="def compute(trades: List[Dict], start_balance: float) -> Dict:  # fixed by fixup")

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
