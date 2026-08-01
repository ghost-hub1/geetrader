#!/usr/bin/env python3
"""
GeeTools Trader — Patch: Telegram message redesign (readability overhaul)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Run this from your project folder:

    python apply_patch_telegram_redesign.py

Redesigns every Telegram notification/response for readability. The core
problem: numeric facts were crammed onto single lines separated only by
"·", with abbreviated labels (Tren/Mome/Volu) — hard to tell one value
from the next at a glance. Fixed with:

  1. Monospace <pre> blocks for any group of numeric readouts (indicators,
     entry/stop/target, breakdown scores) — Telegram renders these in a
     fixed-width font, so labels and values actually line up in columns
     like a real dashboard readout, instead of running together.
  2. A consistent emoji vocabulary used identically across every message
     type, so an icon always means the same thing everywhere: 🟢/🔴 for
     buy/sell, 💰/💸/➖ for win/loss/breakeven, 🎯 for confidence/signal,
     ⚖️ for balance, 📊 for stats, ⏱️ for time, ⚠️ for warnings.
  3. Full label names instead of 4-letter abbreviations (Momentum, not
     Mome — Structure, not Stru).
  4. One consistent divider style and real blank-line breathing room
     between sections, instead of everything packed together.

Covers: /status, trade opened, trade closed, the periodic active-trade
heartbeat, risk warnings, news guard notices, and the daily summary.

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


def patch_telegram_notify_py():
    edits = []

    # ── 0. Shared divider constant ──────────────────────────────────────────
    edits.append((
        "def notify_trade_open(trade: dict, confidence: float, session_name: str = \"\"):\n",

        "# --- Shared formatting (redesign patch) ---------------------------------\n"
        "DIVIDER = \"┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈\"\n"
        "\n"
        "\n"
        "def notify_trade_open(trade: dict, confidence: float, session_name: str = \"\"):\n",
        "add DIVIDER constant",
    ))

    # ── 1. notify_trade_open ────────────────────────────────────────────────
    edits.append((
        "    msg = (\n"
        "        f\"{emoji} <b>TRADE OPENED</b>\\n\"\n"
        "        f\"━━━━━━━━━━━━━━━━\\n\"\n"
        "        f\"<b>{symbol}</b>  {d}\\n\"\n"
        "        f\"Entry: <code>{entry:,.4f}</code>\\n\"\n"
        "        f\"SL:    <code>{sl:,.4f}</code>\\n\"\n"
        "        f\"TP:    <code>{tp1:,.4f}</code>\\n\"\n"
        "        f\"Risk:  ${risk:.2f}\\n\"\n"
        "        f\"Conf:  {confidence:.0f}%\\n\"\n"
        "        f\"{'Session: ' + session_name if session_name else ''}\\n\"\n"
        "        f\"<i>{datetime.now(timezone.utc).strftime('%H:%M:%S UTC')}</i>\"\n"
        "    )\n",

        "    msg = (\n"
        "        f\"{emoji} <b>TRADE OPENED — {d}</b>\\n\"\n"
        "        f\"{DIVIDER}\\n\\n\"\n"
        "        f\"<b>{symbol}</b>\\n\\n\"\n"
        "        f\"<pre>\"\n"
        "        f\"{'Entry':<8}{entry:>12,.4f}\\n\"\n"
        "        f\"{'Stop':<8}{sl:>12,.4f}\\n\"\n"
        "        f\"{'Target':<8}{tp1:>12,.4f}\"\n"
        "        f\"</pre>\\n\"\n"
        "        f\"🎯 Confidence: <b>{confidence:.0f}%</b>\\n\"\n"
        "        f\"💵 Risk: <b>${risk:.2f}</b>\\n\"\n"
        "        f\"{'🕐 ' + session_name + chr(10) if session_name else ''}\"\n"
        "        f\"\\n<i>{datetime.now(timezone.utc).strftime('%H:%M:%S UTC')}</i>\"\n"
        "    )\n",

        "redesign notify_trade_open",
    ))

    # ── 2. notify_trade_close ───────────────────────────────────────────────
    edits.append((
        "    if result == \"TP\" or pnl > 0:\n"
        "        emoji   = \"💰\"\n"
        "        header  = \"WIN\"\n"
        "        pnl_str = f\"+${pnl:.2f}\"\n"
        "    elif result == \"MANUAL\":\n"
        "        emoji   = \"⛔\"\n"
        "        header  = \"MANUAL CLOSE\"\n"
        "        pnl_str = f\"{'+' if pnl >= 0 else ''}${pnl:.2f}\"\n"
        "    elif pnl == 0:\n"
        "        emoji   = \"➖\"  # added by patch v18 — was mislabeled LOSS\n"
        "        header  = \"BREAKEVEN\"\n"
        "        pnl_str = f\"${pnl:.2f}\"\n"
        "    else:\n"
        "        emoji   = \"💸\"\n"
        "        header  = \"LOSS\"\n"
        "        pnl_str = f\"-${abs(pnl):.2f}\"\n"
        "\n"
        "    msg = (\n"
        "        f\"{emoji} <b>TRADE CLOSED — {header}</b>\\n\"\n"
        "        f\"━━━━━━━━━━━━━━━━\\n\"\n"
        "        f\"<b>{symbol}</b>  {d}\\n\"\n"
        "        f\"Entry: <code>{entry:,.4f}</code>\\n\"\n"
        "        f\"Exit:  <code>{exit_p:,.4f}</code>\\n\"\n"
        "        f\"P&L:   <b>{pnl_str}</b>\\n\"\n"
        "        f\"Balance: ${balance:,.2f}\\n\"\n"
        "    )\n"
        "    if stats:\n"
        "        wr = stats.get('win_rate', 0)\n"
        "        tf = stats.get('total_trades', 0)\n"
        "        pf = stats.get('profit_factor', 0)\n"
        "        msg += f\"WR: {wr:.0f}% | Trades: {tf} | PF: {pf:.2f}\\n\"\n"
        "\n"
        "    msg += f\"<i>{datetime.now(timezone.utc).strftime('%H:%M:%S UTC')}</i>\"\n",

        "    if result == \"TP\" or pnl > 0:\n"
        "        emoji, header = \"💰\", \"WIN\"\n"
        "        pnl_str = f\"+{pnl:.2f}\"\n"
        "    elif result == \"MANUAL\":\n"
        "        emoji, header = \"⛔\", \"MANUAL CLOSE\"\n"
        "        pnl_str = f\"{'+' if pnl >= 0 else ''}{pnl:.2f}\"\n"
        "    elif pnl == 0:\n"
        "        emoji, header = \"➖\", \"BREAKEVEN\"\n"
        "        pnl_str = f\"{pnl:.2f}\"\n"
        "    else:\n"
        "        emoji, header = \"💸\", \"LOSS\"\n"
        "        pnl_str = f\"-{abs(pnl):.2f}\"\n"
        "\n"
        "    msg = (\n"
        "        f\"{emoji} <b>TRADE CLOSED — {header}</b>\\n\"\n"
        "        f\"{DIVIDER}\\n\\n\"\n"
        "        f\"<b>{symbol}</b>  {d}\\n\\n\"\n"
        "        f\"<pre>\"\n"
        "        f\"{'Entry':<8}{entry:>12,.4f}\\n\"\n"
        "        f\"{'Exit':<8}{exit_p:>12,.4f}\\n\"\n"
        "        f\"{'P&L':<8}{pnl_str:>12}\"\n"
        "        f\"</pre>\\n\"\n"
        "        f\"⚖️ Balance: <b>${balance:,.2f}</b>\\n\"\n"
        "    )\n"
        "    if stats:\n"
        "        wr = stats.get('win_rate', 0)\n"
        "        tf = stats.get('total_trades', 0)\n"
        "        pf = stats.get('profit_factor', 0)\n"
        "        msg += f\"📊 WR {wr:.0f}%  ·  Trades {tf}  ·  PF {pf:.2f}\\n\"\n"
        "\n"
        "    msg += f\"\\n<i>{datetime.now(timezone.utc).strftime('%H:%M:%S UTC')}</i>\"\n",

        "redesign notify_trade_close",
    ))

    # ── 3. notify_active_trade_status ───────────────────────────────────────
    edits.append((
        "    msg = (\n"
        "        f\"⏱️ <b>ACTIVE TRADE LOG & STATUS</b>\\n\"\n"
        "        f\"━━━━━━━━━━━━━━━━\\n\"\n"
        "        f\"Active Positions: <b>{total_trades}</b>\\n\"\n"
        "        f\"Floating P&L: <b>{pnl_emoji} {pnl_sign}${unrealized_pnl:.2f}</b>\\n\"\n"
        "        f\"Account Balance: ${balance:,.2f}\\n\"\n"
        "        f\"━━━━━━━━━━━━━━━━\\n\"\n"
        "    )\n"
        "\n"
        "    for i, trade in enumerate(active_trades, start=1):\n"
        "        symbol   = trade.get('symbol_display', trade.get('symbol', '?'))\n"
        "        d        = trade.get('direction', '?')\n"
        "        entry    = trade.get('entry', 0.0)\n"
        "        current  = trade.get('current_price', trade.get('price', entry))\n"
        "        sl       = trade.get('sl', 0.0)\n"
        "        tp       = trade.get('tp1', trade.get('tp', 0.0))\n"
        "        pnl      = trade.get('unrealized_pnl', 0.0)\n"
        "        duration = trade.get('duration_mins', '?')\n"
        "\n"
        "        trade_pnl_str = f\"{'+' if pnl >= 0 else ''}${pnl:.2f}\"\n"
        "        risk_usd  = trade.get('risk_usd', 0.0)  # added by patch v17\n"
        "        available = balance - risk_usd\n"
        "\n"
        "        msg += (\n"
        "            f\"<b>#{i} {symbol} ({d})</b>\\n\"\n"
        "            f\"Entry: <code>{entry:,.4f}</code> | Cur: <code>{current:,.4f}</code>\\n\"\n"
        "            f\"SL: <code>{sl:,.4f}</code> | TP: <code>{tp:,.4f}</code>\\n\"\n"
        "            f\"P&L: <b>{trade_pnl_str}</b> | Open: {duration}m\\n\"\n"
        "            f\"Risked: ${risk_usd:,.2f} | Available: ${available:,.2f}\\n\\n\"\n"
        "        )\n"
        "\n"
        "    msg += f\"<i>{datetime.now(timezone.utc).strftime('%H:%M:%S UTC')}</i>\"\n",

        "    msg = (\n"
        "        f\"⏱️ <b>ACTIVE TRADE LOG</b>\\n\"\n"
        "        f\"{DIVIDER}\\n\\n\"\n"
        "        f\"📌 Positions: <b>{total_trades}</b>\\n\"\n"
        "        f\"{pnl_emoji} Floating P&L: <b>{pnl_sign}${unrealized_pnl:.2f}</b>\\n\"\n"
        "        f\"⚖️ Balance: <b>${balance:,.2f}</b>\\n\\n\"\n"
        "    )\n"
        "\n"
        "    for i, trade in enumerate(active_trades, start=1):\n"
        "        symbol   = trade.get('symbol_display', trade.get('symbol', '?'))\n"
        "        d        = trade.get('direction', '?')\n"
        "        entry    = trade.get('entry', 0.0)\n"
        "        current  = trade.get('current_price', trade.get('price', entry))\n"
        "        sl       = trade.get('sl', 0.0)\n"
        "        tp       = trade.get('tp1', trade.get('tp', 0.0))\n"
        "        pnl      = trade.get('unrealized_pnl', 0.0)\n"
        "        duration = trade.get('duration_mins', '?')\n"
        "\n"
        "        risk_usd  = trade.get('risk_usd', 0.0)\n"
        "        available = balance - risk_usd\n"
        "        trade_pnl_str = f\"{'+' if pnl >= 0 else ''}{pnl:.2f}\"\n"
        "        dir_emoji = \"🟢\" if d == \"BUY\" else \"🔴\"\n"
        "\n"
        "        msg += (\n"
        "            f\"<b>#{i} {dir_emoji} {symbol} ({d})</b>\\n\"\n"
        "            f\"<pre>\"\n"
        "            f\"{'Entry':<8}{entry:>12,.4f}\\n\"\n"
        "            f\"{'Now':<8}{current:>12,.4f}\\n\"\n"
        "            f\"{'Stop':<8}{sl:>12,.4f}\\n\"\n"
        "            f\"{'Target':<8}{tp:>12,.4f}\\n\"\n"
        "            f\"{'P&L':<8}{trade_pnl_str:>12}\"\n"
        "            f\"</pre>\\n\"\n"
        "            f\"⏱️ Open {duration}m  ·  💵 Risked ${risk_usd:,.2f}  ·  Free ${available:,.2f}\\n\\n\"\n"
        "        )\n"
        "\n"
        "    msg += f\"<i>{datetime.now(timezone.utc).strftime('%H:%M:%S UTC')}</i>\"\n",

        "redesign notify_active_trade_status",
    ))

    # ── 4. notify_daily_summary ─────────────────────────────────────────────
    edits.append((
        "    emoji = \"📈\" if pnl >= 0 else \"📉\"\n"
        "    msg = (\n"
        "        f\"{emoji} <b>DAILY SUMMARY</b>\\n\"\n"
        "        f\"━━━━━━━━━━━━━━━━\\n\"\n"
        "        f\"Balance: <b>${balance:,.2f}</b>\\n\"\n"
        "        f\"P&L: <b>{'+' if pnl >= 0 else ''}${pnl:.2f}</b>\\n\"\n"
        "        f\"Trades: {tf} | WR: {wr:.0f}%\\n\"\n"
        "        f\"Profit Factor: {pf:.2f}\\n\"\n"
        "        f\"Best: +${best:.2f} | Worst: -${abs(worst):.2f}\\n\"\n"
        "        f\"<i>{datetime.now(timezone.utc).strftime('%Y-%m-%d')}</i>\"\n"
        "    )\n",

        "    emoji = \"📈\" if pnl >= 0 else \"📉\"\n"
        "    best_str  = f\"+{best:,.2f}\"\n"
        "    worst_str = f\"-{abs(worst):,.2f}\"\n"
        "    msg = (\n"
        "        f\"{emoji} <b>DAILY SUMMARY</b>\\n\"\n"
        "        f\"{DIVIDER}\\n\\n\"\n"
        "        f\"⚖️ Balance: <b>${balance:,.2f}</b>\\n\"\n"
        "        f\"💵 P&L: <b>{'+' if pnl >= 0 else ''}${pnl:.2f}</b>\\n\\n\"\n"
        "        f\"<pre>\"\n"
        "        f\"{'Trades':<14}{tf:>8}\\n\"\n"
        "        f\"{'Win Rate':<14}{wr:>7.0f}%\\n\"\n"
        "        f\"{'Profit Factor':<14}{pf:>8.2f}\\n\"\n"
        "        f\"{'Best Trade':<14}{best_str:>8}\\n\"\n"
        "        f\"{'Worst Trade':<14}{worst_str:>8}\"\n"
        "        f\"</pre>\\n\"\n"
        "        f\"<i>{datetime.now(timezone.utc).strftime('%Y-%m-%d')}</i>\"\n"
        "    )\n",

        "redesign notify_daily_summary",
    ))

    # ── 5. notify_risk_warning ───────────────────────────────────────────────
    edits.append((
        "    msg = (\n"
        "        f\"⚠️ <b>RISK WARNING</b>\\n\"\n"
        "        f\"━━━━━━━━━━━━━━━━\\n\"\n"
        "        f\"{reason}\\n\"\n"
        "        f\"<i>{datetime.now(timezone.utc).strftime('%H:%M:%S UTC')}</i>\"\n"
        "    )\n"
        "    send(msg, key=\"risk_warning\", rate_limit=300)\n",

        "    msg = (\n"
        "        f\"⚠️ <b>RISK WARNING</b>\\n\"\n"
        "        f\"{DIVIDER}\\n\\n\"\n"
        "        f\"{reason}\\n\\n\"\n"
        "        f\"<i>{datetime.now(timezone.utc).strftime('%H:%M:%S UTC')}</i>\"\n"
        "    )\n"
        "    send(msg, key=\"risk_warning\", rate_limit=300)\n",

        "redesign notify_risk_warning",
    ))

    # ── 6. notify_news_guard ─────────────────────────────────────────────────
    edits.append((
        "    msg = (\n"
        "        f\"📰 <b>NEWS GUARD ACTIVE</b>\\n\"\n"
        "        f\"━━━━━━━━━━━━━━━━\\n\"\n"
        "        f\"Event: {event_name}\\n\"\n"
        "        f\"Trading paused for ~{minutes:.0f} minutes\\n\"\n"
        "        f\"<i>{datetime.now(timezone.utc).strftime('%H:%M:%S UTC')}</i>\"\n"
        "    )\n"
        "    send(msg, key=\"news_guard\", rate_limit=1800)\n",

        "    msg = (\n"
        "        f\"📰 <b>NEWS GUARD ACTIVE</b>\\n\"\n"
        "        f\"{DIVIDER}\\n\\n\"\n"
        "        f\"Event: <b>{event_name}</b>\\n\"\n"
        "        f\"⏱️ Paused for ~{minutes:.0f} minutes\\n\\n\"\n"
        "        f\"<i>{datetime.now(timezone.utc).strftime('%H:%M:%S UTC')}</i>\"\n"
        "    )\n"
        "    send(msg, key=\"news_guard\", rate_limit=1800)\n",

        "redesign notify_news_guard",
    ))

    # ── 7. _build_rich_status (/status) — the big one ───────────────────────
    edits.append((
        "        lines = []\n"
        "        lines.append(\"📊 <b>GeeTools Trader — Live Status</b>\")\n"
        "        lines.append(\"━━━━━━━━━━━━━━━━━━━━━━\")\n"
        "        lines.append(f\"<b>{esc(d.get('symbol'))}</b>  ({esc(d.get('market'))})   #{esc(d.get('iteration'))}\")\n"
        "        lines.append(f\"Price: <code>{d.get('price', 0):,.4f}</code>\")\n"
        "\n"
        "        sig   = esc(d.get('signal'))\n"
        "        conf  = d.get('confidence', 0) or 0\n"
        "        regime = esc(d.get('regime'))\n"
        "        lines.append(f\"Signal: <b>{sig}</b>  ({conf:.1f}% conf)   Regime: <b>{regime}</b>\")\n"
        "        lines.append(f\"Buy score: {d.get('buy_score', 0):.0f}%   Sell score: {d.get('sell_score', 0):.0f}%\")\n"
        "\n"
        "        ind = d.get(\"indicators\") or {}\n"
        "        if ind:\n"
        "            lines.append(\n"
        "                f\"RSI {ind.get('rsi', 0):.1f}  ·  ADX {ind.get('adx', 0):.1f}  ·  \"\n"
        "                f\"MACD {ind.get('macd_hist', 0):+.5f}  ·  ATR {ind.get('atr', 0):.4f}\"\n"
        "            )\n"
        "            lines.append(\n"
        "                f\"VWAP {'▲ Above' if ind.get('price_vs_vwap', 0) >= 0 else '▼ Below'}  ·  \"\n"
        "                f\"Vol {ind.get('vol_ratio', 0):.2f}x  ·  \"\n"
        "                f\"Stoch {ind.get('stoch_k', 0):.0f}/{ind.get('stoch_d', 0):.0f}  ·  \"\n"
        "                f\"Mom {ind.get('momentum', 0):+.2f}%\"\n"
        "            )\n"
        "\n"
        "        bd = (d.get(\"breakdown\") or {}).get(\"BUY\" if conf and d.get('buy_score', 0) >= d.get('sell_score', 0) else \"SELL\", {})\n"
        "        if bd:\n"
        "            parts = [f\"{k[:4].capitalize()} {v:.0f}%\" for k, v in bd.items()]\n"
        "            lines.append(\"Breakdown: \" + \"  \".join(parts))\n"
        "\n"
        "        gate_summary = d.get(\"gate_summary\")  # added by patch v6\n"
        "        if gate_summary and not d.get(\"open_trade\"):\n"
        "            lines.append(f\"Gate: {esc(gate_summary)}\")\n"
        "\n"
        "        ctx_parts = []\n"
        "        mtf = d.get(\"mtf\") or {}\n"
        "        if mtf.get(\"score\") is not None:\n"
        "            ctx_parts.append(f\"MTF {'✅' if mtf.get('aligned') else '❌'} {mtf.get('score', 0):.0f}%\")\n"
        "        cal = d.get(\"calendar\") or {}\n"
        "        if cal:\n"
        "            ctx_parts.append(f\"News {'CLEAR' if cal.get('safe', True) else 'BLOCKED'}\")\n"
        "        lvl = d.get(\"levels\") or {}\n"
        "        if lvl.get(\"zone\"):\n"
        "            ctx_parts.append(f\"Zone {lvl.get('zone')}\")\n"
        "        pat = d.get(\"pattern\") or {}\n"
        "        if pat.get(\"name\"):\n"
        "            ctx_parts.append(f\"Pattern {pat.get('name')} ({pat.get('bias')})\")\n"
        "        if ctx_parts:\n"
        "            lines.append(\"  |  \".join(ctx_parts))\n"
        "\n"
        "        sess = d.get(\"session\") or {}\n"
        "        if sess:\n"
        "            lines.append(\n"
        "                f\"Session: {sess.get('name','—')} ({sess.get('quality','—')})\"\n"
        "                f\"{'  ⚠️ dead zone' if sess.get('dead_zone') else ''}\"\n"
        "            )\n"
        "\n"
        "        lines.append(\"━━━━━━━━━━━━━━━━━━━━━━\")\n",

        "        lines = []\n"
        "        lines.append(\"📊 <b>GeeTools Trader — Live Status</b>\")\n"
        "        lines.append(DIVIDER)\n"
        "        lines.append(\"\")\n"
        "        lines.append(f\"<b>{esc(d.get('symbol'))}</b>  ({esc(d.get('market'))})  #{esc(d.get('iteration'))}\")\n"
        "        lines.append(f\"<code>{d.get('price', 0):,.4f}</code>\")\n"
        "        lines.append(\"\")\n"
        "\n"
        "        sig    = esc(d.get('signal'))\n"
        "        conf   = d.get('confidence', 0) or 0\n"
        "        regime = esc(d.get('regime'))\n"
        "        sig_emoji = {\"BUY\": \"🟢\", \"SELL\": \"🔴\", \"WATCH\": \"🟡\", \"HOLD\": \"⚪\"}.get(sig, \"⚪\")\n"
        "        lines.append(f\"{sig_emoji} <b>{sig}</b>  ·  {conf:.0f}% confidence  ·  {regime}\")\n"
        "        lines.append(f\"Buy {d.get('buy_score', 0):.0f}%  vs  Sell {d.get('sell_score', 0):.0f}%\")\n"
        "        lines.append(\"\")\n"
        "\n"
        "        ind = d.get(\"indicators\") or {}\n"
        "        if ind:\n"
        "            stoch_str = f\"{ind.get('stoch_k', 0):.0f}/{ind.get('stoch_d', 0):.0f}\"\n"
        "            vwap_str  = \"Above\" if ind.get('price_vs_vwap', 0) >= 0 else \"Below\"\n"
        "            lines.append(\"<pre>\")\n"
        "            lines.append(f\"{'RSI':<8}{ind.get('rsi', 0):>10.1f}\")\n"
        "            lines.append(f\"{'ADX':<8}{ind.get('adx', 0):>10.1f}\")\n"
        "            lines.append(f\"{'MACD':<8}{ind.get('macd_hist', 0):>+10.5f}\")\n"
        "            lines.append(f\"{'ATR':<8}{ind.get('atr', 0):>10.4f}\")\n"
        "            lines.append(f\"{'VWAP':<8}{vwap_str:>10}\")\n"
        "            lines.append(f\"{'Vol':<8}{ind.get('vol_ratio', 0):>9.2f}x\")\n"
        "            lines.append(f\"{'Stoch':<8}{stoch_str:>10}\")\n"
        "            lines.append(f\"{'Mom':<8}{ind.get('momentum', 0):>+9.2f}%\")\n"
        "            lines.append(\"</pre>\")\n"
        "\n"
        "        bd = (d.get(\"breakdown\") or {}).get(\"BUY\" if conf and d.get('buy_score', 0) >= d.get('sell_score', 0) else \"SELL\", {})\n"
        "        if bd:\n"
        "            lines.append(\"📐 <b>Breakdown</b>\")\n"
        "            lines.append(\"<pre>\")\n"
        "            for k, v in bd.items():\n"
        "                label = k.replace('_', ' ').capitalize()\n"
        "                lines.append(f\"{label:<14}{v:>6.0f}%\")\n"
        "            lines.append(\"</pre>\")\n"
        "\n"
        "        gate_summary = d.get(\"gate_summary\")  # added by patch v6\n"
        "        if gate_summary and not d.get(\"open_trade\"):\n"
        "            lines.append(f\"🎯 Gate: {esc(gate_summary)}\")\n"
        "\n"
        "        ctx_parts = []\n"
        "        mtf = d.get(\"mtf\") or {}\n"
        "        if mtf.get(\"score\") is not None:\n"
        "            ctx_parts.append(f\"{'✅' if mtf.get('aligned') else '❌'} MTF {mtf.get('score', 0):.0f}%\")\n"
        "        cal = d.get(\"calendar\") or {}\n"
        "        if cal:\n"
        "            ctx_parts.append(f\"📰 {'CLEAR' if cal.get('safe', True) else 'BLOCKED'}\")\n"
        "        lvl = d.get(\"levels\") or {}\n"
        "        if lvl.get(\"zone\"):\n"
        "            ctx_parts.append(f\"📍 {lvl.get('zone')}\")\n"
        "        pat = d.get(\"pattern\") or {}\n"
        "        if pat.get(\"name\"):\n"
        "            ctx_parts.append(f\"🕯️ {pat.get('name')} ({pat.get('bias')})\")\n"
        "        if ctx_parts:\n"
        "            lines.append(\"  ·  \".join(ctx_parts))\n"
        "\n"
        "        sess = d.get(\"session\") or {}\n"
        "        if sess:\n"
        "            lines.append(\n"
        "                f\"🕐 {sess.get('name','—')} ({sess.get('quality','—')})\"\n"
        "                f\"{'  ⚠️ dead zone' if sess.get('dead_zone') else ''}\"\n"
        "            )\n"
        "\n"
        "        lines.append(\"\")\n"
        "        lines.append(DIVIDER)\n"
        "        lines.append(\"\")\n",

        "redesign _build_rich_status header/indicators/breakdown/context",
    ))

    edits.append((
        "        ot = d.get(\"open_trade\")\n"
        "        if ot:\n"
        "            direction = esc(ot.get(\"direction\"))\n"
        "            entry     = ot.get(\"entry\", 0.0)\n"
        "            live      = ot.get(\"live_price\", entry)\n"
        "            sl        = ot.get(\"sl\", 0.0)\n"
        "            tp        = ot.get(\"tp1\", ot.get(\"tp\", 0.0))\n"
        "            upnl      = ((live - entry) if direction == \"BUY\" else (entry - live)) * ot.get(\"qty\", 0.0)\n"
        "            trail     = \" TRAILING\" if ot.get(\"trail_activated\") else \"\"\n"
        "            be        = \" BREAKEVEN\" if ot.get(\"breakeven_set\") else \"\"\n"
        "            lines.append(\n"
        "                f\"📌 <b>IN {direction}</b> {esc(ot.get('symbol_display', ot.get('symbol')))}\"\n"
        "                f\" @ {entry:,.4f}\\n\"\n"
        "                f\"SL <code>{sl:,.4f}</code>  TP <code>{tp:,.4f}</code>  \"\n"
        "                f\"uPnL <b>{'+' if upnl >= 0 else ''}{upnl:.2f}</b>{trail}{be}\"\n"
        "            )\n"
        "            _risked = ot.get(\"risk_usd\", 0.0)  # added by patch v3\n"
        "            _avail  = bal - _risked\n"
        "            lines.append(\n"
        "                f\"Total <b>${bal:,.2f}</b>  ·  Risked <b>${_risked:,.2f}</b>  ·  Available <b>${_avail:,.2f}</b>\"\n"
        "            )\n"
        "        else:\n"
        "            lines.append(\"🟡 No open position — watching\")\n"
        "\n"
        "        stats = d.get(\"stats\") or {}\n"
        "        if risk or stats:\n"
        "            spnl = risk.get(\"session_pnl\", 0.0)\n"
        "            wr = stats.get(\"win_rate\", 0)\n"
        "            trades = stats.get(\"total_trades\", 0)\n"
        "            total_pl = stats.get(\"total_pl\", 0)\n"
        "            lines.append(\n"
        "                f\"Balance <b>${bal:,.2f}</b>  ·  Session {'+' if spnl>=0 else ''}{spnl:.2f}  ·  \"\n"
        "                f\"WR {wr}%  ·  Trades {trades}  ·  P&L {'+' if total_pl>=0 else ''}{total_pl:.2f}\"\n"
        "            )\n"
        "            cl = risk.get(\"consecutive_losses\", 0)\n"
        "            if cl:\n"
        "                lines.append(f\"⚠️ {cl} consecutive loss(es)\")\n"
        "\n"
        "        updated = d.get(\"updated\")\n"
        "        if updated:\n"
        "            lines.append(f\"<i>Updated: {updated}</i>\")\n",

        "        ot = d.get(\"open_trade\")\n"
        "        if ot:\n"
        "            direction = esc(ot.get(\"direction\"))\n"
        "            entry     = ot.get(\"entry\", 0.0)\n"
        "            live      = ot.get(\"live_price\", entry)\n"
        "            sl        = ot.get(\"sl\", 0.0)\n"
        "            tp        = ot.get(\"tp1\", ot.get(\"tp\", 0.0))\n"
        "            upnl      = ((live - entry) if direction == \"BUY\" else (entry - live)) * ot.get(\"qty\", 0.0)\n"
        "            trail     = \" 📈TRAIL\" if ot.get(\"trail_activated\") else \"\"\n"
        "            be        = \" 🛡️BE\" if ot.get(\"breakeven_set\") else \"\"\n"
        "            dir_emoji = \"🟢\" if direction == \"BUY\" else \"🔴\"\n"
        "            lines.append(\n"
        "                f\"📌 <b>{dir_emoji} {direction}</b> {esc(ot.get('symbol_display', ot.get('symbol')))}\"\n"
        "                f\" @ {entry:,.4f}{trail}{be}\"\n"
        "            )\n"
        "            upnl_str = f\"{'+' if upnl >= 0 else ''}{upnl:.2f}\"\n"
        "            lines.append(\"<pre>\")\n"
        "            lines.append(f\"{'Stop':<8}{sl:>12,.4f}\")\n"
        "            lines.append(f\"{'Target':<8}{tp:>12,.4f}\")\n"
        "            lines.append(f\"{'uPnL':<8}{upnl_str:>12}\")\n"
        "            lines.append(\"</pre>\")\n"
        "            _risked = ot.get(\"risk_usd\", 0.0)  # added by patch v3\n"
        "            _avail  = bal - _risked\n"
        "            lines.append(\n"
        "                f\"💵 Total ${bal:,.2f}  ·  Risked ${_risked:,.2f}  ·  Free ${_avail:,.2f}\"\n"
        "            )\n"
        "        else:\n"
        "            lines.append(\"🟡 No open position — watching\")\n"
        "\n"
        "        lines.append(\"\")\n"
        "\n"
        "        stats = d.get(\"stats\") or {}\n"
        "        if risk or stats:\n"
        "            spnl = risk.get(\"session_pnl\", 0.0)\n"
        "            wr = stats.get(\"win_rate\", 0)\n"
        "            trades = stats.get(\"total_trades\", 0)\n"
        "            total_pl = stats.get(\"total_pl\", 0)\n"
        "            lines.append(f\"⚖️ Balance: <b>${bal:,.2f}</b>\")\n"
        "            lines.append(\n"
        "                f\"📊 Session {'+' if spnl>=0 else ''}{spnl:.2f}  ·  \"\n"
        "                f\"WR {wr}%  ·  Trades {trades}  ·  P&L {'+' if total_pl>=0 else ''}{total_pl:.2f}\"\n"
        "            )\n"
        "            cl = risk.get(\"consecutive_losses\", 0)\n"
        "            if cl:\n"
        "                lines.append(f\"⚠️ {cl} consecutive loss(es)\")\n"
        "\n"
        "        updated = d.get(\"updated\")\n"
        "        if updated:\n"
        "            lines.append(\"\")\n"
        "            lines.append(f\"<i>Updated: {updated}</i>\")\n",

        "redesign _build_rich_status open-trade/stats footer",
    ))

    patch_file("telegram_notify.py", edits, marker="DIVIDER = \"┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈\"")


def patch_settings_text():
    edits = [
        (
            "        return (\n"
            "            \"⚙️ <b>Bot Settings</b>\\n\"\n"
            "            \"━━━━━━━━━━━━━━━━\\n\"\n"
            "            f\"Trading Style: <b>{style_label.get(style, style.upper())}</b>\\n\"\n"
            "            f\"Schedule: <b>{s.get('schedule_mode', 'day_only').upper()}</b>\\n\"\n"
            "            f\"Market Mode: <b>{market_label.get(market, market.upper())}</b>\\n\"\n"
            "            f\"Trading: <b>{'PAUSED' if s.get('paused') else 'ACTIVE'}</b>\\n\"\n"
            "            \"\\nTap a button to change.\"\n"
            "        )\n",

            "        trading_emoji = \"⏸️\" if s.get('paused') else \"▶️\"\n"
            "        return (\n"
            "            \"⚙️ <b>Bot Settings</b>\\n\"\n"
            "            f\"{DIVIDER}\\n\\n\"\n"
            "            f\"📊 Trading Style: <b>{style_label.get(style, style.upper())}</b>\\n\"\n"
            "            f\"🕐 Schedule: <b>{s.get('schedule_mode', 'day_only').upper()}</b>\\n\"\n"
            "            f\"🌐 Market Mode: <b>{market_label.get(market, market.upper())}</b>\\n\"\n"
            "            f\"{trading_emoji} Trading: <b>{'PAUSED' if s.get('paused') else 'ACTIVE'}</b>\\n\"\n"
            "            \"\\nTap a button to change.\"\n"
            "        )\n",

            "settings text divider + emoji consistency",
        ),
    ]
    patch_file("telegram_notify.py", edits, marker="trading_emoji = \"⏸️\" if s.get('paused') else \"▶️\"")


def main():
    print(f"GeeTools Trader Telegram redesign — running in: {ROOT}\n")

    patch_telegram_notify_py()
    patch_settings_text()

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
    print("Every Telegram message (status, trade open/close, heartbeat, warnings,")
    print("daily summary) now uses aligned monospace tables and consistent emoji.")


if __name__ == "__main__":
    main()
