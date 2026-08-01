#!/usr/bin/env python3
"""
GeeTools Trader — Patch v11: Fix mobile page scrolling (content was trapped)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Run this from your project folder, after patches v1-v10:

    python apply_patch_v11.py

FOUND AND VERIFIED WITH A REAL BROWSER: the whole page is built as a fixed
100vh "shell" containing three independently-scrolling columns (panel-left,
panel-center, panel-right) — each column scrolls on its own, and the outer
page itself never scrolls at all. That's a reasonable desktop layout (three
panes side by side, each with its own scrollbar). But patch v10 stacked
those three panels into a single column on mobile — and they stayed
trapped inside that same fixed-height, non-scrolling outer shell. Measured
before this fix: the stacked content was 1288px tall inside a 619px
visible window, with both <body> and .main locked to overflow:hidden — so
that extra 669px of content existed but there was no way to reach it by
scrolling, on any device, at any zoom level.

The fix: on mobile (same breakpoint where columns already stack), the
whole page switches from "fixed shell, independently-scrolling panes" to
plain natural document scrolling — the way every mobile page normally
works. Desktop is untouched; this only applies inside the existing
max-width:1000px mobile query.

Verified with a real headless browser before/after: page scroll is now
possible and reaches the true bottom of the stacked content.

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
            "@media (max-width: 1000px) {\n"
            "  .main { grid-template-columns: 1fr; grid-template-rows: auto; }\n"
            "  /* fixed by patch v10 — these were hidden entirely on mobile; now stacked below\n"
            "     the chart instead, with panel-center reordered to show first */\n"
            "  .panel-left, .panel-right { display:block; max-height:none; overflow:visible; }\n"
            "  .panel-center { order:-1; }\n"
            "  .kpi-strip { grid-template-columns: repeat(2,1fr); }\n"
            "  .topbar { gap:8px; }\n"
            "  .brand-ver, .divider-v { display:none; }\n"
            "  .status-pill { font-size:10px; padding:4px 8px; }\n"
            "}\n",

            "@media (max-width: 1000px) {\n"
            "  /* fixed by patch v11 — the desktop layout is a fixed-100vh shell with three\n"
            "     INDEPENDENTLY scrolling columns and no page scroll at all. Stacking those\n"
            "     columns (patch v10) left them trapped inside that same fixed, non-scrolling\n"
            "     shell — verified with a real browser: 1288px of content inside a 619px\n"
            "     window, no way to reach the rest. This switches mobile to normal page\n"
            "     scrolling instead of trying to preserve three independent scroll panes\n"
            "     stacked on top of each other, which doesn't make sense in one column anyway.\n"
            "  */\n"
            "  html, body { height:auto; overflow-y:auto; overflow-x:hidden; }\n"
            "  .shell { height:auto; min-height:100vh; }\n"
            "  .main { overflow:visible; height:auto; grid-template-columns: 1fr; grid-template-rows: auto; }\n"
            "  .panel { overflow-y:visible; height:auto; }\n"
            "  .panel-left, .panel-right { display:flex; max-height:none; overflow:visible; }\n"
            "  .panel-center { order:-1; }\n"
            "  .kpi-strip { grid-template-columns: repeat(2,1fr); }\n"
            "  .topbar { gap:8px; }\n"
            "  .brand-ver, .divider-v { display:none; }\n"
            "  .status-pill { font-size:10px; padding:4px 8px; }\n"
            "}\n",

            "mobile natural page scroll fix",
        ),
    ]
    patch_file("dashboard.html", edits, marker="the desktop layout is a fixed-100vh shell with three")


def main():
    print(f"GeeTools Trader patch v11 — running in: {ROOT}\n")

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
    print("Reload the dashboard on your phone and try scrolling — the whole page")
    print("should now scroll naturally, all the way to the bottom.")


if __name__ == "__main__":
    main()
