"""
GeeTools Trader v4.0 — Telegram Notifications
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Upgrade #7: Telegram push notifications & Active Trade Heartbeat

Sends trade alerts directly to your phone via Telegram.
Free, instant, works worldwide.

Setup (one-time, 5 minutes):
  1. Open Telegram, search for @BotFather
  2. Send /newbot, follow prompts, copy the TOKEN it gives you
  3. Search for @userinfobot, send /start, copy your CHAT ID
  4. Add both to config.yaml under telegram: section
  5. Done — you'll get messages for every trade and active updates

Notifications sent:
  ✅ Trade opened  (symbol, direction, entry, SL, TP, confidence)
  💰 Trade closed WIN  (exit price, P&L, balance)
  💸 Trade closed LOSS (exit price, P&L, balance, running stats)
  📊 Daily summary (win rate, P&L, best/worst trade)
  ⏱️ Active Trade Heartbeat (sent every 15 mins while trades are open)
  ⚠️ Risk warnings (daily loss limit approaching, consecutive losses)
  📰 News guard activated (which event, how long blackout)
"""

import os
import time
import threading
from datetime import datetime, timezone
from typing import Optional, List, Dict, Any, Callable

import requests
import logger as log
import config  # added — needed for excluded_symbols in _handle_symbols

TELEGRAM_API = "https://api.telegram.org/bot"
_last_sent   = {}       # rate limiting: don't spam same message type
_queue       = []       # message queue
_lock        = threading.Lock()
_heartbeat_thread = None


def _get_config():
    """Retrieve Telegram config from python config module or environment variables.
    Secrets come from .env via config.py — added by patch v4 (no hardcoded
    fallback credentials in source anymore)."""
    token = ""
    chat_id = ""
    enabled = True

    try:
        import config
        # Handle dict-like or object-like config structures
        tg = getattr(config, 'telegram', None)
        if tg is None and hasattr(config, 'get'):
            tg = config.get('telegram', {})

        if tg:
            if isinstance(tg, dict):
                token = str(tg.get('token', ''))
                chat_id = str(tg.get('chat_id', ''))
                enabled = bool(tg.get('enabled', bool(token and chat_id)))
            else:
                token = str(getattr(tg, 'token', ''))
                chat_id = str(getattr(tg, 'chat_id', ''))
                enabled = bool(getattr(tg, 'enabled', bool(token and chat_id)))

    except Exception as e:
        log.errors.warning(f"[Telegram] Failed to load config object: {e}")

    # Fallback to environment variables if still missing (added by patch v4:
    # aligned with the TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID names used in .env)
    if not token:
        token = os.environ.get('TELEGRAM_BOT_TOKEN', os.environ.get('TG_TOKEN', ''))
    if not chat_id:
        chat_id = os.environ.get('TELEGRAM_CHAT_ID', os.environ.get('TG_CHAT_ID', ''))

    # Ensure boolean return
    if isinstance(enabled, str):
        enabled = enabled.lower() in ('true', '1', 'yes')

    return token, chat_id, (enabled and bool(token) and bool(chat_id))

def _send_raw(token: str, chat_id: str, text: str, keyboard: dict = None) -> bool:
    """Send a message via Telegram Bot API. Returns True on success.
    keyboard added — optional inline keyboard, same as command-reply messages."""
    try:
        url  = f"{TELEGRAM_API}{token}/sendMessage"
        _payload = {
            "chat_id":    chat_id,
            "text":       text,
            "parse_mode": "HTML",
        }
        if keyboard:  # added
            _payload["reply_markup"] = keyboard
        resp = requests.post(url, json=_payload, timeout=8)
        return resp.status_code == 200
    except Exception as e:
        log.errors.warning(f"[Telegram] Send failed: {e}")
        return False


def _rate_limited(key: str, min_seconds: int = 60) -> bool:
    """Return True if we've sent this type of message too recently."""
    now = time.time()
    if key in _last_sent and now - _last_sent[key] < min_seconds:
        return True
    _last_sent[key] = now
    return False


def send(message: str, key: str = "general", rate_limit: int = 0):
    """
    Send a Telegram message. Non-blocking — uses background thread.
    key: used for rate limiting (same key won't send twice within rate_limit seconds)
    """
    token, chat_id, enabled = _get_config()
    if not enabled:
        return

    if rate_limit > 0 and _rate_limited(key, rate_limit):
        return

    threading.Thread(
        target=_send_raw, args=(token, chat_id, message), daemon=True
    ).start()


def send_with_keyboard(message: str, keyboard: dict, key: str = "general", rate_limit: int = 0):
    """Added. Same as send(), but with an inline keyboard attached — for
    notifications that need the person to make an actual choice."""
    token, chat_id, enabled = _get_config()
    if not enabled:
        return
    if rate_limit > 0 and _rate_limited(key, rate_limit):
        return
    threading.Thread(
        target=_send_raw, args=(token, chat_id, message, keyboard), daemon=True
    ).start()


# ── Notification templates ─────────────────────────────────────────────────────

# --- Shared formatting (redesign patch) ---------------------------------
DIVIDER = "┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈"


def notify_trade_open(trade: dict, confidence: float, session_name: str = ""):
    d        = trade.get('direction', '?')
    symbol   = trade.get('symbol_display', trade.get('symbol', '?'))
    entry    = trade.get('entry', 0)
    sl       = trade.get('sl', 0)
    tp1      = trade.get('tp1', 0)
    risk     = trade.get('risk_usd', 0)
    emoji    = "🟢" if d == "BUY" else "🔴"

    msg = (
        f"{emoji} <b>TRADE OPENED — {d}</b>\n"
        f"{DIVIDER}\n\n"
        f"<b>{symbol}</b>\n\n"
        f"<pre>\n"  # fixed by pre-tag newline patch — was missing gap for copy-icon
        f"{'Entry':<8}{entry:>18,.4f}\n"
        f"{'Stop':<8}{sl:>18,.4f}\n"
        f"{'Target':<8}{tp1:>18,.4f}\n"
        f"</pre>\n"
        f"<blockquote>"  # added — distinct colored block, closest Telegram allows to a different background
        f"🎯 Confidence: <b>{confidence:.0f}%</b>\n"
        f"💵 Risk: <b>${risk:.2f}</b>\n"
        f"{'🕐 ' + session_name if session_name else ''}"
        f"</blockquote>\n"
        f"\n<i>{datetime.now(timezone.utc).strftime('%H:%M:%S UTC')}</i>"
    )
    send(msg, key="trade_open", rate_limit=30)
    log.runtime.info("[Telegram] Trade open notification sent")


def notify_partial_close(trade: dict, partial_pnl: float, partial_qty: float, balance: float):
    """Added. Sent the instant TP1 is hit and partial profit is banked."""
    symbol = trade.get('symbol_display', trade.get('symbol', '?'))
    d      = trade.get('direction', '?')
    pnl_str = f"{'+' if partial_pnl >= 0 else ''}{partial_pnl:.2f}"
    msg = (
        f"🟡 <b>PARTIAL PROFIT TAKEN</b>\n"
        f"{DIVIDER}\n\n"
        f"<b>{symbol}</b>  {d}\n\n"
        f"<pre>\n"
        f"{'Qty closed':<12}{partial_qty:>10.4f}\n"
        f"{'Banked':<12}{pnl_str:>10}\n"
        f"</pre>\n"
        f"🛡️ Stop moved to breakeven on the remainder — it can no longer turn\n"
        f"this trade into a net loss.\n"
        f"🎯 Remainder now riding toward TP2\n"
        f"⚖️ Balance: <b>${balance:,.2f}</b>\n\n"
        f"<i>{datetime.now(timezone.utc).strftime('%H:%M:%S UTC')}</i>"
    )
    send(msg, key="partial_close", rate_limit=5)


