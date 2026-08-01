#!/usr/bin/env python3
"""
GeeTools Trader — Patch v15: Fix stale header when there's no actionable candidate
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Run this from your project folder, after patches v1-v14:

    python apply_patch_v15.py

Confirmed the exact bug from your screenshots: the top bar showed a stale
"SELL" signal with a "BLOCKED by chop: ADX 15.0" gate reason, while the
Scanning panel right below it showed all 5 symbols as WATCH/WATCH/WATCH/
HOLD/HOLD — no SELL anywhere, nothing blocked this tick. Root cause: the
"candidates" list is built by filtering OUT WATCH/HOLD entirely. When
every symbol comes back WATCH/HOLD (like in your screenshot), that list
is empty, so the block that updates price/signal/gate-reason never runs
at all — those fields just stay frozen at whatever they were the last
time some symbol actually had a BUY/SELL signal, however many scans ago
that was.

The fix: when there's no actionable candidate this tick, the dashboard's
display fields (top bar price/signal/confidence, the Bot Mode banner, the
buy/sell score gauges) now update to reflect the top-scoring symbol from
THIS tick's scan — even though it's just WATCH/HOLD and won't be traded —
instead of leaving old BUY/SELL/blocked data on screen. The stale gate
reason is also cleared, since nothing was actually gated this tick.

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


def patch_bot_py():
    edits = [
        (
            "                candidates = sorted(candidates, key=lambda r: r.confidence, reverse=True)\n",

            "                candidates = sorted(candidates, key=lambda r: r.confidence, reverse=True)\n"
            "\n"
            "                if not candidates and scan_results:\n"
            "                    # Added by patch v15 — no actionable candidate this tick, but keep\n"
            "                    # the dashboard's header/mode-banner/signal-gauges consistent with\n"
            "                    # the freshest scan instead of showing a stale BUY/SELL/blocked\n"
            "                    # reading left over from whenever a candidate last WAS actionable.\n"
            "                    _top = max(scan_results, key=lambda r: r.confidence)\n"
            "                    best  = _top  # safe — candidates is empty, so no trade opens this tick regardless\n"
            "                    price = _top.price\n"
            "                    ind   = _top.indicators\n"
            "                    sig   = compute_signal(\n"
            "                        _top.indicators, detect_regime(_top.indicators),\n"
            "                        symbol=_top.symbol.name, candles=_to_dicts(_top.candles)\n"
            "                    )\n"
            "                    last_gate_summary = None  # nothing was actually gated this tick\n",

            "reset display fields when no actionable candidate",
        ),
    ]
    patch_file("bot.py", edits, marker="no actionable candidate this tick, but keep")


def main():
    print(f"GeeTools Trader patch v15 — running in: {ROOT}\n")

    patch_bot_py()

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
    print("Reload the dashboard during a quiet (all-WATCH/HOLD) scan — the header,")
    print("mode banner, and buy/sell gauges should now match the Scanning list below,")
    print("not show an old blocked BUY/SELL reading from several scans ago.")


if __name__ == "__main__":
    main()
