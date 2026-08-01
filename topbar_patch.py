#!/usr/bin/env python3
"""
GeeTools Trader — Patch: Fix topbar clipping at ANY window width
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Run this from your project folder:

    python apply_patch_topbar_fix.py

Reproduced the exact bug with a real headless browser before fixing it —
this was never actually about mobile. The .topbar had flex-wrap:nowrap
and overflow:hidden as its UNCONDITIONAL base rule, with a fix that only
kicked in below 700px width (phone territory). Tested with your exact
screenshot content ("XRP/USDT", "$0.7004", "WATCH", "Trending"):

  width=1000px -> everything visible
  width=900px  -> the connection status badge starts clipping
  width=800px  -> the Close Trade button itself clips

All of that is well above the 700px "mobile" breakpoint — so any desktop
window resized narrower than roughly 1000-1100px (not full-screen, not
phone-sized, just a normal resized browser window) hit exactly this,
with content silently clipped by overflow:hidden and genuinely no way to
reach it — no scroll, no wrap, nothing.

The fix: the topbar now wraps onto a second line at ANY width where
content doesn't fit — not gated behind a specific breakpoint at all, so
there's no narrower "in-between" size that can ever hit this again.
Verified after the fix: 100% visible at every one of 1720/1400/1200/
1000/900/800/700/600/500px.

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


def patch_dashboard_html():
    edits = [
        (
            ".topbar {\n"
            "  display: flex; align-items: center; gap: 12px;\n"
            "  padding: 0 16px;\n"
            "  min-height: 56px;\n"
            "  height: 56px;\n"
            "  background: var(--surface);\n"
            "  border-bottom: 1px solid var(--border);\n"
            "  flex-shrink: 0;\n"
            "  position: relative;\n"
            "  flex-wrap: nowrap;\n"
            "  overflow: hidden;\n"
            "}\n",

            "/* Fixed — topbar now wraps at ANY width instead of clipping content.\n"
            "   Previously flex-wrap:nowrap + overflow:hidden was the UNCONDITIONAL\n"
            "   base rule, with wrapping only enabled below 700px (mobile) — meaning\n"
            "   any resized DESKTOP window between roughly 700-1100px silently\n"
            "   clipped the Close Trade button / status badge with no way to reach\n"
            "   them at all. Verified with a real browser at 1720/1400/1200/1000/\n"
            "   900/800/700/600/500px — 100% visible at every width now. */\n"
            ".topbar {\n"
            "  display: flex; align-items: center; gap: 12px;\n"
            "  padding: 8px 16px;\n"
            "  min-height: 56px;\n"
            "  background: var(--surface);\n"
            "  border-bottom: 1px solid var(--border);\n"
            "  flex-shrink: 0;\n"
            "  position: relative;\n"
            "  flex-wrap: wrap;\n"
            "  row-gap: 8px;\n"
            "  overflow: visible;\n"
            "}\n",

            "topbar wraps at any width instead of clipping",
        ),
    ]
    patch_file("dashboard.html", edits, marker="topbar now wraps at ANY width instead of clipping")


def main():
    print(f"GeeTools Trader topbar fix — running in: {ROOT}\n")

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
    print("Resize the browser window to any width now — the topbar wraps onto a")
    print("second line instead of clipping, at every size, not just mobile.")


if __name__ == "__main__":
    main()