def notify_trade_close(trade: dict, pnl: float, balance: float,
                       result: str, stats: Optional[dict] = None):
    d      = trade.get('direction', '?')
    symbol = trade.get('symbol_display', trade.get('symbol', '?'))
    entry  = trade.get('entry', 0)
    exit_p = trade.get('exit', 0)

    if result == "TP" or pnl > 0:
        emoji, header = "💰", "WIN"
        pnl_str = f"+{pnl:.2f}"
    elif result == "MANUAL":
        emoji, header = "⛔", "MANUAL CLOSE"
        pnl_str = f"{'+' if pnl >= 0 else ''}{pnl:.2f}"
    elif pnl == 0:
        emoji, header = "➖", "BREAKEVEN"
        pnl_str = f"{pnl:.2f}"
    else:
        emoji, header = "💸", "LOSS"
        pnl_str = f"-{abs(pnl):.2f}"

    msg = (
        f"{emoji} <b>TRADE CLOSED — {header}</b>\n"
        f"{DIVIDER}\n\n"
        f"<b>{symbol}</b>  {d}\n\n"
        f"<pre>\n"
        f"{'Entry':<8}{entry:>18,.4f}\n"
        f"{'Exit':<8}{exit_p:>18,.4f}\n"
        f"{'P&L':<8}{pnl_str:>18}\n"
        f"</pre>\n"
        f"<blockquote>"  # added — distinct colored block, closest Telegram allows to a different background
        f"⚖️ Balance: <b>${balance:,.2f}</b>"
    )
    if stats:
        wr = stats.get('win_rate', 0)
        tf = stats.get('total_trades', 0)
        pf = stats.get('profit_factor', 0)
        msg += f"\n📊 WR {wr:.0f}%  ·  Trades {tf}  ·  PF {pf:.2f}"
    msg += "</blockquote>\n"

    msg += f"\n<i>{datetime.now(timezone.utc).strftime('%H:%M:%S UTC')}</i>"
    send(msg, key="trade_close", rate_limit=10)


def notify_active_trade_status(active_trades: List[Dict[str, Any]], balance: float, unrealized_pnl: float = 0.0):
    """
    Sends an update detailing all active positions and running P&L metrics.
    """
    if not active_trades:
        return

    total_trades = len(active_trades)
    pnl_emoji = "🟢" if unrealized_pnl >= 0 else "🔴"
    pnl_sign = "+" if unrealized_pnl >= 0 else ""

    msg = (
        f"⏱️ <b>ACTIVE TRADE LOG</b>\n"
        f"{DIVIDER}\n\n"
        f"📌 Positions: <b>{total_trades}</b>\n"
        f"{pnl_emoji} Floating P&L: <b>{pnl_sign}${unrealized_pnl:.2f}</b>\n"
        f"⚖️ Balance: <b>${balance:,.2f}</b>\n\n"
    )

    for i, trade in enumerate(active_trades, start=1):
        symbol   = trade.get('symbol_display', trade.get('symbol', '?'))
        d        = trade.get('direction', '?')
        entry    = trade.get('entry', 0.0)
        current  = trade.get('current_price', trade.get('price', entry))
        sl       = trade.get('sl', 0.0)
        tp       = trade.get('tp1', trade.get('tp', 0.0))
        pnl      = trade.get('unrealized_pnl', 0.0)
        duration = trade.get('duration_mins', '?')

        risk_usd  = trade.get('risk_usd', 0.0)
        available = balance - risk_usd
        trade_pnl_str = f"{'+' if pnl >= 0 else ''}{pnl:.2f}"
        dir_emoji = "🟢" if d == "BUY" else "🔴"

        msg += (
            f"<b>#{i} {dir_emoji} {symbol} ({d})</b>\n"
            f"<pre>\n"
            f"{'Entry':<8}{entry:>18,.4f}\n"
            f"{'Now':<8}{current:>18,.4f}\n"
            f"{'Stop':<8}{sl:>18,.4f}\n"
            f"{'Target':<8}{tp:>18,.4f}\n"
            f"{'P&L':<8}{trade_pnl_str:>18}\n"
            f"</pre>\n"
            f"⏱️ Open {duration}m  ·  💵 Risked ${risk_usd:,.2f}  ·  Free ${available:,.2f}\n\n"
        )

    msg += f"<i>{datetime.now(timezone.utc).strftime('%H:%M:%S UTC')}</i>"
    send(msg, key="active_trade_status", rate_limit=60)


def notify_daily_summary(stats: dict, balance: float):
    pnl  = stats.get('total_pl', 0)
    wr   = stats.get('win_rate', 0)
    tf   = stats.get('total_trades', 0)
    best = stats.get('best_trade', 0)
    worst= stats.get('worst_trade', 0)
    pf   = stats.get('profit_factor', 0)

    emoji = "📈" if pnl >= 0 else "📉"
    best_str  = f"+{best:,.2f}"
    worst_str = f"-{abs(worst):,.2f}"
    msg = (
        f"{emoji} <b>DAILY SUMMARY</b>\n"
        f"{DIVIDER}\n\n"
        f"⚖️ Balance: <b>${balance:,.2f}</b>\n"
        f"💵 P&L: <b>{'+' if pnl >= 0 else ''}${pnl:.2f}</b>\n\n"
        f"<pre>\n"
        f"{'Trades':<14}{tf:>12}\n"
        f"{'Win Rate':<14}{wr:>11.0f}%\n"
        f"{'Profit Factor':<14}{pf:>12.2f}\n"
        f"{'Best Trade':<14}{best_str:>12}\n"
        f"{'Worst Trade':<14}{worst_str:>12}\n"
        f"</pre>\n"
        f"<i>{datetime.now(timezone.utc).strftime('%Y-%m-%d')}</i>"
    )
    send(msg, key="daily_summary", rate_limit=3600)


def notify_profit_cap_reached(reason: str, balance: float):
    """Added. Sent once when the daily profit cap trips, offering an
    explicit choice instead of just a notice."""
    kb = {
        "inline_keyboard": [
            [{"text": "✅ Continue Trading Today", "callback_data": "profitcap:continue"}],
            [{"text": "🛑 Stop for Today", "callback_data": "profitcap:stop"}],
        ]
    }
    msg = (
        f"🎯 <b>DAILY PROFIT TARGET REACHED</b>\n"
        f"{DIVIDER}\n\n"
        f"{reason}\n\n"
        f"⚖️ Balance: <b>${balance:,.2f}</b>\n\n"
        f"Lock in today's profit and stop, or keep trading for the rest\n"
        f"of today?"
    )
    send_with_keyboard(msg, kb, key="profit_cap", rate_limit=60)


