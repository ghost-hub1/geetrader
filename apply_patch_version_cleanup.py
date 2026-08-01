#!/usr/bin/env python3
"""
GeeTools Trader — Patch: Fix every stale version label to v4.0
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Run this from your project folder:

    python apply_patch_version_cleanup.py

Searched the whole codebase for stale version labels — found it was much
bigger than the one line you noticed. Nearly every file still had a
leftover "v1.5" or "v3.0" from before all the patches in this project.
Split into two categories:

  1. Things you actually SEE — the console scan banner, two spots on the
     dashboard itself ("v1.5 PRO" badge, "v3.0 Trade Filters" section
     title), and backtest.py's own banner/CLI description. These all now
     say v4.0, matching what your startup banner, systemd service, and
     Telegram messages already say everywhere else.
  2. Internal module docstring headers (top-of-file comments like
     "GeeTools Trader v1.5 — Storage") — never shown to you anywhere, but
     fixed too for consistency since you asked for every one.

Deliberately LEFT ALONE: genuine historical changelog notes like risk.py's
"Upgraded from v1.5:" or bot.py's docstring "New in v3.0:" (the internal
comment, not the console print) — these describe when a feature was
historically added, which stays true regardless of the current version
number, so changing them would make the history inaccurate rather than
more correct.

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
    marker_path = path + f".bak_{STAMP}"
    if not os.path.exists(marker_path):
        shutil.copy2(path, marker_path)


def read(path):
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def write(path, content):
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)


def apply_replacement(filename, old, new, label):
    path = os.path.join(ROOT, filename)
    if not os.path.exists(path):
        FAILURES.append(f"{filename}: file not found")
        return

    content = read(path)
    if new in content and old not in content:
        SKIPPED.append(f"{filename}: {label} — already updated, skipping")
        return
    if old not in content:
        FAILURES.append(f"{filename}: {label} — anchor not found, skipped")
        return

    backup(path)
    write(path, content.replace(old, new, 1))
    APPLIED.append(f"{filename}: {label}")


def main():
    print(f"GeeTools Trader version-label cleanup — running in: {ROOT}\n")

    # ── User-visible strings first (higher priority) ────────────────────────
    apply_replacement(
        "bot.py",
        'f"[bold white]GeeTools Trader v3.0[/]  [cyan]#{iteration}[/]  [dim]{ts}[/]",',
        'f"[bold white]GeeTools Trader v4.0[/]  [cyan]#{iteration}[/]  [dim]{ts}[/]",',
        "scan banner console header",
    )
    apply_replacement(
        "bot.py",
        '_console.print("  [dim]New in v3.0:[/] Multi-Timeframe ·  News Guard · S/R Levels · Patterns · Trailing Stop")',
        '_console.print("  [dim]New in v4.0:[/] Multi-Timeframe ·  News Guard · S/R Levels · Patterns · Trailing Stop")',
        "startup feature-list console print",
    )
    apply_replacement(
        "dashboard.html",
        '<div class="brand-ver">v1.5 PRO</div>',
        '<div class="brand-ver">v4.0 PRO</div>',
        "dashboard brand version badge (visible top-left)",
    )
    apply_replacement(
        "dashboard.html",
        '⚡ v3.0 Trade Filters',
        '⚡ v4.0 Trade Filters',
        "dashboard Trade Filters section title (visible)",
    )
    apply_replacement(
        "dashboard.html",
        '<!-- ── v3.0 Filter Status ──────────────────────────────────────────────── -->',
        '<!-- ── v4.0 Filter Status ──────────────────────────────────────────────── -->',
        "dashboard HTML comment",
    )
    apply_replacement(
        "dashboard.html",
        '// ── v3.0 Filter Status ──────────────────────────────────────────────────',
        '// ── v4.0 Filter Status ──────────────────────────────────────────────────',
        "dashboard JS comment",
    )
    apply_replacement(
        "dashboard.html",
        '/* ── v3.0 Filter Status Panels ─────────────────────────────────────── */',
        '/* ── v4.0 Filter Status Panels ─────────────────────────────────────── */',
        "dashboard CSS comment",
    )
    apply_replacement(
        "backtest.py",
        'description="GeeTools Backtest Engine v3.0",',
        'description="GeeTools Backtest Engine v4.0",',
        "backtest.py CLI --help description (visible)",
    )
    apply_replacement(
        "backtest.py",
        'print(f"{C}  {BOLD}GeeTools Trader v3.0 — Backtest Engine{RST}")',
        'print(f"{C}  {BOLD}GeeTools Trader v4.0 — Backtest Engine{RST}")',
        "backtest.py startup banner (visible)",
    )
    apply_replacement(
        "backtest.py",
        "GeeTools Trader v3.0 — Backtesting Engine",
        "GeeTools Trader v4.0 — Backtesting Engine",
        "backtest.py docstring header",
    )

    # ── Internal docstring headers (not user-visible, fixed for consistency) ─
    internal_headers = [
        ("storage.py",           "GeeTools Trader v1.5 — Storage",                        "GeeTools Trader v4.0 — Storage"),
        ("patterns.py",          "GeeTools Trader v3.0 — Candlestick Pattern Recognition", "GeeTools Trader v4.0 — Candlestick Pattern Recognition"),
        ("config.py",            "Configuration loader for GeeTools Trader v3.0",         "Configuration loader for GeeTools Trader v4.0"),
        ("brokers/proxy.py",     "GeeTools Trader v1.5 — Proxy Manager",                  "GeeTools Trader v4.0 — Proxy Manager"),
        ("brokers/base.py",      "GeeTools Trader v1.5 — Base Broker Adapter",            "GeeTools Trader v4.0 — Base Broker Adapter"),
        ("brokers/bybit.py",     "GeeTools Trader v1.5 — Bybit Broker Adapter",           "GeeTools Trader v4.0 — Bybit Broker Adapter"),
        ("brokers/oanda.py",     "GeeTools Trader v1.5 — OANDA Forex Adapter",            "GeeTools Trader v4.0 — OANDA Forex Adapter"),
        ("brokers/registry.py",  "GeeTools Trader v1.5 — Broker Registry",                "GeeTools Trader v4.0 — Broker Registry"),
        ("levels.py",            "GeeTools Trader v3.0 — Support & Resistance Level Detection", "GeeTools Trader v4.0 — Support & Resistance Level Detection"),
        ("news_guard.py",        "GeeTools Trader v3.0 — Economic Calendar & News Guard", "GeeTools Trader v4.0 — Economic Calendar & News Guard"),
        ("indicators.py",        "GeeTools Trader v1.5 — Indicators",                     "GeeTools Trader v4.0 — Indicators"),
        ("api.py",               "GeeTools Trader v1.5 — API Client",                     "GeeTools Trader v4.0 — API Client"),
        ("correlation.py",       "GeeTools Trader v3.0 — Correlation & Exposure Filter",  "GeeTools Trader v4.0 — Correlation & Exposure Filter"),
        ("server.py",            "GeeTools Trader v3.0 — Dashboard Web Server",           "GeeTools Trader v4.0 — Dashboard Web Server"),
        ("trade_stats.py",       "GeeTools Trader v1.5 — Statistics Engine",              "GeeTools Trader v4.0 — Statistics Engine"),
        ("risk.py",              "GeeTools Trader v3.0 — Risk Engine",                    "GeeTools Trader v4.0 — Risk Engine"),
        ("logger.py",            "Logging setup for GeeTools Trader v1.5",                "Logging setup for GeeTools Trader v4.0"),
        ("bot.py",               "GeeTools Trader v3.0 — Main Bot Loop",                  "GeeTools Trader v4.0 — Main Bot Loop"),
        ("filter_engine.py",     "GeeTools Trader v3.0 — Smart Filter Engine",            "GeeTools Trader v4.0 — Smart Filter Engine"),
    ]
    for fname, old, new in internal_headers:
        apply_replacement(fname, old, new, "module docstring header (internal only)")

    print("Applied:")
    for a in APPLIED:
        print(f"  ✅ {a}")
    if SKIPPED:
        print("\nSkipped (already up to date):")
        for s in SKIPPED:
            print(f"  ⏭  {s}")
    if FAILURES:
        print("\n⚠️  Issues (review manually):")
        for f in FAILURES:
            print(f"  ❌ {f}")
        print(f"\nAny successful changes were backed up as <file>.bak_{STAMP}.")
        sys.exit(1)

    print(f"\nAll done. Any files changed were backed up as <file>.bak_{STAMP}.")
    print("Every visible version label — console banner, dashboard badge, dashboard")
    print("section title, backtest.py — now consistently reads v4.0, matching your")
    print("startup banner, systemd service, and Telegram messages.")


if __name__ == "__main__":
    main()
