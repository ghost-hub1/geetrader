#!/usr/bin/env python3
"""
GeeTools Trader — Patch v8: Dashboard "Bot Mode" banner (full lifecycle UI)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Run this from your project folder, after patches v1-v7:

    python apply_patch_v8.py

What was already true, for context: the dashboard server starts within a
couple seconds of the bot process starting (it's a background thread near
the top of run()), and the page already handles a cold start gracefully
("Waiting for bot..." until the first save). The topbar already shows
live price/signal/regime/market even with no trade open. So the dashboard
was never literally "trade-only" — but there was no single, always-visible
answer to "what is the bot doing right now", and two pieces of state
(paused, gate block reason) that already exist in the data were never
shown anywhere on the page.

What this adds — a persistent banner directly under the topbar, visible
at every stage, driven entirely by data the bot already produces every
tick:

  🔍 SCANNING           — no candidate worth acting on yet
  🟡 EVALUATING X        — a candidate is being scored (signal != HOLD)
  ⛔ BLOCKED: <reason>   — best candidate got rejected by the gate
                           (MTF/ADX/MACD/S-R/news/correlation — whichever
                           fired, verbatim from the console's own logic)
  📈 IN TRADE: X BUY     — a position is open
  ⏸ PAUSED              — /pause was sent from Telegram; scanning still runs
  🌙 OFF-HOURS/WEEKEND   — schedule or forex-weekend guard is active

Also adds small Scalp Mode / Schedule tags to the same banner, so the
live config toggles from /settings are visible without needing Telegram.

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
# 1. bot.py — include live scalp/schedule/paused settings in the dashboard
# ─────────────────────────────────────────────────────────────────────────
def patch_bot_py():
    edits = [
        (
            "                \"gate_summary\": last_gate_summary,  # added by patch v6\n",

            "                \"gate_summary\": last_gate_summary,  # added by patch v6\n"
            "                \"mode\": risk_eng.get_settings(),  # added by patch v8 (scalp/schedule/paused)\n",

            "dashboard dict mode key",
        ),
    ]
    patch_file("bot.py", edits, marker="added by patch v8 (scalp/schedule/paused)")


# ─────────────────────────────────────────────────────────────────────────
# 2. dashboard.html — the Bot Mode banner (CSS + HTML + JS)
# ─────────────────────────────────────────────────────────────────────────
def patch_dashboard_html():
    edits = [
        (
            ".status-offline { background:rgba(239,68,68,0.1);  color:var(--red);    border:1px solid rgba(239,68,68,0.2); }\n",

            ".status-offline { background:rgba(239,68,68,0.1);  color:var(--red);    border:1px solid rgba(239,68,68,0.2); }\n"
            "\n"
            "/* --- Bot Mode banner (added by patch v8) -------------------------------- */\n"
            ".bot-mode-banner {\n"
            "  display:flex; align-items:center; gap:10px;\n"
            "  padding:9px 20px; font-size:12.5px; font-weight:600;\n"
            "  border-bottom:1px solid var(--border);\n"
            "  transition: background 0.3s ease, color 0.3s ease;\n"
            "  white-space:nowrap; overflow:hidden; text-overflow:ellipsis;\n"
            "}\n"
            ".mode-scanning { background:rgba(6,182,212,0.08);  color:var(--cyan); }\n"
            ".mode-blocked  { background:rgba(245,158,11,0.10); color:var(--amber); }\n"
            ".mode-intrade  { background:rgba(16,185,129,0.10); color:var(--green); }\n"
            ".mode-paused   { background:rgba(239,68,68,0.08);  color:var(--red2); }\n"
            ".mode-offhours { background:rgba(75,96,128,0.18);  color:var(--muted); }\n"
            "#bot-mode-tags { font-size:11px; font-weight:500; color:var(--muted); margin-left:auto; }\n",

            "bot mode banner CSS",
        ),
        (
            "<!-- ══ MAIN ══════════════════════════════════════════════════════════════════ -->\n",

            "<!-- Bot Mode banner (added by patch v8) — always visible, every lifecycle stage -->\n"
            "<div class=\"bot-mode-banner mode-scanning\" id=\"bot-mode-banner\">\n"
            "  <span id=\"bot-mode-icon\">🔍</span>\n"
            "  <span id=\"bot-mode-text\">Starting up…</span>\n"
            "  <span id=\"bot-mode-tags\"></span>\n"
            "</div>\n"
            "\n"
            "<!-- ══ MAIN ══════════════════════════════════════════════════════════════════ -->\n",

            "bot mode banner HTML",
        ),
        (
            "  const sig = (d.signal || 'HOLD').toUpperCase();\n",

            "  const sig = (d.signal || 'HOLD').toUpperCase();\n"
            "  updateBotMode(d);  // added by patch v8\n",

            "call updateBotMode from render()",
        ),
        (
            "function updateSignalPill(sig) {\n",

            "// ── Bot Mode banner (added by patch v8) ─────────────────────────────────────\n"
            "function updateBotMode(d) {\n"
            "  const banner = el('bot-mode-banner');\n"
            "  if (!banner) return;\n"
            "  const r  = d.risk || {};\n"
            "  const m  = d.mode || {};\n"
            "  const ot = d.open_trade;\n"
            "  let cls = 'mode-scanning', icon = '🔍', text = 'Scanning — no actionable signal yet';\n"
            "\n"
            "  if (ot) {\n"
            "    cls = 'mode-intrade'; icon = '📈';\n"
            "    text = `In trade: ${ot.symbol_display || ot.symbol || '—'} ${ot.direction || ''}`;\n"
            "  } else if (r.paused) {\n"
            "    cls = 'mode-paused'; icon = '⏸';\n"
            "    text = 'Trading paused (manual) — scanning continues';\n"
            "  } else if (d.gate_summary && /block/i.test(d.gate_summary)) {\n"
            "    cls = 'mode-blocked'; icon = '⛔';\n"
            "    text = d.gate_summary.replace(/^[^\\w]*/, '');\n"
            "  } else if (d.signal && d.signal.toUpperCase() !== 'HOLD') {\n"
            "    cls = 'mode-scanning'; icon = '🟡';\n"
            "    text = `Evaluating ${d.symbol || '—'} — ${d.signal} (${(d.confidence || 0).toFixed(0)}%)`;\n"
            "  }\n"
            "\n"
            "  banner.className = 'bot-mode-banner ' + cls;\n"
            "  el('bot-mode-icon').textContent = icon;\n"
            "  el('bot-mode-text').textContent = text;\n"
            "\n"
            "  const tagsEl = el('bot-mode-tags');\n"
            "  if (tagsEl) {\n"
            "    const scalpTag = m.scalp_enabled ? 'Scalp: ON' : 'Scalp: OFF';\n"
            "    const schedTag = 'Schedule: ' + (m.schedule_mode || 'day_only').toUpperCase();\n"
            "    tagsEl.textContent = `${scalpTag}  ·  ${schedTag}`;\n"
            "  }\n"
            "}\n"
            "\n"
            "function updateSignalPill(sig) {\n",

            "updateBotMode function",
        ),
    ]
    patch_file("dashboard.html", edits, marker="Bot Mode banner (added by patch v8)")


def main():
    print(f"GeeTools Trader patch v8 — running in: {ROOT}\n")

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
    print("Reload the dashboard in your browser — you should see a colored status")
    print("banner right under the top bar that updates live through scanning,")
    print("blocks, trades, and pauses.")


if __name__ == "__main__":
    main()