def notify_risk_warning(reason: str):
    msg = (
        f"⚠️ <b>RISK WARNING</b>\n"
        f"{DIVIDER}\n\n"
        f"{reason}\n\n"
        f"<i>{datetime.now(timezone.utc).strftime('%H:%M:%S UTC')}</i>"
    )
    send(msg, key="risk_warning", rate_limit=300)


def notify_news_guard(event_name: str, minutes: float):
    msg = (
        f"📰 <b>NEWS GUARD ACTIVE</b>\n"
        f"{DIVIDER}\n\n"
        f"Event: <b>{event_name}</b>\n"
        f"⏱️ Paused for ~{minutes:.0f} minutes\n\n"
        f"<i>{datetime.now(timezone.utc).strftime('%H:%M:%S UTC')}</i>"
    )
    send(msg, key="news_guard", rate_limit=1800)


def start_periodic_heartbeat(get_active_trades_fn: Callable[[], List[Dict[str, Any]]],
                             get_balance_fn: Callable[[], float],
                             interval_minutes: int = 15,
                             only_if_active: bool = True):
    """
    Launches a background daemon thread that triggers periodic Telegram logs.

    :param get_active_trades_fn: Function returning a list of dicts for active trades.
    :param get_balance_fn: Function returning current account balance float.
    :param interval_minutes: How often to send updates in minutes (default: 15).
    :param only_if_active: If True, only sends updates when active trades exist.
    """
    global _heartbeat_thread
    if _heartbeat_thread is not None and _heartbeat_thread.is_alive():
        return

    def _loop():
        interval_seconds = interval_minutes * 60
        log.runtime.info(f"[Telegram] Periodic heartbeat thread started ({interval_minutes}m interval)")
        while True:
            time.sleep(interval_seconds)
            try:
                trades = get_active_trades_fn() or []
                balance = get_balance_fn() or 0.0

                if only_if_active and not trades:
                    continue

                total_unrealized = sum(t.get('unrealized_pnl', 0.0) for t in trades)
                notify_active_trade_status(
                    active_trades=trades,
                    balance=balance,
                    unrealized_pnl=total_unrealized
                )
            except Exception as e:
                log.errors.warning(f"[Telegram] Heartbeat exception: {e}")

    _heartbeat_thread = threading.Thread(target=_loop, daemon=True)
    _heartbeat_thread.start()


def test_connection() -> bool:
    """Test Telegram connection. Call at bot startup."""
    token, chat_id, enabled = _get_config()
    if not enabled:
        log.runtime.info("[Telegram] Not configured — notifications disabled")
        return False
    ok = _send_raw(token, chat_id,
                   "🤖 <b>GeeTools Trader v4.0</b>\nBot started — notifications active ✅")
    if ok:
        log.runtime.info("[Telegram] Connected — notifications enabled")
    else:
        log.errors.warning("[Telegram] Connection test failed — check token/chat_id")
    return ok




# ── Telegram Command Listener Handler with Screenshot Support ──────────────────

import subprocess

def _capture_dashboard_screenshot(url="http://localhost:5050", output_path="dashboard_screenshot.png") -> Optional[str]:
    """Captures a screenshot of the local dashboard using Playwright, Selenium, or Headless Chrome CLI."""
    # Method 1: Playwright
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1280, "height": 800})
            page.goto(url, wait_until="networkidle", timeout=6000)
            page.screenshot(path=output_path)
            browser.close()
            return output_path
    except Exception:
        pass

    # Method 2: Selenium
    try:
        from selenium import webdriver
        from selenium.webdriver.chrome.options import Options
        options = Options()
        options.add_argument("--headless=new")
        options.add_argument("--window-size=1280,800")
        driver = webdriver.Chrome(options=options)
        driver.get(url)
        time.sleep(2)
        driver.save_screenshot(output_path)
        driver.quit()
        return output_path
    except Exception:
        pass

    # Method 3: Headless Chrome/Edge CLI Fallback
    for browser_cmd in ["chrome", "google-chrome", "chromium", "msedge"]:
        try:
            cmd = [
                browser_cmd,
                "--headless",
                "--disable-gpu",
                f"--screenshot={output_path}",
                "--window-size=1280,800",
                url
            ]
            res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=8)
            if res.returncode == 0 and os.path.exists(output_path):
                return output_path
        except Exception:
            continue

    return None


