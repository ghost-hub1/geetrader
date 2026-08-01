#!/usr/bin/env python3
"""
GeeTools Trader — Patch: Settings card buttons robustly width-constrained
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Run this from your project folder:

    python apply_patch_settings_buttons_fix.py

The Settings card's 4 buttons (Style/Schedule/Market/Pause) never had an
explicit width — they inherited the shared .btn class, which sets
`display: inline-flex; white-space: nowrap`. That sizes the button to fit
its own text with zero regard for its container, so it's fragile: it may
happen to fit at a given window width with a given font, but there's
nothing actually constraining it to the panel's ~300px column width.
That's almost certainly why it renders fine in some conditions and clips
in others (font substitution, browser zoom, and OS display scaling all
change real text width without changing the CSS you'd inspect).

The fix: give these 4 buttons an explicit width, force them to wrap
instead of overflowing, and override the inline-flex/nowrap they'd
otherwise inherit — so they're robustly contained regardless of exact
text length, font, or zoom level, not just "happens to fit" at one
specific measurement.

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
    common = (
        "display:block;width:100%;box-sizing:border-box;"
        "white-space:normal;overflow-wrap:break-word;word-break:break-word;"
        "line-height:1.4;"
    )
    edits = [
        (
            "      <button class=\"btn\" onclick=\"sendSetting('cycle_style')\" id=\"btn-style\" "
            "style=\"text-align:left;padding:10px 14px;border-radius:8px;background:var(--surface2);"
            "border:1px solid var(--border2);color:var(--white);cursor:pointer;font-family:inherit;"
            "font-size:12px\">📊 Style: <span id=\"set-style\">—</span> (tap to cycle)</button>\n",

            f"      <button class=\"btn\" onclick=\"sendSetting('cycle_style')\" id=\"btn-style\" "
            f"style=\"text-align:left;padding:10px 14px;border-radius:8px;background:var(--surface2);"
            f"border:1px solid var(--border2);color:var(--white);cursor:pointer;font-family:inherit;"
            f"font-size:12px;{common}\">📊 Style: <span id=\"set-style\">—</span> (tap to cycle)</button>\n",

            "btn-style width fix",
        ),
        (
            "      <button class=\"btn\" onclick=\"sendSetting('cycle_schedule')\" id=\"btn-schedule\" "
            "style=\"text-align:left;padding:10px 14px;border-radius:8px;background:var(--surface2);"
            "border:1px solid var(--border2);color:var(--white);cursor:pointer;font-family:inherit;"
            "font-size:12px\">🕐 Schedule: <span id=\"set-schedule\">—</span> (tap to switch)</button>\n",

            f"      <button class=\"btn\" onclick=\"sendSetting('cycle_schedule')\" id=\"btn-schedule\" "
            f"style=\"text-align:left;padding:10px 14px;border-radius:8px;background:var(--surface2);"
            f"border:1px solid var(--border2);color:var(--white);cursor:pointer;font-family:inherit;"
            f"font-size:12px;{common}\">🕐 Schedule: <span id=\"set-schedule\">—</span> (tap to switch)</button>\n",

            "btn-schedule width fix",
        ),
        (
            "      <button class=\"btn\" onclick=\"sendSetting('cycle_market_mode')\" id=\"btn-market\" "
            "style=\"text-align:left;padding:10px 14px;border-radius:8px;background:var(--surface2);"
            "border:1px solid var(--border2);color:var(--white);cursor:pointer;font-family:inherit;"
            "font-size:12px\">🌐 Market: <span id=\"set-market\">—</span> (tap to cycle)</button>\n",

            f"      <button class=\"btn\" onclick=\"sendSetting('cycle_market_mode')\" id=\"btn-market\" "
            f"style=\"text-align:left;padding:10px 14px;border-radius:8px;background:var(--surface2);"
            f"border:1px solid var(--border2);color:var(--white);cursor:pointer;font-family:inherit;"
            f"font-size:12px;{common}\">🌐 Market: <span id=\"set-market\">—</span> (tap to cycle)</button>\n",

            "btn-market width fix",
        ),
        (
            "      <button class=\"btn\" onclick=\"sendSetting('toggle_pause')\" id=\"btn-pause\" "
            "style=\"text-align:left;padding:10px 14px;border-radius:8px;background:var(--surface2);"
            "border:1px solid var(--border2);color:var(--white);cursor:pointer;font-family:inherit;"
            "font-size:12px\">⏸ Trading: <span id=\"set-pause\">—</span> (tap to toggle)</button>\n",

            f"      <button class=\"btn\" onclick=\"sendSetting('toggle_pause')\" id=\"btn-pause\" "
            f"style=\"text-align:left;padding:10px 14px;border-radius:8px;background:var(--surface2);"
            f"border:1px solid var(--border2);color:var(--white);cursor:pointer;font-family:inherit;"
            f"font-size:12px;{common}\">⏸ Trading: <span id=\"set-pause\">—</span> (tap to toggle)</button>\n",

            "btn-pause width fix",
        ),
        (
            "  <div class=\"card\" id=\"settings-card\">\n"
            "    <div class=\"card-title\">Settings <span style=\"color:var(--muted);font-weight:400;"
            "text-transform:none;letter-spacing:normal;font-size:10px\">(added by patch v21)</span></div>\n"
            "    <div style=\"display:flex;flex-direction:column;gap:8px;margin-bottom:14px\">\n",

            "  <div class=\"card\" id=\"settings-card\" style=\"min-width:0;overflow:hidden\">\n"
            "    <div class=\"card-title\">Settings <span style=\"color:var(--muted);font-weight:400;"
            "text-transform:none;letter-spacing:normal;font-size:10px\">(added by patch v21)</span></div>\n"
            "    <div style=\"display:flex;flex-direction:column;gap:8px;margin-bottom:14px;min-width:0\">\n",

            "settings-card min-width:0 safety net",
        ),
    ]
    patch_file("dashboard.html", edits, marker="overflow-wrap:break-word;word-break:break-word;")


def main():
    print(f"GeeTools Trader settings-buttons fix — running in: {ROOT}\n")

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
    print("Settings buttons now robustly fill their column width and wrap text")
    print("instead of overflowing, regardless of font/zoom/exact window width.")


if __name__ == "__main__":
    main()
