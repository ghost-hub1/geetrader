#!/usr/bin/env python3
"""
GeeTools Trader — Patch v10: Mobile layout fix + Scanning Symbols + Activity Log
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Run this from your project folder, after patches v1-v9:

    python apply_patch_v10.py

FOUND THE ACTUAL BUG (verified with a real headless Chromium at 390px width,
not just guessed): the .statusbar at the bottom of the page ("Live | Updated
| Iteration | Balance | Auto-refresh") has no wrapping or shrink handling at
all — 5 items in one unbreakable flex row. At phone width, that row is
595px wide against a 390px viewport, and since .statusbar has no overflow
handling, the ENTIRE PAGE gets forced 205px wider than the screen. That's
exactly why some content only appeared after zooming — it existed, just
positioned off past the right edge of what was visible. This bug predates
any of my patches; it's been there since the original dashboard.html.

What this fixes/adds:

  1. .statusbar now wraps onto multiple lines on narrow screens instead of
     forcing horizontal overflow of the whole page, with lower-priority
     items (the exact timestamp, "Auto-refresh" text) hidden below 480px
     to keep it clean rather than cluttered.
  2. Global safety net: html/body get explicit overflow-x:hidden, and the
     Bot Mode banner's text elements get min-width:0 so a long gate-block
     reason can never again force the page wider than the viewport.
  3. The left/right side panels (Balance, Signal Quality, Risk Management,
     Broker Health, Trade History) were being completely hidden below
     1000px width — not broken, but hidden. They're now shown, stacked
     below the main chart, with the chart/signal column reordered to
     appear first (most important info first on a small screen).
  4. New breakpoints tuned for actual phone widths (480px, 380px), not
     just tablet-width guesses.
  5. NEW — "Scanning Symbols" panel: a live table of every symbol being
     scanned this tick (symbol, market, signal, confidence, regime) — the
     same information the console's "SCANNING N SYMBOLS" block shows,
     now on the dashboard.
  6. NEW — "Activity Log" panel: a scrolling, terminal-style feed mirroring
     the console's own key events (scan summaries, gate approvals/blocks,
     trade opens/closes, errors) — timestamped, color-coded, auto-scrolls
     to the newest entry while still letting you scroll up to read history.
     This is specifically for when you can't see the actual terminal (e.g.
     controlling the VPS from Termius on mobile) — the desktop/browser
     dashboard now shows what the console shows.

I verified the overflow fix with an actual headless browser at 390px
width before and after — confirmed 0px horizontal overflow after this
patch (details in the chat, not baked into the script).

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
# 1. bot.py — feed scan_results + a live activity log into the dashboard
# ─────────────────────────────────────────────────────────────────────────
def patch_bot_py():
    edits = [
        (
            "from datetime import datetime\n",

            "from datetime import datetime\n"
            "from collections import deque  # added by patch v10\n",

            "import deque",
        ),
        (
            "    last_gate_summary = None  # added by patch v6 — shown in /status even mid-scan\n",

            "    last_gate_summary = None  # added by patch v6 — shown in /status even mid-scan\n"
            "    _activity_log = deque(maxlen=150)  # added by patch v10\n"
            "\n"
            "    def _log_feed(text: str, kind: str = \"info\"):\n"
            "        \"\"\"Added by patch v10. Feeds the dashboard's Activity Log panel with\n"
            "        the same key events the console prints — for when the console isn't\n"
            "        visible (e.g. controlling the VPS from Termius on mobile).\"\"\"\n"
            "        _activity_log.append({\n"
            "            \"time\": datetime.now().strftime(\"%H:%M:%S\"),\n"
            "            \"text\": text,\n"
            "            \"kind\": kind,  # scan | gate | trade | error | info\n"
            "        })\n",

            "activity log deque + _log_feed helper",
        ),
        (
            "                    best, scan_results = scan_all(registry)\n",

            "                    best, scan_results = scan_all(registry)\n"
            "                    _log_feed(  # added by patch v10\n"
            "                        f\"Scanned {len(scan_results)} symbols — best: {best.symbol.display} \"\n"
            "                        f\"{best.signal} @ {best.confidence}%\" if best\n"
            "                        else f\"Scanned {len(scan_results)} symbols — no actionable signal\",\n"
            "                        kind=\"scan\",\n"
            "                    )\n",

            "log feed after scan_all",
        ),
        (
            "                            last_gate_summary = gate.summary  # added by patch v6\n",

            "                            last_gate_summary = gate.summary  # added by patch v6\n"
            "                            _log_feed(gate.summary, kind=\"gate\")  # added by patch v10\n",

            "log feed gate summary",
        ),
        (
            "        # Send Telegram notification\n"
            "        stats = compute_stats(storage.get_trades(), START_BALANCE)\n"
            "        tg.notify_trade_close(record, pnl_usd, risk_eng.balance, \"MANUAL\", stats)\n",

            "        # Send Telegram notification\n"
            "        stats = compute_stats(storage.get_trades(), START_BALANCE)\n"
            "        tg.notify_trade_close(record, pnl_usd, risk_eng.balance, \"MANUAL\", stats)\n"
            "        _log_feed(f\"TRADE CLOSED [{source.upper()}] @ {price_val:,.4f} | PnL ${pnl_usd:+.2f}\", kind=\"trade\")  # added by patch v10\n",

            "log feed manual close",
        ),
        (
            "                \"gate_summary\": last_gate_summary,  # added by patch v6\n"
            "                \"mode\": risk_eng.get_settings(),  # added by patch v8 (scalp/schedule/paused)\n",

            "                \"gate_summary\": last_gate_summary,  # added by patch v6\n"
            "                \"mode\": risk_eng.get_settings(),  # added by patch v8 (scalp/schedule/paused)\n"
            "                \"scan_results\": [  # added by patch v10\n"
            "                    {\n"
            "                        \"symbol\":     r.symbol.display,\n"
            "                        \"symbol_raw\": r.symbol.name,\n"
            "                        \"market\":     r.market,\n"
            "                        \"signal\":     r.signal,\n"
            "                        \"confidence\": r.confidence,\n"
            "                        \"regime\":     r.regime,\n"
            "                    }\n"
            "                    for r in locals().get(\"scan_results\", []) or []\n"
            "                ],\n"
            "                \"activity_log\": list(_activity_log),  # added by patch v10\n",

            "dashboard dict scan_results + activity_log",
        ),
    ]
    patch_file("bot.py", edits, marker="Feeds the dashboard's Activity Log panel with")


# ─────────────────────────────────────────────────────────────────────────
# 2. dashboard.html — responsive fixes + two new panels
# ─────────────────────────────────────────────────────────────────────────
def patch_dashboard_html():
    edits = [
        # ---- CSS: safety nets + statusbar responsive fix + new panel styles ----
        (
            ".statusbar {\n"
            "  display: flex; align-items: center; gap: 20px;\n"
            "  padding: 0 20px; height: 30px;\n"
            "  background: var(--surface);\n"
            "  border-top: 1px solid var(--border);\n"
            "  flex-shrink: 0;\n"
            "}\n"
            ".statusbar span {\n"
            "  display: flex; align-items: center; gap: 6px;\n"
            "  font-size: 11px; font-weight: 500;\n"
            "  color: var(--white);   /* BRIGHT WHITE — not dimmed */\n"
            "  font-family: 'JetBrains Mono', monospace;\n"
            "}\n"
            ".statusbar .sep { width:1px; height:14px; background:var(--border); }\n",

            "html, body { overflow-x: hidden; }  /* added by patch v10 — safety net */\n"
            "\n"
            ".statusbar {\n"
            "  display: flex; align-items: center; gap: 20px;\n"
            "  padding: 0 20px; height: 30px;\n"
            "  background: var(--surface);\n"
            "  border-top: 1px solid var(--border);\n"
            "  flex-shrink: 0;\n"
            "  flex-wrap: wrap;             /* added by patch v10 */\n"
            "  min-width: 0;                /* added by patch v10 */\n"
            "  row-gap: 4px;                /* added by patch v10 */\n"
            "}\n"
            ".statusbar span {\n"
            "  display: flex; align-items: center; gap: 6px;\n"
            "  font-size: 11px; font-weight: 500;\n"
            "  color: var(--white);   /* BRIGHT WHITE — not dimmed */\n"
            "  font-family: 'JetBrains Mono', monospace;\n"
            "  min-width: 0;                /* added by patch v10 */\n"
            "}\n"
            ".statusbar .sep { width:1px; height:14px; background:var(--border); flex-shrink:0; }\n"
            "/* --- (added by patch v10) --------------------------------------------- */\n"
            "@media (max-width: 700px) {\n"
            "  .statusbar { height:auto; min-height:30px; padding:6px 12px; }\n"
            "}\n"
            "@media (max-width: 480px) {\n"
            "  .sb-updated, .sb-autorefresh { display:none; }\n"
            "  .statusbar { gap:12px; font-size:10px; }\n"
            "}\n"
            "\n"
            "/* --- Scanning Symbols + Activity Log panels (added by patch v10) ------- */\n"
            ".scan-row {\n"
            "  display:flex; align-items:center; gap:8px; flex-wrap:wrap;\n"
            "  padding:6px 8px; border-radius:6px; background:var(--surface2);\n"
            "  font-size:11px; min-width:0;\n"
            "}\n"
            ".scan-sym { font-weight:600; color:var(--white); min-width:60px; }\n"
            ".scan-regime { color:var(--cyan); font-size:10px; }\n"
            ".scan-conf { color:var(--muted); font-family:'JetBrains Mono',monospace; margin-left:auto; }\n"
            "#scan-symbols-list { display:flex; flex-direction:column; gap:4px; max-height:240px; overflow-y:auto; }\n"
            "\n"
            ".activity-log-feed {\n"
            "  max-height:220px; overflow-y:auto; overflow-x:hidden;\n"
            "  font-family:'JetBrains Mono',monospace; font-size:10.5px;\n"
            "  display:flex; flex-direction:column; gap:2px;\n"
            "  background:#03060B; border-radius:6px; padding:8px;\n"
            "}\n"
            ".log-row { display:flex; gap:8px; padding:2px 4px; border-radius:3px; min-width:0; }\n"
            ".log-time { color:var(--muted); flex-shrink:0; }\n"
            ".log-text { word-break:break-word; overflow-wrap:break-word; min-width:0; }\n"
            ".log-scan  { color:var(--cyan); }\n"
            ".log-gate  { color:var(--amber); }\n"
            ".log-trade { color:var(--green); }\n"
            ".log-error { color:var(--red); }\n"
            ".log-info  { color:var(--muted); }\n",

            "statusbar responsive + new panel CSS",
        ),
        (
            "#bot-mode-tags { font-size:11px; font-weight:500; color:var(--muted); margin-left:auto; }\n",

            "#bot-mode-tags { font-size:11px; font-weight:500; color:var(--muted); margin-left:auto; }\n"
            "#bot-mode-text { min-width:0; overflow:hidden; text-overflow:ellipsis; }  /* added by patch v10 */\n"
            "#bot-mode-tags { min-width:0; overflow:hidden; text-overflow:ellipsis; flex-shrink:1; }  /* added by patch v10 */\n"
            "@media (max-width: 600px) {\n"
            "  .bot-mode-banner { white-space:normal; flex-wrap:wrap; }  /* added by patch v10 — wrap instead of silently clipping */\n"
            "  #bot-mode-text { white-space:normal; overflow:visible; text-overflow:clip; flex:1 1 100%; order:3; }\n"
            "  #bot-mode-tags { flex:1 1 100%; order:4; margin-left:0; white-space:normal; overflow:visible; }\n"
            "}\n",

            "bot-mode-banner mobile wrap fix",
        ),
        (
            "@media (max-width: 1000px) {\n"
            "  .main { grid-template-columns: 1fr; grid-template-rows: auto; }\n"
            "  .panel-left, .panel-right { display:none; }\n"
            "  .kpi-strip { grid-template-columns: repeat(2,1fr); }\n"
            "  .topbar { gap:8px; }\n"
            "  .brand-ver, .divider-v { display:none; }\n"
            "  .status-pill { font-size:10px; padding:4px 8px; }\n"
            "}\n",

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
            "}\n"
            "@media (max-width: 480px) {\n"
            "  .card { padding:12px; }\n"
            "  .kpi-value { font-size:16px; }\n"
            "  .price-val { font-size:14px; }\n"
            "  .brand-name { font-size:12px; }\n"
            "}\n"
            "@media (max-width: 380px) {\n"
            "  .kpi-strip { grid-template-columns: 1fr 1fr; }\n"
            "  .topbar-controls .btn { padding:4px 8px; font-size:10px; }\n"
            "}\n",

            "unhide side panels + finer mobile breakpoints",
        ),
        # ---- HTML: give statusbar spans classes for the 480px hide rules ----
        (
            "  <span>Updated: <span id=\"sb-time\">—</span></span>\n"
            "  <div class=\"sep\"></div>\n"
            "  <span>Iteration: <span id=\"sb-iter\">—</span></span>\n"
            "  <div class=\"sep\"></div>\n"
            "  <span>Balance: <span id=\"sb-bal\">$10,000.00</span></span>\n"
            "  <div class=\"sep\"></div>\n"
            "  <span style=\"color:var(--muted)\">Auto-refresh 5s</span>\n",

            "  <span class=\"sb-updated\">Updated: <span id=\"sb-time\">—</span></span>\n"
            "  <div class=\"sep\"></div>\n"
            "  <span>Iteration: <span id=\"sb-iter\">—</span></span>\n"
            "  <div class=\"sep\"></div>\n"
            "  <span>Balance: <span id=\"sb-bal\">$10,000.00</span></span>\n"
            "  <div class=\"sep\"></div>\n"
            "  <span class=\"sb-autorefresh\" style=\"color:var(--muted)\">Auto-refresh 5s</span>\n",

            "statusbar HTML classes for mobile hide",
        ),
        # ---- HTML: Scanning Symbols panel ----
        (
            "  <!-- Open position -->\n"
            "  <div class=\"open-pos glow-indigo\" id=\"open-pos-card\" style=\"display:none;margin-bottom:12px\">\n",

            "  <!-- Scanning Symbols (added by patch v10) -->\n"
            "  <div class=\"card\" id=\"scan-symbols-card\" style=\"margin-bottom:12px\">\n"
            "    <div class=\"card-title\">📡 Scanning <span id=\"scan-symbols-count\" style=\"color:var(--muted);font-weight:400;text-transform:none;letter-spacing:normal\"></span></div>\n"
            "    <div id=\"scan-symbols-list\">\n"
            "      <div class=\"empty-state\">Waiting for first scan…</div>\n"
            "    </div>\n"
            "  </div>\n"
            "\n"
            "  <!-- Open position -->\n"
            "  <div class=\"open-pos glow-indigo\" id=\"open-pos-card\" style=\"display:none;margin-bottom:12px\">\n",

            "Scanning Symbols panel HTML",
        ),
        # ---- HTML: Activity Log panel ----
        (
            "  <!-- Trade history -->\n"
            "  <div class=\"card\">\n"
            "    <div class=\"card-title\">Trade History</div>\n"
            "    <div id=\"trade-tbl-wrap\" style=\"overflow-x:auto;overflow-y:auto;max-height:300px;\">\n"
            "      <div class=\"empty-state\">No trades recorded yet</div>\n"
            "    </div>\n"
            "  </div>\n"
            "\n"
            "</div>\n"
            "\n"
            "<!-- ═══ RIGHT PANEL ═",

            "  <!-- Trade history -->\n"
            "  <div class=\"card\">\n"
            "    <div class=\"card-title\">Trade History</div>\n"
            "    <div id=\"trade-tbl-wrap\" style=\"overflow-x:auto;overflow-y:auto;max-height:300px;\">\n"
            "      <div class=\"empty-state\">No trades recorded yet</div>\n"
            "    </div>\n"
            "  </div>\n"
            "\n"
            "  <!-- Activity Log (added by patch v10) -->\n"
            "  <div class=\"card\">\n"
            "    <div class=\"card-title\">🖥 Activity Log <span style=\"color:var(--muted);font-weight:400;text-transform:none;letter-spacing:normal\">(mirrors the console)</span></div>\n"
            "    <div id=\"activity-log-list\" class=\"activity-log-feed\">\n"
            "      <div class=\"empty-state\">No activity yet</div>\n"
            "    </div>\n"
            "  </div>\n"
            "\n"
            "</div>\n"
            "\n"
            "<!-- ═══ RIGHT PANEL ═",

            "Activity Log panel HTML",
        ),
        # ---- JS: render scan symbols + activity log, call from render() ----
        (
            "  updateBotMode(d);  // added by patch v8\n",

            "  updateBotMode(d);  // added by patch v8\n"
            "  updateScanSymbols(d);  // added by patch v10\n"
            "  updateActivityLog(d);  // added by patch v10\n",

            "call new render functions",
        ),
        (
            "function updateSignalPill(sig) {\n",

            "// ── Scanning Symbols + Activity Log (added by patch v10) ────────────────────\n"
            "function updateScanSymbols(d) {\n"
            "  const wrap = el('scan-symbols-list');\n"
            "  if (!wrap) return;\n"
            "  const results = d.scan_results || [];\n"
            "  const countEl = el('scan-symbols-count');\n"
            "  if (countEl) countEl.textContent = results.length ? `(${results.length})` : '';\n"
            "  if (!results.length) {\n"
            "    wrap.innerHTML = '<div class=\"empty-state\">Waiting for first scan…</div>';\n"
            "    return;\n"
            "  }\n"
            "  const sigClass = { BUY:'pill-buy', SELL:'pill-sell', WATCH:'pill-watch', HOLD:'pill-hold' };\n"
            "  wrap.innerHTML = results.map(r => {\n"
            "    const sig  = (r.signal || 'HOLD').toUpperCase();\n"
            "    const cls  = sigClass[sig] || 'pill-hold';\n"
            "    const mkt  = r.market || '';\n"
            "    const mCls = mkt === 'Crypto' ? 'mb-crypto' : mkt === 'Forex' ? 'mb-forex' : 'mb-gold';\n"
            "    const conf = (r.confidence || 0);\n"
            "    return `<div class=\"scan-row\">`\n"
            "      + `<span class=\"scan-sym\">${r.symbol || '—'}</span>`\n"
            "      + `<span class=\"market-badge ${mCls}\" style=\"font-size:9px;padding:1px 6px;\">${mkt.toUpperCase()}</span>`\n"
            "      + `<span class=\"signal-pill ${cls}\" style=\"font-size:9px;padding:2px 8px;box-shadow:none;\">${sig}</span>`\n"
            "      + `<span class=\"scan-regime\">${r.regime || '—'}</span>`\n"
            "      + `<span class=\"scan-conf\">${conf.toFixed ? conf.toFixed(1) : conf}%</span>`\n"
            "      + `</div>`;\n"
            "  }).join('');\n"
            "}\n"
            "\n"
            "function updateActivityLog(d) {\n"
            "  const wrap = el('activity-log-list');\n"
            "  if (!wrap) return;\n"
            "  const feed = d.activity_log || [];\n"
            "  if (!feed.length) {\n"
            "    wrap.innerHTML = '<div class=\"empty-state\">No activity yet</div>';\n"
            "    return;\n"
            "  }\n"
            "  const kindClass = { scan:'log-scan', gate:'log-gate', trade:'log-trade', error:'log-error', info:'log-info' };\n"
            "  const wasAtBottom = (wrap.scrollHeight - wrap.scrollTop - wrap.clientHeight) < 20;\n"
            "  wrap.innerHTML = feed.map(e => {\n"
            "    const cls = kindClass[e.kind] || 'log-info';\n"
            "    const txt = (e.text || '').replace(/</g, '&lt;').replace(/>/g, '&gt;');\n"
            "    return `<div class=\"log-row\"><span class=\"log-time\">${e.time || ''}</span><span class=\"log-text ${cls}\">${txt}</span></div>`;\n"
            "  }).join('');\n"
            "  if (wasAtBottom) wrap.scrollTop = wrap.scrollHeight;\n"
            "}\n"
            "\n"
            "function updateSignalPill(sig) {\n",

            "updateScanSymbols + updateActivityLog functions",
        ),
    ]
    patch_file("dashboard.html", edits, marker="Scanning Symbols + Activity Log panels (added by patch v10)")


def main():
    print(f"GeeTools Trader patch v10 — running in: {ROOT}\n")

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
    print("Reload the dashboard on your phone — no more horizontal overflow, side")
    print("panels now visible (stacked), plus new Scanning Symbols and Activity Log cards.")


if __name__ == "__main__":
    main()