class TelegramCommandHandler:
    def __init__(self, token: str, allowed_chat_id: str, get_trade_context_fn: Optional[Callable] = None,
                 close_trade_fn: Optional[Callable] = None, get_dashboard_fn: Optional[Callable] = None,
                 pause_fn: Optional[Callable] = None, resume_fn: Optional[Callable] = None,
                 get_settings_fn: Optional[Callable] = None, toggle_scalp_fn: Optional[Callable] = None,
                 toggle_schedule_fn: Optional[Callable] = None, toggle_pause_fn: Optional[Callable] = None,
                 force_scan_fn: Optional[Callable] = None,
                 cycle_style_fn: Optional[Callable] = None,
                 cycle_market_mode_fn: Optional[Callable] = None,
                 reset_losses_fn: Optional[Callable] = None,  # added
                 reset_daily_loss_fn: Optional[Callable] = None,  # added
                 exclude_symbol_fn: Optional[Callable] = None,    # added
                 include_symbol_fn: Optional[Callable] = None,    # added
                 get_symbol_stats_fn: Optional[Callable] = None,  # added
                 bypass_profit_cap_fn: Optional[Callable] = None,   # added
                 decline_profit_cap_fn: Optional[Callable] = None): # added
        self.token = token
        self.chat_id = str(allowed_chat_id)
        self.get_trade_context_fn = get_trade_context_fn
        self.close_trade_fn = close_trade_fn
        self.get_dashboard_fn = get_dashboard_fn  # added by patch
        self.pause_fn = pause_fn                          # added by patch v3
        self.resume_fn = resume_fn                        # added by patch v3
        self.get_settings_fn = get_settings_fn            # added by patch v3
        self.toggle_scalp_fn = toggle_scalp_fn            # added by patch v3
        self.toggle_schedule_fn = toggle_schedule_fn      # added by patch v3
        self.toggle_pause_fn = toggle_pause_fn            # added by patch v3
        self.force_scan_fn = force_scan_fn                # restored by fixup patch
        self.cycle_style_fn = cycle_style_fn              # completes patch v21
        self.cycle_market_mode_fn = cycle_market_mode_fn  # completes patch v21
        self.reset_losses_fn = reset_losses_fn            # added
        self.reset_daily_loss_fn = reset_daily_loss_fn    # added
        self.exclude_symbol_fn = exclude_symbol_fn        # added
        self.include_symbol_fn = include_symbol_fn        # added
        self.get_symbol_stats_fn = get_symbol_stats_fn    # added
        self.bypass_profit_cap_fn = bypass_profit_cap_fn    # added
        self.decline_profit_cap_fn = decline_profit_cap_fn  # added
        self.offset = 0
        self.is_running = False

    def start(self):
        """Starts listening for incoming Telegram commands in a background thread."""
        if self.is_running:
            return
        self.is_running = True
        thread = threading.Thread(target=self._poll_updates, daemon=True)
        thread.start()
        log.runtime.info("[Telegram] Command Listener loop started.")

    def _poll_updates(self):
        url = f"{TELEGRAM_API}{self.token}/getUpdates"
        while self.is_running:
            try:
                params = {"timeout": 10, "offset": self.offset}
                response = requests.get(url, params=params, timeout=12)
                if response.status_code == 200:
                    data = response.json()
                    for update in data.get("result", []):
                        self.offset = update["update_id"] + 1
                        if "callback_query" in update:  # added by patch v3
                            self._process_callback(update["callback_query"])
                        else:
                            self._process_message(update.get("message", {}))
            except Exception:
                time.sleep(3)

    def _process_message(self, message: dict):
        chat_id = str(message.get("chat", {}).get("id"))
        text = message.get("text", "").strip()

        # Security check: Ignore unauthorized users
        if chat_id != self.chat_id or not text.startswith("/"):
            return

        command = text.split()[0].lower()

        if command == "/up":
            self._reply("🟢 <b>System Online</b>\nGeeTools Trader v4.0 is active and running.")

        elif command == "/status":
            self._handle_status()

        elif command in ["/close", "/end"]:
            self._handle_close()

        elif command == "/help":
            self._reply(
                "📋 <b>Available Commands</b>\n"
                "━━━━━━━━━━━━━━━━\n"
                "/up - Check if the bot is active\n"
                "/status or /full - Live status (signal, indicators, open trade)\n"
                "/today - Today's realized P&amp;L + cap progress\n"
                "/stats - Full performance report\n"
                "/trades - Last 10 closed trades\n"
                "/pause - Stop opening new trades (scanning continues)\n"
                "/resume - Allow new trades again\n"
                "/settings - Tap-to-toggle menu (scalp mode / schedule / pause)\n"
                "/scan - Force an immediate rescan of all symbols\n"
                "/reset - Clear the consecutive-loss OR daily-loss block\n"
                "/symbols - Win rate / P&L breakdown by symbol\n"
                "/exclude SYMBOL - Stop trading a symbol (e.g. /exclude XAUUSD)\n"
                "/include SYMBOL - Resume trading a symbol\n"
                "/close or /end - Manually close active trade\n"
                "/help - Show this list"
            )

        elif command == "/full":
            self._handle_status(full=True)

        elif command == "/today":
            self._handle_today()

        elif command == "/stats":
            self._handle_stats()

        elif command == "/trades":
            self._handle_trades()

        elif command == "/pause":
            self._handle_pause()

        elif command == "/resume":
            self._handle_resume()

        elif command == "/settings":
            self._handle_settings()

        elif command == "/scan":
            self._handle_scan()

        elif command == "/reset":
            self._handle_reset()

        elif command == "/symbols":
            self._handle_symbols()

        elif command.startswith("/exclude"):
            self._handle_exclude(command)

        elif command.startswith("/include"):
            self._handle_include(command)

    def _handle_status(self, full: bool = False):
        rich_msg = self._build_rich_status() if self.get_dashboard_fn else None
        if rich_msg:
            self._reply(rich_msg)
            return

        if self.get_trade_context_fn:
            try:
                open_trade, balance = self.get_trade_context_fn()
                if open_trade:
                    symbol = open_trade.get('symbol_display', open_trade.get('symbol', '?'))
                    d = open_trade.get('direction', '?')
                    entry = open_trade.get('entry', 0.0)
                    upnl = open_trade.get('unrealized_pnl', 0.0)
                    pnl_str = f"{'+' if upnl >= 0 else ''}${upnl:.2f}"
                    msg = (
                        f"📊 <b>Active Position Status</b>\n"
                        f"━━━━━━━━━━━━━━━━\n"
                        f"Symbol: <b>{symbol}</b> ({d})\n"
                        f"Entry: <code>{entry:,.4f}</code>\n"
                        f"Floating P&L: <b>{pnl_str}</b>\n"
                        f"Account Balance: ${balance:,.2f}"
                    )
                else:
                    msg = f"ℹ️ <b>No open positions.</b>\nAccount Balance: ${balance:,.2f}"
            except Exception as e:
                msg = f"⚠️ Error fetching status: {e}"
        else:
            msg = "📊 <b>System Active</b> — Monitoring market signals."

        # Attempt to capture and send dashboard screenshot
        screenshot_path = _capture_dashboard_screenshot()
        if screenshot_path and os.path.exists(screenshot_path):
            sent = self._send_photo(screenshot_path, caption=msg)
            try:
                os.remove(screenshot_path)
            except Exception:
                pass
            if not sent:
                self._reply(msg)
        else:
            self._reply(msg)

    def _build_rich_status(self) -> Optional[str]:
        """Added by patch. Builds a /status message that mirrors what the
        console prints every tick — signal, indicators, MTF/news/levels/
        pattern context, open trade, and balance/risk stats."""
        try:
            d = self.get_dashboard_fn()
        except Exception as e:
            log.errors.warning(f"[Telegram] get_dashboard_fn failed: {e}")
            return None
        if not d:
            return None

        def esc(v):
            return str(v) if v is not None else "—"

        lines = []
        lines.append("📊 <b>GeeTools Trader — Live Status</b>")
        lines.append(DIVIDER)
        lines.append("")
        lines.append(f"<b>{esc(d.get('symbol'))}</b>  ({esc(d.get('market'))})  #{esc(d.get('iteration'))}")
        lines.append(f"<code>{d.get('price', 0):,.4f}</code>")
        lines.append("")

        sig    = esc(d.get('signal'))
        conf   = d.get('confidence', 0) or 0
        regime = esc(d.get('regime'))
        sig_emoji = {"BUY": "🟢", "SELL": "🔴", "WATCH": "🟡", "HOLD": "⚪"}.get(sig, "⚪")
        lines.append(f"{sig_emoji} <b>{sig}</b>  ·  {conf:.0f}% confidence  ·  {regime}")
        lines.append(f"Buy {d.get('buy_score', 0):.0f}%  vs  Sell {d.get('sell_score', 0):.0f}%")
        lines.append("")

        ind = d.get("indicators") or {}
        if ind:
            stoch_str = f"{ind.get('stoch_k', 0):.0f}/{ind.get('stoch_d', 0):.0f}"
            vwap_str  = "Above" if ind.get('price_vs_vwap', 0) >= 0 else "Below"
            lines.append("<pre>")
            lines.append(f"{'RSI':<8}{ind.get('rsi', 0):>16.1f}")
            lines.append(f"{'ADX':<8}{ind.get('adx', 0):>16.1f}")
            lines.append(f"{'MACD':<8}{ind.get('macd_hist', 0):>+16.5f}")
            lines.append(f"{'ATR':<8}{ind.get('atr', 0):>16.4f}")
            lines.append(f"{'VWAP':<8}{vwap_str:>16}")
            lines.append(f"{'Vol':<8}{ind.get('vol_ratio', 0):>15.2f}x")
            lines.append(f"{'Stoch':<8}{stoch_str:>16}")
            lines.append(f"{'Mom':<8}{ind.get('momentum', 0):>+15.2f}%")
            lines.append("</pre>")

        bd = (d.get("breakdown") or {}).get("BUY" if conf and d.get('buy_score', 0) >= d.get('sell_score', 0) else "SELL", {})
        if bd:
            lines.append("📐 <b>Breakdown</b>")
            lines.append("<pre>")
            for k, v in bd.items():
                label = k.replace('_', ' ').capitalize()
                lines.append(f"{label:<14}{v:>12.0f}%")
            lines.append("</pre>")

        gate_summary = d.get("gate_summary")  # added by patch v6
        if gate_summary and not d.get("open_trade"):
            lines.append(f"🎯 Gate: {esc(gate_summary)}")

        ctx_parts = []
        mtf = d.get("mtf") or {}
        if mtf.get("score") is not None:
            ctx_parts.append(f"{'✅' if mtf.get('aligned') else '❌'} MTF {mtf.get('score', 0):.0f}%")
        cal = d.get("calendar") or {}
        if cal:
            ctx_parts.append(f"📰 {'CLEAR' if cal.get('safe', True) else 'BLOCKED'}")
        lvl = d.get("levels") or {}
        if lvl.get("zone"):
            ctx_parts.append(f"📍 {lvl.get('zone')}")
        pat = d.get("pattern") or {}
        if pat.get("name"):
            ctx_parts.append(f"🕯️ {pat.get('name')} ({pat.get('bias')})")
        if ctx_parts:
            lines.append("  ·  ".join(ctx_parts))

        sess = d.get("session") or {}
        if sess:
            lines.append(
                f"🕐 {sess.get('name','—')} ({sess.get('quality','—')})"
                f"{'  ⚠️ dead zone' if sess.get('dead_zone') else ''}"
            )

        lines.append("")
        lines.append(DIVIDER)
        lines.append("")

        risk = d.get("risk") or {}   # moved up by patch v3 so Total/Risked/Available can use it
        bal  = risk.get("balance", 0.0)

        ot = d.get("open_trade")
        if ot:
            direction = esc(ot.get("direction"))
            entry     = ot.get("entry", 0.0)
            live      = ot.get("live_price", entry)
            sl        = ot.get("sl", 0.0)
            tp        = ot.get("tp1", ot.get("tp", 0.0))
            upnl      = ((live - entry) if direction == "BUY" else (entry - live)) * ot.get("qty", 0.0)
            trail     = " 📈TRAIL" if ot.get("trail_activated") else ""
            be        = " 🛡️BE" if ot.get("breakeven_set") else ""
            dir_emoji = "🟢" if direction == "BUY" else "🔴"
            lines.append(
                f"📌 <b>{dir_emoji} {direction}</b> {esc(ot.get('symbol_display', ot.get('symbol')))}"
                f" @ {entry:,.4f}{trail}{be}"
            )
            upnl_str = f"{'+' if upnl >= 0 else ''}{upnl:.2f}"
            lines.append("<pre>")
            lines.append(f"{'Stop':<8}{sl:>18,.4f}")
            lines.append(f"{'Target':<8}{tp:>18,.4f}")
            lines.append(f"{'uPnL':<8}{upnl_str:>18}")
            lines.append("</pre>")
            _risked = ot.get("risk_usd", 0.0)  # added by patch v3
            _avail  = bal - _risked
            lines.append(
                f"💵 Total ${bal:,.2f}  ·  Risked ${_risked:,.2f}  ·  Free ${_avail:,.2f}"
            )
        else:
            lines.append("🟡 No open position — watching")

        lines.append("")

        stats = d.get("stats") or {}
        if risk or stats:
            spnl = risk.get("session_pnl", 0.0)
            wr = stats.get("win_rate", 0)
            trades = stats.get("total_trades", 0)
            total_pl = stats.get("total_pl", 0)
            lines.append(f"⚖️ Balance: <b>${bal:,.2f}</b>")
            lines.append(
                f"📊 Session {'+' if spnl>=0 else ''}{spnl:.2f}  ·  "
                f"WR {wr}%  ·  Trades {trades}  ·  P&L {'+' if total_pl>=0 else ''}{total_pl:.2f}"
            )
            cl = risk.get("consecutive_losses", 0)
            if cl:
                lines.append(f"⚠️ {cl} consecutive loss(es)")

        updated = d.get("updated")
        if updated:
            lines.append("")
            lines.append(f"<i>Updated: {updated}</i>")

        return "\n".join(lines)

    # --- New commands (added by patch v3) -----------------------------------
    def _handle_today(self):
        if not self.get_dashboard_fn:
            self._reply("⚠️ Not available yet.")
            return
        d = self.get_dashboard_fn() or {}
        risk = d.get("risk") or {}
        gain   = risk.get("daily_gain", 0.0)
        loss   = risk.get("daily_loss", 0.0)
        target = risk.get("daily_profit_target", 0.0)
        limit  = risk.get("daily_loss_limit", 0.0)
        net    = gain - loss
        lines = [
            "📅 <b>Today</b>",
            "━━━━━━━━━━━━━━━━",
            f"Realized: <b>{'+' if net >= 0 else ''}{net:.2f}</b>  (Gain +{gain:.2f} / Loss -{loss:.2f})",
        ]
        if target:
            pct = min(100, gain / target * 100)
            lines.append(f"Profit target: ${gain:.2f} / ${target:.2f}  ({pct:.0f}%)")
        if limit:
            pct2 = min(100, loss / limit * 100)
            lines.append(f"Loss limit: ${loss:.2f} / ${limit:.2f}  ({pct2:.0f}%)")
        if risk.get("paused") or (target and gain >= target) or (limit and loss >= limit):
            lines.append("⛔ No new trades right now — scanning continues.")
        self._reply("\n".join(lines))

    def _handle_stats(self):
        if not self.get_dashboard_fn:
            self._reply("⚠️ Not available yet.")
            return
        d = self.get_dashboard_fn() or {}
        s = d.get("stats") or {}
        if not s or not s.get("total_trades"):
            self._reply("📈 No closed trades yet.")
            return
        lines = [
            "📈 <b>Performance Report</b>",
            "━━━━━━━━━━━━━━━━",
            f"Trades: <b>{s.get('total_trades', 0)}</b>  ·  Win Rate: <b>{s.get('win_rate', 0)}%</b>",
            f"Total P&amp;L: <b>{'+' if s.get('total_pl', 0) >= 0 else ''}{s.get('total_pl', 0):.2f}</b>  ·  "
            f"Profit Factor: <b>{s.get('profit_factor', 0)}</b>",
            f"Avg Win: +{s.get('avg_win', 0):.2f}  ·  Avg Loss: {s.get('avg_loss', 0):.2f}",
            f"Best: +{s.get('best_trade', 0):.2f}  ·  Worst: {s.get('worst_trade', 0):.2f}",
            f"Win Streak: {s.get('win_streak', 0)}  ·  Loss Streak: {s.get('loss_streak', 0)}",
            f"Max Drawdown: ${s.get('max_drawdown', 0):.2f} ({s.get('max_dd_pct', 0)}%)",
            f"Sharpe: {s.get('sharpe', 0)}  ·  Sortino: {s.get('sortino', 0)}",
            f"Avg Hold: {s.get('avg_hold_min', 0):.0f} min",
        ]
        self._reply("\n".join(lines))

    def _handle_trades(self):
        if not self.get_dashboard_fn:
            self._reply("⚠️ Not available yet.")
            return
        d = self.get_dashboard_fn() or {}
        trades = (d.get("recent_trades") or [])[-10:]
        if not trades:
            self._reply("📜 No closed trades yet.")
            return
        lines = ["📜 <b>Last Trades</b>", "━━━━━━━━━━━━━━━━"]
        for t in reversed(trades):
            sym    = t.get("symbol_display", t.get("symbol", "?"))
            direc  = t.get("direction", "?")
            pnl    = t.get("pnl", 0.0)
            result = t.get("result", "")
            emoji  = "💰" if pnl > 0 else "💸" if pnl < 0 else "➖"
            lines.append(f"{emoji} {sym} {direc}  {'+' if pnl >= 0 else ''}{pnl:.2f}  ({result})")
        self._reply("\n".join(lines))

    def _handle_pause(self):
        if self.pause_fn:
            self.pause_fn()
            self._reply("⏸ <b>Trading paused.</b> No new trades will open. Scanning continues. Send /resume to re-enable.")
        else:
            self._reply("⚠️ Pause not connected.")

    def _handle_resume(self):
        if self.resume_fn:
            self.resume_fn()
            self._reply("▶️ <b>Trading resumed.</b> New trades can open again.")
        else:
            self._reply("⚠️ Resume not connected.")

    def _handle_settings(self):
        self._send_keyboard(self._settings_text(), self._settings_keyboard())

    def _handle_reset(self):
        """Added. Shows options for clearing the consecutive-loss block."""
        kb = {
            "inline_keyboard": [
                [{"text": "🔄 Reset Consecutive-Loss Now", "callback_data": "reset:now"}],
                [{"text": "⏰ Consecutive-Loss in 2h", "callback_data": "reset:2"}],
                [{"text": "⏰ Consecutive-Loss in 6h", "callback_data": "reset:6"}],
                [{"text": "📅 Consecutive-Loss Tomorrow", "callback_data": "reset:tomorrow"}],
                [{"text": "🔄 Reset Daily Loss Cap Now", "callback_data": "dreset:now"}],  # added
                [{"text": "⏰ Daily Loss Cap in 2h", "callback_data": "dreset:2"}],  # added
            ]
        }
        self._send_keyboard(
            "🔁 <b>Reset Trading Blocks</b>\n"
            f"{DIVIDER}\n\n"
            "These are TWO separate blocks — check which one is actually\n"
            "active with /status or /today before choosing:\n\n"
            "<b>Consecutive-loss</b> — trips after repeated losing trades\n"
            "<b>Daily loss cap</b> — trips once today's realized loss hits\n"
            "the daily limit, independent of streaks",
            kb,
        )

    def _handle_symbols(self):
        """Added. Per-symbol win rate / P&L / profit factor breakdown."""
        if not self.get_symbol_stats_fn:
            self._reply("⚠️ Not available yet.")
            return
        stats = self.get_symbol_stats_fn() or {}
        if not stats:
            self._reply("📊 No closed trades yet.")
            return
        excluded = getattr(config, 'excluded_symbols', []) or []
        lines = ["📊 <b>Performance by Symbol</b>", DIVIDER, ""]
        for sym, s in sorted(stats.items(), key=lambda kv: kv[1]['total_pnl']):
            tag = " 🚫 excluded" if sym.replace('/', '') in excluded or sym in excluded else ""
            pnl_str = f"{'+' if s['total_pnl'] >= 0 else ''}{s['total_pnl']:.2f}"
            lines.append(f"<b>{sym}</b>{tag}")
            lines.append(
                f"<pre>{'Trades':<10}{s['trades']:>8}\n"
                f"{'Win Rate':<10}{s['win_rate']:>7.1f}%\n"
                f"{'P&L':<10}{pnl_str:>8}\n"
                f"{'PF':<10}{s['profit_factor']:>8.2f}</pre>"
            )
        lines.append(f"<i>{datetime.now(timezone.utc).strftime('%H:%M:%S UTC')}</i>")
        self._reply("\n".join(lines))

    def _handle_exclude(self, command: str):
        """Added. /exclude XAUUSD — stops scanning/trading that symbol."""
        parts = command.split()
        if len(parts) < 2:
            self._reply("Usage: /exclude SYMBOL (e.g. /exclude XAUUSD)")
            return
        sym = parts[1].upper().replace('/', '')
        if self.exclude_symbol_fn:
            self.exclude_symbol_fn(sym)
            self._reply(f"🚫 <b>{sym}</b> excluded — will not be scanned or traded.")
        else:
            self._reply("⚠️ Not connected.")

    def _handle_include(self, command: str):
        """Added. /include XAUUSD — resumes scanning/trading that symbol."""
        parts = command.split()
        if len(parts) < 2:
            self._reply("Usage: /include SYMBOL (e.g. /include XAUUSD)")
            return
        sym = parts[1].upper().replace('/', '')
        if self.include_symbol_fn:
            self.include_symbol_fn(sym)
            self._reply(f"✅ <b>{sym}</b> re-included — scanning/trading resumed.")
        else:
            self._reply("⚠️ Not connected.")

    def _handle_scan(self):
        """Restored by fixup patch (originally patch v6). Triggers an
        immediate rescan — same as the dashboard's Force Scan button."""
        if self.force_scan_fn:
            self.force_scan_fn()
            self._reply("⚡ <b>Force scan triggered.</b> Next tick will rescan all symbols.")
        else:
            self._reply("⚠️ Force scan not connected.")

    def _settings_text(self) -> str:
        s = self.get_settings_fn() if self.get_settings_fn else {}
        style_label = {"scalp": "SCALP", "day_trade": "DAY TRADE", "swing_trade": "SWING"}
        market_label = {"both": "CRYPTO + FOREX", "crypto_only": "CRYPTO ONLY", "forex_only": "FOREX ONLY"}
        style = s.get('trading_style', 'scalp')
        market = s.get('market_mode', 'both')
        trading_emoji = "⏸️" if s.get('paused') else "▶️"
        return (
            "⚙️ <b>Bot Settings</b>\n"
            f"{DIVIDER}\n\n"
            f"📊 Trading Style: <b>{style_label.get(style, style.upper())}</b>\n"
            f"🕐 Schedule: <b>{s.get('schedule_mode', 'day_only').upper()}</b>\n"
            f"🌐 Market Mode: <b>{market_label.get(market, market.upper())}</b>\n"
            f"{trading_emoji} Trading: <b>{'PAUSED' if s.get('paused') else 'ACTIVE'}</b>\n"
            "\nTap a button to change."
        )

    def _settings_keyboard(self) -> dict:
        s = self.get_settings_fn() if self.get_settings_fn else {}
        style_label = {"scalp": "Scalp", "day_trade": "Day Trade", "swing_trade": "Swing"}
        market_label = {"both": "Crypto + Forex", "crypto_only": "Crypto Only", "forex_only": "Forex Only"}
        style    = s.get("trading_style", "scalp")
        sched    = s.get("schedule_mode", "day_only")
        market   = s.get("market_mode", "both")
        paused   = s.get("paused", False)
        return {
            "inline_keyboard": [
                [{"text": f"📊 Style: {style_label.get(style, style)} (tap to cycle)",
                  "callback_data": "settings:style"}],
                [{"text": f"🕐 Schedule: {sched.upper()} (tap to switch)",
                  "callback_data": "settings:sched"}],
                [{"text": f"🌐 Market: {market_label.get(market, market)} (tap to cycle)",
                  "callback_data": "settings:market"}],
                [{"text": f"{'⏸ PAUSED — tap to resume' if paused else '▶️ ACTIVE — tap to pause'}",
                  "callback_data": "settings:pause"}],
                [{"text": "🔄 Refresh", "callback_data": "settings:refresh"}],
            ]
        }

    def _process_callback(self, callback: dict):
        """Handles taps on inline keyboard buttons (e.g. from /settings)."""
        msg = callback.get("message", {}) or {}
        chat_id = str(msg.get("chat", {}).get("id"))
        if chat_id != self.chat_id:
            return
        data       = callback.get("data", "")
        cb_id      = callback.get("id")
        message_id = msg.get("message_id")

        _settings_toast = None  # added — confirmation text for the toggles below
        _style_labels  = {"scalp": "Scalp", "day_trade": "Day Trade", "swing_trade": "Swing"}
        _market_labels = {"both": "Crypto + Forex", "crypto_only": "Crypto Only", "forex_only": "Forex Only"}
        if data == "settings:style" and self.cycle_style_fn:
            self.cycle_style_fn()
            _s = self.get_settings_fn() if self.get_settings_fn else {}
            _settings_toast = f"✅ Style: {_style_labels.get(_s.get('trading_style'), _s.get('trading_style', '?'))}"
        elif data == "settings:sched" and self.toggle_schedule_fn:
            self.toggle_schedule_fn()
            _s = self.get_settings_fn() if self.get_settings_fn else {}
            _settings_toast = f"✅ Schedule: {str(_s.get('schedule_mode', '?')).upper()}"
        elif data == "settings:market" and self.cycle_market_mode_fn:
            self.cycle_market_mode_fn()
            _s = self.get_settings_fn() if self.get_settings_fn else {}
            _settings_toast = f"✅ Market: {_market_labels.get(_s.get('market_mode'), _s.get('market_mode', '?'))}"
        elif data == "settings:pause" and self.toggle_pause_fn:
            self.toggle_pause_fn()
            _s = self.get_settings_fn() if self.get_settings_fn else {}
            _settings_toast = f"✅ Trading: {'Paused' if _s.get('paused') else 'Active'}"
        elif data.startswith("reset:") and self.reset_losses_fn:  # added
            _when = data.split(":", 1)[1]
            self.reset_losses_fn(_when)
            _label = {"now": "immediately", "tomorrow": "at tomorrow's UTC midnight"}.get(_when, f"in {_when}h")
            if cb_id:
                self._answer_callback(cb_id)
            if message_id:
                self._edit_message(message_id, f"✅ <b>Consecutive-loss block will clear {_label}.</b>", None)
            return
        elif data.startswith("dreset:") and self.reset_daily_loss_fn:  # added
            _when = data.split(":", 1)[1]
            self.reset_daily_loss_fn(_when)
            _label = {"now": "immediately"}.get(_when, f"in {_when}h")
            if cb_id:
                self._answer_callback(cb_id)
            if message_id:
                self._edit_message(message_id, f"✅ <b>Daily loss cap will clear {_label}.</b>", None)
            return
        elif data == "profitcap:continue" and self.bypass_profit_cap_fn:  # added
            self.bypass_profit_cap_fn()
            if cb_id:
                self._answer_callback(cb_id)
            if message_id:
                self._edit_message(message_id, "✅ <b>Continuing to trade for the rest of today.</b>", None)
            return
        elif data == "profitcap:stop" and self.decline_profit_cap_fn:  # added
            self.decline_profit_cap_fn()
            if cb_id:
                self._answer_callback(cb_id)
            if message_id:
                self._edit_message(message_id, "🛑 <b>Stopped for today — today's profit is locked in.</b>", None)
            return
        # "settings:refresh" falls through — just re-renders current state

        if cb_id:
            self._answer_callback(cb_id, text=_settings_toast)  # added — shows the confirmation toast
        if message_id:
            self._edit_message(message_id, self._settings_text(), self._settings_keyboard())

    def _answer_callback(self, callback_id: str, text: str = None):
        """text added — shows as a small native toast popup at the top of
        the screen the instant the button is tapped, without sending a new
        chat message. Existing callers passing no text are unaffected."""
        try:
            _payload = {"callback_query_id": callback_id}
            if text:
                _payload["text"] = text
            requests.post(f"{TELEGRAM_API}{self.token}/answerCallbackQuery",
                          json=_payload, timeout=8)
        except Exception:
            pass

    def _edit_message(self, message_id, text: str, keyboard: dict):
        try:
            requests.post(f"{TELEGRAM_API}{self.token}/editMessageText", json={
                "chat_id": self.chat_id, "message_id": message_id,
                "text": text, "parse_mode": "HTML", "reply_markup": keyboard,
            }, timeout=8)
        except Exception as e:
            log.errors.warning(f"[Telegram] Edit message failed: {e}")

    def _send_keyboard(self, text: str, keyboard: dict):
        try:
            requests.post(f"{TELEGRAM_API}{self.token}/sendMessage", json={
                "chat_id": self.chat_id, "text": text,
                "parse_mode": "HTML", "reply_markup": keyboard,
            }, timeout=8)
        except Exception as e:
            log.errors.warning(f"[Telegram] Send keyboard failed: {e}")

    def _handle_close(self):
        """Executes manual close request and reports back via Telegram."""
        if self.close_trade_fn:
            try:
                pnl, exit_price = self.close_trade_fn()
                if exit_price is not None:
                    pnl_str = f"{'+' if pnl >= 0 else ''}${pnl:.2f}"
                    msg = (
                        "⛔ <b>Manual Close Executed</b>\n"
                        "━━━━━━━━━━━━━━━━\n"
                        "Trade closed successfully via Telegram.\n"
                        f"Exit Price: <code>{exit_price:,.4f}</code>\n"
                        f"Realized P&L: <b>{pnl_str}</b>"
                    )
                else:
                    msg = "ℹ️ No open trade to close."
            except Exception as e:
                msg = f"⚠️ Failed to execute manual close: {e}"
        else:
            msg = "⚠️ Manual close function not connected."
        self._reply(msg)


    def _reply(self, text: str):
        _send_raw(self.token, self.chat_id, text)

    def _send_photo(self, photo_path: str, caption: str = "") -> bool:
        """Sends an image with caption to the configured Telegram chat."""
        try:
            url = f"{TELEGRAM_API}{self.token}/sendPhoto"
            with open(photo_path, "rb") as photo_file:
                resp = requests.post(
                    url,
                    data={"chat_id": self.chat_id, "caption": caption, "parse_mode": "HTML"},
                    files={"photo": photo_file},
                    timeout=15
                )
            return resp.status_code == 200
        except Exception as e:
            log.runtime.warning(f"[Telegram] Failed to send screenshot photo: {e}")
            return False

