#!/usr/bin/env python3
"""
GeeTools Trader — Patch v9: Animated Bot Mode banner
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Run this from your project folder, after patches v1-v8 (needs v8's Bot Mode
banner to already exist):

    python apply_patch_v9.py

Layers continuous CSS animation on top of the v8 banner — doesn't touch
the 5-second poll cadence at all (setInterval(load, 5000) is untouched).
The animations run independently and continuously via CSS, so the banner
feels alive between polls, not just when new data arrives:

  🔍 Scanning   — icon gently sweeps left/right, a slow radar-style glow
                  pulses across the banner background
  🟡 Evaluating — icon pulses (scale in/out), faster tempo than scanning
  ⛔ Blocked    — icon shakes slightly, steady amber warning-beacon glow
                  (continuous, not just a one-off flash — you can sit in
                  this state for many scans in a row, like the BTC/MTF
                  block in your log)
  📈 In trade   — icon bounces gently, green heartbeat-style glow pulse
  ⏸ Paused     — slow, dim breathing fade — deliberately calmer than the
                  others so "paused" reads as paused
  🌙 Off-hours  — same slow breathing treatment, muted gray

Also adds a small colored "live dot" next to the icon (pulses at a
per-mode tempo — fast for blocked, calm for paused), and a subtle fade-in
on the status text specifically when it changes between polls (not on
every poll — if nothing changed, nothing flashes).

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
            ".mode-scanning { background:rgba(6,182,212,0.08);  color:var(--cyan); }\n"
            ".mode-blocked  { background:rgba(245,158,11,0.10); color:var(--amber); }\n"
            ".mode-intrade  { background:rgba(16,185,129,0.10); color:var(--green); }\n"
            ".mode-paused   { background:rgba(239,68,68,0.08);  color:var(--red2); }\n"
            ".mode-offhours { background:rgba(75,96,128,0.18);  color:var(--muted); }\n"
            "#bot-mode-tags { font-size:11px; font-weight:500; color:var(--muted); margin-left:auto; }\n",

            ".mode-scanning { background:rgba(6,182,212,0.08);  color:var(--cyan); }\n"
            ".mode-blocked  { background:rgba(245,158,11,0.10); color:var(--amber); }\n"
            ".mode-intrade  { background:rgba(16,185,129,0.10); color:var(--green); }\n"
            ".mode-paused   { background:rgba(239,68,68,0.08);  color:var(--red2); }\n"
            ".mode-offhours { background:rgba(75,96,128,0.18);  color:var(--muted); }\n"
            "#bot-mode-tags { font-size:11px; font-weight:500; color:var(--muted); margin-left:auto; }\n"
            "\n"
            "/* --- Bot Mode animations (added by patch v9) --------------------------- */\n"
            "@keyframes modeSweep   { 0%{background-position:-120% 0;} 100%{background-position:120% 0;} }\n"
            "@keyframes iconWiggle  { 0%,100%{transform:rotate(-10deg);} 50%{transform:rotate(10deg);} }\n"
            "@keyframes iconPulse   { 0%,100%{transform:scale(1);} 50%{transform:scale(1.22);} }\n"
            "@keyframes iconShake   { 0%,100%{transform:translateX(0);} 25%{transform:translateX(-2px);} 75%{transform:translateX(2px);} }\n"
            "@keyframes iconBounce  { 0%,100%{transform:translateY(0);} 50%{transform:translateY(-3px);} }\n"
            "@keyframes iconFade    { 0%,100%{opacity:1;} 50%{opacity:0.45;} }\n"
            "@keyframes glowScan    { 0%,100%{box-shadow:inset 0 0 0 rgba(6,182,212,0);}   50%{box-shadow:inset 0 0 14px rgba(6,182,212,0.30);} }\n"
            "@keyframes glowBlocked { 0%,100%{box-shadow:inset 0 0 6px rgba(245,158,11,0.18);} 50%{box-shadow:inset 0 0 18px rgba(245,158,11,0.45);} }\n"
            "@keyframes glowTrade   { 0%,100%{box-shadow:inset 0 0 6px rgba(16,185,129,0.20);} 50%{box-shadow:inset 0 0 18px rgba(16,185,129,0.45);} }\n"
            "@keyframes dotPulse    { 0%,100%{opacity:1; transform:scale(1);} 50%{opacity:0.3; transform:scale(0.65);} }\n"
            "@keyframes textFadeIn  { from{opacity:0; transform:translateY(-2px);} to{opacity:1; transform:translateY(0);} }\n"
            "\n"
            ".bot-mode-banner { background-size:200% 100%; }\n"
            ".mode-scanning  { animation: glowScan 2.6s ease-in-out infinite, modeSweep 3.4s linear infinite;\n"
            "                  background-image: linear-gradient(90deg, transparent, rgba(6,182,212,0.10), transparent); }\n"
            ".mode-evaluating { animation: glowScan 1.8s ease-in-out infinite, modeSweep 2.4s linear infinite;\n"
            "                   background:rgba(245,158,11,0.08); color:var(--amber);\n"
            "                   background-image: linear-gradient(90deg, transparent, rgba(245,158,11,0.12), transparent); }\n"
            ".mode-blocked   { animation: glowBlocked 1.4s ease-in-out infinite; }\n"
            ".mode-intrade   { animation: glowTrade 1.8s ease-in-out infinite; }\n"
            ".mode-paused    { animation: iconFade 3.2s ease-in-out infinite; }\n"
            ".mode-offhours  { animation: iconFade 3.2s ease-in-out infinite; }\n"
            "\n"
            ".mode-scanning  #bot-mode-icon { display:inline-block; animation: iconWiggle 1.6s ease-in-out infinite; }\n"
            ".mode-evaluating #bot-mode-icon { display:inline-block; animation: iconPulse 0.9s ease-in-out infinite; }\n"
            ".mode-blocked   #bot-mode-icon { display:inline-block; animation: iconShake 0.7s ease-in-out infinite; }\n"
            ".mode-intrade   #bot-mode-icon { display:inline-block; animation: iconBounce 1.1s ease-in-out infinite; }\n"
            ".mode-paused    #bot-mode-icon,\n"
            ".mode-offhours  #bot-mode-icon { display:inline-block; animation: iconFade 3.2s ease-in-out infinite; }\n"
            "\n"
            "#bot-mode-dot {\n"
            "  width:7px; height:7px; border-radius:50%; display:inline-block;\n"
            "  background:currentColor; flex-shrink:0;\n"
            "}\n"
            ".mode-scanning  #bot-mode-dot { animation: dotPulse 1.4s ease-in-out infinite; }\n"
            ".mode-evaluating #bot-mode-dot { animation: dotPulse 1.0s ease-in-out infinite; }\n"
            ".mode-blocked   #bot-mode-dot { animation: dotPulse 0.8s ease-in-out infinite; }\n"
            ".mode-intrade   #bot-mode-dot { animation: dotPulse 1.0s ease-in-out infinite; }\n"
            ".mode-paused    #bot-mode-dot,\n"
            ".mode-offhours  #bot-mode-dot { animation: dotPulse 2.4s ease-in-out infinite; opacity:0.5; }\n"
            "\n"
            "#bot-mode-text.text-updated { animation: textFadeIn 0.4s ease; }\n"
            "\n"
            "@media (prefers-reduced-motion: reduce) {\n"
            "  .bot-mode-banner, .bot-mode-banner *, #bot-mode-text.text-updated { animation: none !important; }\n"
            "}\n",

            "Bot Mode animation CSS",
        ),
        (
            "  } else if (d.signal && d.signal.toUpperCase() !== 'HOLD') {\n"
            "    cls = 'mode-scanning'; icon = '🟡';\n"
            "    text = `Evaluating ${d.symbol || '—'} — ${d.signal} (${(d.confidence || 0).toFixed(0)}%)`;\n"
            "  }\n",

            "  } else if (d.signal && d.signal.toUpperCase() !== 'HOLD') {\n"
            "    cls = 'mode-evaluating'; icon = '🟡';  // fixed by patch v9 — was reusing mode-scanning\n"
            "    text = `Evaluating ${d.symbol || '—'} — ${d.signal} (${(d.confidence || 0).toFixed(0)}%)`;\n"
            "  }\n",

            "wire distinct mode-evaluating class",
        ),
        (
            "<div class=\"bot-mode-banner mode-scanning\" id=\"bot-mode-banner\">\n"
            "  <span id=\"bot-mode-icon\">🔍</span>\n"
            "  <span id=\"bot-mode-text\">Starting up…</span>\n"
            "  <span id=\"bot-mode-tags\"></span>\n"
            "</div>\n",

            "<div class=\"bot-mode-banner mode-scanning\" id=\"bot-mode-banner\">\n"
            "  <span id=\"bot-mode-dot\"></span>\n"
            "  <span id=\"bot-mode-icon\">🔍</span>\n"
            "  <span id=\"bot-mode-text\">Starting up…</span>\n"
            "  <span id=\"bot-mode-tags\"></span>\n"
            "</div>\n",

            "add live dot span to banner HTML",
        ),
        (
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
            "}\n",

            "  banner.className = 'bot-mode-banner ' + cls;\n"
            "  el('bot-mode-icon').textContent = icon;\n"
            "\n"
            "  // Fade the text in only when it actually changes (added by patch v9) —\n"
            "  // avoids flashing on every 5s poll when nothing new happened.\n"
            "  const textEl = el('bot-mode-text');\n"
            "  if (textEl.textContent !== text) {\n"
            "    textEl.textContent = text;\n"
            "    textEl.classList.remove('text-updated');\n"
            "    void textEl.offsetWidth;  // force reflow so the animation restarts\n"
            "    textEl.classList.add('text-updated');\n"
            "  }\n"
            "\n"
            "  const tagsEl = el('bot-mode-tags');\n"
            "  if (tagsEl) {\n"
            "    const scalpTag = m.scalp_enabled ? 'Scalp: ON' : 'Scalp: OFF';\n"
            "    const schedTag = 'Schedule: ' + (m.schedule_mode || 'day_only').toUpperCase();\n"
            "    tagsEl.textContent = `${scalpTag}  ·  ${schedTag}`;\n"
            "  }\n"
            "}\n",

            "text fade-in-on-change JS",
        ),
    ]
    patch_file("dashboard.html", edits, marker="Bot Mode animations (added by patch v9)")


def main():
    print(f"GeeTools Trader patch v9 — running in: {ROOT}\n")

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
    print("Reload the dashboard — each mode now has its own continuous animation,")
    print("and the status text gently fades in whenever it actually changes.")


if __name__ == "__main__":
    main()