_cmd_handler = None

def start_command_listener(get_trade_context_fn: Optional[Callable] = None, close_trade_fn: Optional[Callable] = None,
                            get_dashboard_fn: Optional[Callable] = None, pause_fn: Optional[Callable] = None,
                            resume_fn: Optional[Callable] = None, get_settings_fn: Optional[Callable] = None,
                            toggle_scalp_fn: Optional[Callable] = None, toggle_schedule_fn: Optional[Callable] = None,
                            toggle_pause_fn: Optional[Callable] = None,
                            force_scan_fn: Optional[Callable] = None,
                            cycle_style_fn: Optional[Callable] = None,
                            cycle_market_mode_fn: Optional[Callable] = None,
                            reset_losses_fn: Optional[Callable] = None,  # added by fixup
                            reset_daily_loss_fn: Optional[Callable] = None,  # added
                            exclude_symbol_fn: Optional[Callable] = None,    # added
                            include_symbol_fn: Optional[Callable] = None,    # added
                            get_symbol_stats_fn: Optional[Callable] = None,  # added
                            bypass_profit_cap_fn: Optional[Callable] = None,   # added
                            decline_profit_cap_fn: Optional[Callable] = None): # added
    """Initializes and starts the Telegram Command Listener."""
    global _cmd_handler
    token, chat_id, enabled = _get_config()
    if not enabled:
        return
    if _cmd_handler is None:
        _cmd_handler = TelegramCommandHandler(
            token, chat_id, get_trade_context_fn, close_trade_fn, get_dashboard_fn,
            pause_fn=pause_fn, resume_fn=resume_fn, get_settings_fn=get_settings_fn,
            toggle_scalp_fn=toggle_scalp_fn, toggle_schedule_fn=toggle_schedule_fn,
            toggle_pause_fn=toggle_pause_fn,
            force_scan_fn=force_scan_fn,
            cycle_style_fn=cycle_style_fn,
            reset_losses_fn=reset_losses_fn,  # added by fixup
            cycle_market_mode_fn=cycle_market_mode_fn,
            reset_daily_loss_fn=reset_daily_loss_fn,    # added
            exclude_symbol_fn=exclude_symbol_fn,        # added
            include_symbol_fn=include_symbol_fn,        # added
            get_symbol_stats_fn=get_symbol_stats_fn,    # added
            bypass_profit_cap_fn=bypass_profit_cap_fn,    # added
            decline_profit_cap_fn=decline_profit_cap_fn,  # added
        )
        _cmd_handler.start()


def notify_trade_status_update(active_trades: list, balance: float):
    """Formats and sends a detailed update of open positions including live price & dynamic PnL."""
    if not active_trades:
        msg = (
            f"🔄 <b>ACTIVE POSITION STATUS</b>\n"
            f"━━━━━━━━━━━━━━━━\n"
            f"<b>Status:</b> No active positions\n"
            f"<b>Account Balance:</b> ${balance:,.2f}\n"
            f"<i>{datetime.now().strftime('%H:%M:%S UTC')}</i>"
        )
    else:
        msg = f"📊 <b>ACTIVE POSITION STATUS</b>\n━━━━━━━━━━━━━━━━\n"
        for t in active_trades:
            symbol     = t.get('symbol_display', t.get('symbol', '?'))
            direction  = t.get('direction', '?')
            entry      = t.get('entry', 0.0)
            curr_price = t.get('current_price', t.get('last_price', entry))
            sl         = t.get('sl', 0.0)
            tp1        = t.get('tp1', t.get('tp', 0.0))
            risk       = t.get('risk_usd', 0.0)
            upnl       = t.get('unrealized_pnl', 0.0)
            
            pnl_emoji = "🟢" if upnl >= 0 else "🔴"
            pnl_str   = f"+${upnl:,.2f}" if upnl >= 0 else f"-${abs(upnl):,.2f}"
            
            msg += (
                f"<b>{symbol}</b> ({direction})\n"
                f"• Entry Price: <code>{entry:,.4f}</code>\n"
                f"• Current Price: <code>{curr_price:,.4f}</code>\n"
                f"• SL / TP: <code>{sl:,.4f}</code> / <code>{tp1:,.4f}</code>\n"
                f"• Risked: ${risk:,.2f}\n"
                f"• Floating P&L: {pnl_emoji} <b>{pnl_str}</b>\n"
                f"━━━━━━━━━━━━━━━━\n"
            )
        msg += f"<b>Account Balance:</b> ${balance:,.2f}\n"
        msg += f"<i>{datetime.now().strftime('%H:%M:%S UTC')}</i>"

    send(msg, key="status_update", rate_limit=5)


def format_status_message(trade, balance):
    if not trade:
        return (
            "📊 *GeeTools Trader Status*\n"
            "━━━━━━━━━━━━━━━━\n"
            "🟡 *Position Status:* No active trade\n"
            f"💰 *Account Balance:* ${balance:,.2f}\n"
            "📡 *Bot Engine:* Running (24/7 VPS)"
        )
    
    sym = trade.get("symbol_display", trade.get("symbol", "N/A"))
    dir_str = trade.get("direction", "N/A")
    entry = trade.get("entry", 0.0)
    cp = trade.get("current_price", entry)
    upnl = trade.get("unrealized_pnl", 0.0)
    sl = trade.get("sl", 0.0)
    tp = trade.get("tp", 0.0)
    
    pnl_icon = "🟢" if upnl >= 0 else "🔴"
    pnl_sign = "+" if upnl >= 0 else ""
    
    return (
        "📊 *Active Position Status*\n"
        "━━━━━━━━━━━━━━━━\n"
        f"💎 *Symbol:* {sym} ({dir_str})\n"
        f"🎯 *Entry Price:* ${entry:,.4f}\n"
        f"📈 *Current Price:* ${cp:,.4f}\n"
        f"🛡️ *Stop Loss:* ${sl:,.4f}\n"
        f"🎯 *Take Profit:* ${tp:,.4f}\n"
        f"{pnl_icon} *Floating P&L:* {pnl_sign}${upnl:,.2f}\n"
        "━━━━━━━━━━━━━━━━\n"
        f"💰 *Account Balance:* ${balance:,.2f}"
    )


def format_periodic_log(trade, balance, duration_mins=0):
    if not trade:
        return (
            "⏱️ *ACTIVE TRADE LOG & STATUS*\n"
            "━━━━━━━━━━━━━━━━\n"
            "Active Positions: 0\n"
            f"Account Balance: ${balance:,.2f}"
        )
    
    sym = trade.get("symbol_display", trade.get("symbol", "N/A"))
    dir_str = trade.get("direction", "N/A")
    entry = trade.get("entry", 0.0)
    cp = trade.get("current_price", entry)
    upnl = trade.get("unrealized_pnl", 0.0)
    sl = trade.get("sl", 0.0)
    tp = trade.get("tp", 0.0)
    pnl_icon = "🟢" if upnl >= 0 else "🔴"
    pnl_sign = "+" if upnl >= 0 else ""
    
    return (
        "⏱️ *ACTIVE TRADE LOG & STATUS*\n"
        "━━━━━━━━━━━━━━━━\n"
        "Active Positions: 1\n"
        f"Floating P&L: {pnl_icon} {pnl_sign}${upnl:,.2f}\n"
        f"Account Balance: ${balance:,.2f}\n"
        "━━━━━━━━━━━━━━━━\n"
        f"#1 {sym} ({dir_str})\n"
        f"Entry: {entry:,.4f} | Cur: {cp:,.4f}\n"
        f"SL: {sl:,.4f} | TP: {tp:,.4f}\n"
        f"P&L: {pnl_sign}${upnl:,.2f} | Open: {duration_mins}m"
    )
