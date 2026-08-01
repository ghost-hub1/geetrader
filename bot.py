from session import is_weekend_pause, can_trade_now, can_scan_symbol, is_forex_weekend_closed  # added by patch v2
"""
GeeTools Trader v4.0 — Main Bot Loop
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
New in v3.0:
  + Multi-timeframe confirmation (1H/1H/15M must agree)
  + Economic calendar news guard (blocks trades during high-impact events)
  + Support/resistance level context (don't buy into resistance)
  + Candlestick pattern confirmation layer
  + Correlation filter (blocks double-exposure on correlated pairs)
  + Trailing stop (locks in profit as trade moves in your favour)
  + Breakeven stop (moves SL to entry once trade is 0.5R profitable)
  + Recovery mode (halves position size after 2 consecutive losses)
"""

import time
import sys
from datetime import datetime
from collections import deque  # added by patch v10
from typing import Optional, Dict, List

from rich.console import Console
from rich.table   import Table
from rich.panel   import Panel
from rich         import box
from rich.text    import Text
_console = Console()

import config
import logger as log
import storage
from brokers.registry import BrokerRegistry, ScanResult
from brokers.base     import Candle, Symbol
from indicators       import compute_all
from signals          import compute_signal, detect_regime, Signal
from risk             import RiskEngine
from trade_stats      import compute as compute_stats, equity_curve, compute_stats_by_symbol  # added compute_stats_by_symbol
from timeframes       import check_mtf_alignment
from news_guard       import check_calendar
from levels           import detect_levels
from patterns         import detect_patterns
from correlation      import check_correlation, get_exposure_summary
from filter_engine    import run_gate
from session          import get_session, should_skip_session, get_position_size_modifier  # added by patch v2
from divergence       import detect_divergence
import adaptive_weights
import telegram_notify as tg

START_BALANCE = config.trading.start_balance
# Calculate actual running balance from trade history (single source of
# truth — added by patch v2, self-heals instead of trusting one field)
CURRENT_BALANCE = storage.resolve_balance(START_BALANCE)

# ── Console helpers ────────────────────────────────────────────────────────────
def _sig_color(s):
    return {"BUY":"bold green","SELL":"bold red","WATCH":"bold yellow"}.get(s,"dim white")

def _regime_color(r):
    if "Trend" in r:    return "green"
    if "Volatile" in r: return "red"
    if "Low" in r:      return "yellow"
    return "cyan"

def _market_color(m):
    return {"Crypto":"cyan","Forex":"magenta","Gold":"yellow"}.get(m,"white")

def _conf_bar(conf):
    filled  = int(conf / 10)
    bar_str = "█" * filled + "░" * (10 - filled)
    color   = "green" if conf >= 70 else "yellow" if conf >= 50 else "red"
    return bar_str, color


def _normalize_chart_symbol(symbol: str) -> str:
    """Formats broker symbols to standard TradingView standard mapping."""
    clean = symbol.replace("/", "").replace("_", "")
    if "XAU" in clean or "GOLD" in clean:
        return "OANDA:XAUUSD"
    if len(clean) == 6 and not any(char.isdigit() for char in clean):
        return f"OANDA:{clean}"
    return clean

def _to_dicts(candles) -> List[Dict]:
    return [{"time":c.time,"open":c.open,"high":c.high,
             "low":c.low,"close":c.close,"volume":c.volume}
            for c in candles]


# ── Multi-market scanner ───────────────────────────────────────────────────────
def scan_all(registry: BrokerRegistry):
    threshold = 50.0  # Default fallback
    # Weekend guard (added by patch v2): don't even scan forex/gold while
    # that market is closed — only crypto gets scanned on weekends.
    pairs = [p for p in registry.all_symbols() if can_scan_symbol(p[1].name)]
    _console.rule(f"[cyan]📡 SCANNING {len(pairs)} SYMBOLS[/]", style="cyan")

    best      = None
    best_conf = 0
    results   = []

    import random  # added by patch v14
    for _i, (broker, sym) in enumerate(pairs):
        if _i > 0:
            # Added by patch v14 — small random jitter between symbol fetches so
            # requests don't land at perfectly robotic fixed intervals.
            time.sleep(random.uniform(0.3, 1.2))
        try:
            candles_raw = broker.fetch_candles(sym.name, config.trading.interval)
            price       = broker.fetch_price(sym.name)
            if not candles_raw or not price or len(candles_raw) < 30:
                _console.print(f"  [dim]{sym.display:<14} — no data[/]")
                continue

            candles = _to_dicts(candles_raw)
            ind     = compute_all(candles)
            regime  = detect_regime(ind)
            sig     = compute_signal(ind, regime, symbol=sym.name)
            conf    = sig["confidence"]
            s       = sig["signal"].value

            bar_str, bar_col = _conf_bar(conf)
            mc = _market_color(sym.market_type.value)
            sc = _sig_color(s)
            rc = _regime_color(regime.value)
            _console.print(
                f"  [{mc}][{sym.market_type.value:<6}][/] [white]{sym.display:<12}[/] "
                f"[{sc}]{s:<5}[/]  [{bar_col}]{bar_str}[/] [{bar_col}]{conf}%[/]  [{rc}]{regime.value}[/]"
            )

            # Skip ranging and low-vol results — signal engine returns HOLD for these
            if sig.get("_skipped"):
                _console.print(
                    f"  [{mc}][{sym.market_type.value:<6}][/] [white]{sym.display:<12}[/] "
                    f"[dim]SKIP — {sig['_skipped']}[/]"
                )
                continue

            result = ScanResult(
                symbol=sym, price=price, candles=candles_raw,
                confidence=conf, signal=s, regime=regime.value,
                indicators=ind, broker=broker.name, market=sym.market_type.value
            )
            results.append(result)

            if s not in ("HOLD", "WATCH") and conf > best_conf:
                best_conf = conf
                best      = result

        except Exception as e:
            log.errors.warning(f"Scan error [{sym.display}]: {e}")

    if best:
        _console.print(f"  [bold green]✅ Best: {best.symbol.display} [{best.market}] {best.signal} @ {best.confidence}%[/]")
    else:
        _console.print("  [yellow]No actionable signal[/]")
    _console.rule(style="dim cyan")
    return best, results


# ── Console dashboard ──────────────────────────────────────────────────────────
def _console_print(sym_display, market, price, ind, sig, risk_eng,
                   open_trade, iteration, mtf_result=None, cal_status=None,
                   level_ctx=None, pat_ctx=None):

    bal  = risk_eng.balance
    roi  = (bal - START_BALANCE) / START_BALANCE * 100
    stats = compute_stats(storage.get_trades(), START_BALANCE)

    sig_str  = sig["signal"].value if hasattr(sig["signal"],  "value") else str(sig["signal"])
    regime_s = sig["regime"].value  if hasattr(sig["regime"],  "value") else str(sig["regime"])
    conf     = sig["confidence"]
    bar_str, bar_col = _conf_bar(conf)

    ts = datetime.now().strftime("%H:%M:%S")
    _console.rule(
        f"[bold white]GeeTools Trader v4.0[/]  [cyan]#{iteration}[/]  [dim]{ts}[/]",
        style="dim blue"
    )

    # Main info table
    t = Table(box=box.SIMPLE, show_header=False, padding=(0,1), expand=True)
    t.add_column("L",  style="dim white", width=14)
    t.add_column("V",  style="bold white")
    t.add_column("L2", style="dim white", width=14)
    t.add_column("V2", style="bold white")

    sc2 = _sig_color(sig_str)
    t.add_row("Price",    f"${price:,.4f}",
              "Signal",   f"[{sc2}]{sig_str}[/]  [{bar_col}]{bar_str}[/] [{bar_col}]{conf:.1f}%[/]")
    t.add_row("Market",   f"[{_market_color(market)}]{market}[/]",
              "Regime",   f"[{_regime_color(regime_s)}]{regime_s}[/]")

    rsi = ind.get("rsi", 0)
    rsi_c = "red" if rsi > 70 else "green" if rsi < 30 else "white"
    adx = ind.get("adx", 0)
    mh  = ind.get("macd_hist", 0)
    t.add_row("RSI",  f"[{rsi_c}]{rsi:.1f}[/]",
              "ATR",  f"{ind.get('atr',0):.4f}")
    t.add_row("ADX",  f"[{'green' if adx>25 else 'yellow'}]{adx:.1f}[/]",
              "MACD", f"[{'green' if mh>=0 else 'red'}]{mh:+.6f}[/]")

    vwap_up = ind.get("price_vs_vwap", 0) >= 0
    vol_hi  = ind.get("vol_ratio", 0) > 1.2
    t.add_row("VWAP",     f"[{'green' if vwap_up else 'red'}]{'▲ Above' if vwap_up else '▼ Below'}[/]",
              "Volume",   f"[{'green' if vol_hi else 'white'}]{'High' if vol_hi else 'Normal'} ({ind.get('vol_ratio',0):.2f}x)[/]")
    t.add_row("Stoch K/D", f"{ind.get('stoch_k',0):.1f}/{ind.get('stoch_d',0):.1f}",
              "Momentum", f"[{'green' if ind.get('momentum',0)>=0 else 'red'}]{ind.get('momentum',0):+.2f}%[/]")
    _console.print(t)

    # ── New v3 context row ─────────────────────────────────────────────────────
    ctx_parts = []

    if mtf_result:
        mtf_c = "green" if mtf_result.aligned else "red"
        ctx_parts.append(
            f"[dim]1H[/][{mtf_c}]{mtf_result.bias_1h[:4]}[/] "
            f"[dim]1H[/][{mtf_c}]{mtf_result.bias_1h[:4]}[/] "
            f"[dim]align={mtf_result.alignment_score:.0f}%[/]"
        )

    if cal_status:
        cal_c = "green" if cal_status.safe_to_trade else "red"
        cal_label = "CLEAR" if cal_status.safe_to_trade else "BLOCKED"
        ctx_parts.append(f"[dim]News:[/][{cal_c}]{cal_label}[/]")

    if level_ctx:
        zone_c = {"FREE":"green","NEAR_SUPPORT":"cyan",
                  "NEAR_RESISTANCE":"yellow","AT_LEVEL":"red"}.get(level_ctx.trading_zone,"white")
        ctx_parts.append(
            f"[dim]Zone:[/][{zone_c}]{level_ctx.trading_zone}[/] "
            f"[dim]res={level_ctx.distance_to_resistance_pct:.2f}% sup={level_ctx.distance_to_support_pct:.2f}%[/]"
        )

    if pat_ctx:
        pat_names = [p.name for p in (pat_ctx.bullish_patterns + pat_ctx.bearish_patterns + pat_ctx.neutral_patterns)]
        if pat_names:
            pat_c = "green" if pat_ctx.net_bias == "BULLISH" else "red" if pat_ctx.net_bias == "BEARISH" else "yellow"
            ctx_parts.append(f"[dim]Pattern:[/][{pat_c}]{', '.join(pat_names[:2])}[/]")

    if ctx_parts:
        _console.print("  " + "  [dim]│[/]  ".join(ctx_parts))

    # Signal breakdown
    bd       = sig.get("breakdown", {})
    best_dir = "BUY" if sig.get("buy_score", 0) >= sig.get("sell_score", 0) else "SELL"
    bk       = bd.get(best_dir, {})
    if bk:
        dims = ["trend","momentum","volume","structure","volatility","persistence"]
        parts = []
        for d_name in dims:
            v = bk.get(d_name, 0)
            c = "green" if v >= 70 else "yellow" if v >= 45 else "red"
            parts.append(f"[dim]{d_name.capitalize()}[/] [{c}]{v:.0f}%[/]")
        _console.print("  " + "  [dim]│[/]  ".join(parts))

    _console.rule(style="dim blue")

    # Status row
    if open_trade:
        d     = open_trade["direction"]
        upnl  = (price - open_trade["entry"]) if d == "BUY" else (open_trade["entry"] - price)
        upnl *= open_trade["qty"]
        trail = "  [cyan]TRAILING[/]" if open_trade.get("trail_activated") else ""
        be    = "  [green]BREAKEVEN[/]" if open_trade.get("breakeven_set") else ""
        _console.print(
            f"  [cyan]IN {d} {open_trade.get('symbol_display',open_trade.get('symbol',''))}[/]"
            f" @ ${open_trade['entry']:,.4f}  "
            f"SL [red]${open_trade['sl']:,.4f}[/]  "
            f"TP [green]${open_trade['tp']:,.4f}[/]  "
            f"uPnL [{'green' if upnl>=0 else 'red'}]${upnl:+.2f}[/]{trail}{be}"
        )
        _risked = open_trade.get("risk_usd", 0.0)  # added by patch v3
        _avail  = bal - _risked
        _console.print(
            f"  [dim]Total[/] [white]${bal:,.2f}[/]"
            f"  [dim]│[/]  [dim]Risked[/] [yellow]${_risked:,.2f}[/]"
            f"  [dim]│[/]  [dim]Available[/] [white]${_avail:,.2f}[/]"
        )
    else:
        _console.print("  [yellow]WATCHING — No open position[/]")

    bal_c = "green" if roi >= 0 else "red"
    wr    = f"{stats['win_rate']}%" if stats["total_trades"] else "—"
    pnl_s = f"[{'green' if stats['total_pl']>=0 else 'red'}]${stats['total_pl']:+.2f}[/]"
    spnl  = risk_eng.session_pnl()
    _console.print(
        f"  [dim]Balance[/] [{bal_c}]${bal:,.2f}[/] [{bal_c}]({roi:+.2f}%)[/]"
        f"  [dim]│[/]  [dim]Session[/] [{'green' if spnl>=0 else 'red'}]${spnl:+.2f}[/]"
        f"  [dim]│[/]  [dim]WR[/] [cyan]{wr}[/]"
        f"  [dim]│[/]  [dim]Trades[/] [white]{stats['total_trades']}[/]"
        f"  [dim]│[/]  [dim]P&L[/] {pnl_s}"
    )
    _console.rule(style="dim blue")


# ── Main loop ──────────────────────────────────────────────────────────────────
def run():
    _resolved_balance = storage.resolve_balance(START_BALANCE)  # added by patch v2
    log.runtime.info("=" * 60)
    log.runtime.info("GeeTools Trader v4.0 — Adaptive Intelligence Engine")
    log.runtime.info(
        f"Balance: ${_resolved_balance:,.2f}"
        + (f" (config start was ${START_BALANCE:,.2f})" if round(_resolved_balance, 2) != round(START_BALANCE, 2) else "")
    )
    _scalp_on = bool(getattr(getattr(config, 'scalp', None), 'enabled', False))
    log.runtime.info(f"Scalp Mode: {'ON — tightened SL/TP/trailing' if _scalp_on else 'OFF — swing-style exits'}")
    _sched_mode = getattr(getattr(config, 'schedule', None), 'trading_mode', 'day_only')  # added by patch v2
    log.runtime.info(f"Trading Schedule: {_sched_mode.upper()}")
    log.runtime.info("=" * 60)
    _console.print(f"  [{'bold green' if _scalp_on else 'dim'}]Scalp Mode: {'ON' if _scalp_on else 'OFF'}[/]  [dim]Schedule: {_sched_mode}[/]")

    # ── Auto-start dashboard server ────────────────────────────────────────────
    import threading as _threading
    import server as _server
    _dash_thread = _threading.Thread(
        target=_server.start, kwargs={"port": 5050}, daemon=True
    )
    _dash_thread.start()
    time.sleep(0.8)
    _console.print("  [dim cyan]Dashboard → http://localhost:5050[/]")

# ── Telegram startup & 15-Min Active Trade Heartbeat ────────────────────────
    tg.test_connection()

    def _get_trade_context():
        b = risk_eng.balance if 'risk_eng' in locals() else START_BALANCE
        t = None
        if open_trade:
            # Fetch latest live market price dynamically for status
            try:
                b_obj = registry.get_broker(open_trade.get("broker"))
                cp = b_obj.fetch_price(open_trade["symbol"]) if b_obj else open_trade.get("entry", 0.0)
            except Exception:
                cp = open_trade.get("live_price", open_trade.get("entry", 0.0))
            
            d = open_trade.get("direction", "BUY")
            e = open_trade.get("entry", 0.0)
            qty = open_trade.get("qty", 1.0)
            upnl = round(((cp - e) if d == "BUY" else (e - cp)) * qty, 2)
            t = {
                **open_trade,
                "current_price": cp,
                "unrealized_pnl": upnl,
                "pnl_percentage": round(((cp - e) / e * 100) if d == "BUY" else ((e - cp) / e * 100), 2)
            }
        return t, b

    def execute_manual_close(source: str = "MANUAL") -> tuple[Optional[float], Optional[float]]:
        """
        Closes active trade instantly at live price, realizes profit/loss,
        updates risk management and persistent storage, and sends notifications.
        """
        nonlocal open_trade
        if not open_trade:
            return None, None

        broker_obj = registry.get_broker(open_trade["broker"])
        price_val = (broker_obj.fetch_price(open_trade["symbol"]) if broker_obj else None) or open_trade.get("live_price", open_trade["entry"])
        
        # Real order execution if broker API supports position closing
        try:
            if broker_obj and hasattr(broker_obj, "close_position"):
                broker_obj.close_position(open_trade["symbol"])
        except Exception as e:
            log.errors.warning(f"[Broker Exit] Market exit execution error: {e}")

        d = open_trade["direction"]
        pnl_pts = (price_val - open_trade["entry"]) if d == "BUY" else (open_trade["entry"] - price_val)
        pnl_usd = round(pnl_pts * open_trade.get("qty", 1.0), 2)

        risk_eng.on_close(pnl_usd)
        
        record = {
            **open_trade,
            "exit": price_val,
            "pnl": pnl_usd,
            "result": f"MANUAL ({source.upper()})",
            "close_time": datetime.now().isoformat(),
            "balance_after": round(risk_eng.balance, 2)
        }
        
        storage.save_trade(record)
        
        _console.print(f"  [bold yellow]⛔ TRADE CLOSED VIA {source.upper()} @ {price_val:,.4f} | Realized PnL: ${pnl_usd:+.2f}[/]")
        log.runtime.warning(f"MANUAL CLOSE [{source}] @ {price_val:.4f} | PnL ${pnl_usd:+.2f}")

        # Send Telegram notification
        stats = compute_stats(storage.get_trades(), START_BALANCE)
        tg.notify_trade_close(record, pnl_usd, risk_eng.balance, "MANUAL", stats)
        _log_feed(f"TRADE CLOSED [{source.upper()}] @ {price_val:,.4f} | PnL ${pnl_usd:+.2f}", kind="trade")  # added by patch v10

        open_trade = None
        return pnl_usd, price_val

    def force_scan():
        """Restored by fixup patch (originally patch v6). Triggers an
        immediate rescan next tick — same effect as the dashboard's Force
        Scan button, exposed to Telegram."""
        nonlocal iteration
        iteration = 1
        _console.print("  [cyan]⚡ Force scan triggered from Telegram[/]")

    tg.start_command_listener(
        get_trade_context_fn=_get_trade_context,
        close_trade_fn=execute_manual_close,
        get_dashboard_fn=storage.get_dashboard,
        pause_fn=lambda: risk_eng.set_paused(True),                       # added by patch v3
        resume_fn=lambda: risk_eng.set_paused(False),                     # added by patch v3
        get_settings_fn=lambda: risk_eng.get_settings(),                  # added by patch v3
        toggle_scalp_fn=lambda: risk_eng.set_scalp_enabled(
            not bool(getattr(getattr(config, 'scalp', None), 'enabled', False))),
        toggle_schedule_fn=lambda: risk_eng.set_schedule_mode(
            '24_7' if getattr(getattr(config, 'schedule', None), 'trading_mode', 'day_only') == 'day_only' else 'day_only'),
        toggle_pause_fn=lambda: risk_eng.set_paused(not risk_eng.paused),
        force_scan_fn=force_scan,                                         # restored by fixup patch
        cycle_style_fn=lambda: risk_eng.cycle_trading_style(),            # completes patch v21
        cycle_market_mode_fn=lambda: risk_eng.cycle_market_mode(),        # completes patch v21
        reset_losses_fn=lambda when: risk_eng.reset_consecutive_losses(when),  # added
        reset_daily_loss_fn=lambda when: risk_eng.reset_daily_loss(when),  # added
        bypass_profit_cap_fn=lambda: risk_eng.bypass_profit_cap_today(),  # added
        decline_profit_cap_fn=lambda: risk_eng.decline_profit_cap_bypass(),  # added
        exclude_symbol_fn=lambda sym: (
            config.excluded_symbols.append(sym) if sym not in config.excluded_symbols else None
        ),  # added
        include_symbol_fn=lambda sym: (
            config.excluded_symbols.remove(sym) if sym in config.excluded_symbols else None
        ),  # added
        get_symbol_stats_fn=lambda: compute_stats_by_symbol(storage.get_trades()),  # added
    )
    def _get_active_trades_for_heartbeat():
        """Fixed by patch v17. The previous version used locals() inside a
        lambda, which can never actually reach the main loop's `price`
        variable through a closure — current_price silently always fell
        back to entry, making unrealized P&L permanently show $0.00 and
        duration always show '?m'. This reuses the same live-price fetch
        /status already uses correctly."""
        t, _ = _get_trade_context()
        if not t:
            return []
        try:
            open_dt = datetime.fromisoformat(t.get("open_time", ""))
            t["duration_mins"] = int((datetime.now() - open_dt).total_seconds() / 60)
        except Exception:
            t["duration_mins"] = "?"
        t["risk_usd"] = open_trade.get("risk_usd", 0.0) if open_trade else 0.0
        return [t]

    tg.start_periodic_heartbeat(
        get_active_trades_fn=_get_active_trades_for_heartbeat,
        get_balance_fn=lambda: risk_eng.balance,  # fixed by patch v17 — was locals()-gated, always False
        interval_minutes=15,
        only_if_active=True
    )

    registry   = BrokerRegistry()
    risk_eng   = RiskEngine(START_BALANCE)
    open_trade: Optional[Dict] = None
    iteration  = 0
    scan_every = 3
    

    # Cached context objects for display
    last_mtf   = None
    last_cal   = None
    last_lvl   = None
    last_pat   = None
    last_gate_summary = None  # added by patch v6 — shown in /status even mid-scan
    _activity_log = deque(maxlen=150)  # added by patch v10

    def _log_feed(text: str, kind: str = "info"):
        """Added by patch v10. Feeds the dashboard's Activity Log panel with
        the same key events the console prints — for when the console isn't
        visible (e.g. controlling the VPS from Termius on mobile)."""
        _activity_log.append({
            "time": datetime.now().strftime("%H:%M:%S"),
            "text": text,
            "kind": kind,  # scan | gate | trade | error | info
        })

    storage.load_trades()
    registry.ping_all()

    _console.rule("[bold cyan]🚀 GeeTools Trader v4.0[/]", style="cyan")
    _console.print("  [dim]New in v4.0:[/] Multi-Timeframe ·  News Guard · S/R Levels · Patterns · Trailing Stop")
    for b in registry.all_brokers():
        syms = ", ".join(s.display for s in b.get_symbols())
        _console.print(f"  [{_market_color(b.market_type.value)}][{b.market_type.value}][/] {b.name.upper()} — {syms}")
    _console.print(f"  Balance: [bold]${_resolved_balance:,.2f}[/]\n")  # added by patch v2

    while True:
        # Weekend forex/gold close-out (added by patch v2): crypto keeps
        # running 24/7 — only forex/gold force-closes ahead of the weekend.
        # Scanning is NOT paused here anymore; crypto keeps scanning/trading
        # and forex/gold keeps scanning right up until the weekend filter
        # in scan_all() drops it.
        if open_trade and not any(
            c in open_trade.get("symbol", "").upper()
            for c in ["BTC", "ETH", "SOL", "BNB", "XRP", "USDT"]
        ) and is_forex_weekend_closed():
            log.runtime.warning("🚨 Forex weekend close reached — auto-closing position...")
            execute_manual_close(source="WEEKEND")

        threshold = 50.0  # Default fallback
        try:
            iteration += 1

            # ── POLL FOR DASHBOARD COMMANDS ──────────────────────────────────
            try:
                import urllib.request as _ur, json as _json
                _cr = _ur.urlopen("http://localhost:5050/command", timeout=1)
                _cd = _json.loads(_cr.read())
                _cmd = _cd.get("command")
                if _cmd == "close_trade" and open_trade:
                    execute_manual_close(source="DASHBOARD")
                elif _cmd == "force_scan":
                    iteration = 1   # forces rescan next tick
                    _console.print("  [cyan]⚡ Force scan triggered from dashboard[/]")
                elif _cmd == "cycle_style":  # added by patch v21
                    _new_style = risk_eng.cycle_trading_style()
                    _console.print(f"  [cyan]📊 Trading style -> {_new_style} (from dashboard)[/]")
                elif _cmd == "cycle_market_mode":  # added by patch v21
                    _new_mode = risk_eng.cycle_market_mode()
                    _console.print(f"  [cyan]🌐 Market mode -> {_new_mode} (from dashboard)[/]")
                elif _cmd == "reset_losses":  # added
                    _when = str(_cd.get("params", {}).get("when", "now"))
                    risk_eng.reset_consecutive_losses(_when)
                    _console.print(f"  [cyan]🔁 Consecutive-loss block reset ({_when}) (from dashboard)[/]")
                elif _cmd == "bypass_profit_cap":  # added
                    risk_eng.bypass_profit_cap_today()
                    _console.print(f"  [cyan]🎯 Daily profit cap bypassed for today (from dashboard)[/]")
                elif _cmd == "decline_profit_cap":  # added
                    risk_eng.decline_profit_cap_bypass()
                    _console.print(f"  [cyan]🛑 Stopped trading for today at the profit cap (from dashboard)[/]")
                elif _cmd == "cycle_schedule":  # added by patch v21
                    _cur_sched = getattr(getattr(config, 'schedule', None), 'trading_mode', 'day_only')
                    _new_sched = '24_7' if _cur_sched == 'day_only' else 'day_only'
                    risk_eng.set_schedule_mode(_new_sched)
                    _console.print(f"  [cyan]🕐 Schedule -> {_new_sched} (from dashboard)[/]")
                elif _cmd == "toggle_pause":  # added by patch v21
                    risk_eng.set_paused(not risk_eng.paused)
                    _console.print(f"  [cyan]{'⏸ Paused' if risk_eng.paused else '▶️ Resumed'} (from dashboard)[/]")
            except Exception:
                pass   # server not ready yet or no command pending

            # ── MONITORING OPEN TRADE ────────────────────────────────────────
            if open_trade:
                broker = registry.get_broker(open_trade["broker"])
                if not broker:
                    time.sleep(config.trading.check_interval)
                    continue

                price       = broker.fetch_price(open_trade["symbol"])
                candles_raw = broker.fetch_candles(open_trade["symbol"], config.trading.interval)

                if not price or not candles_raw:
                    _console.print("  [red]⚠ Data fetch failed — retrying[/]")
                    time.sleep(config.trading.check_interval)
                    continue

                candles  = _to_dicts(candles_raw)
                ind      = compute_all(candles)
                regime   = detect_regime(ind)
                sig      = compute_signal(ind, regime, symbol=open_trade["symbol"],
                                          candles=candles)

                # Update trailing stop every tick
                open_trade = risk_eng.update_trail(open_trade, price)

                # ── PARTIAL PROFIT-TAKING (added) ────────────────────────────
                if risk_eng.check_partial_tp(open_trade, price):
                    open_trade, _partial_qty, _partial_pnl = risk_eng.apply_partial_close(open_trade, price)
                    risk_eng.balance += _partial_pnl  # realize partial profit into balance now
                    _console.print(
                        f"\n  [bold cyan][PARTIAL TP][/] {open_trade.get('symbol_display', open_trade['symbol'])} "
                        f"banked ${_partial_pnl:+.2f} on {_partial_qty} units — SL now breakeven, remainder rides toward TP2"
                    )
                    log.runtime.info(f"PARTIAL TP: banked ${_partial_pnl:+.2f}, remainder {open_trade['qty']} units")
                    tg.notify_partial_close(open_trade, _partial_pnl, _partial_qty, risk_eng.balance)

                # ── OPPOSING SIGNAL / REVERSAL CHECK ─────────────────────────
                sig_type = sig["signal"].value if hasattr(sig["signal"], "value") else str(sig["signal"])
                sig_conf = sig.get("confidence", 0)
                pos_dir  = open_trade["direction"]
                is_opposing = (pos_dir == "BUY" and sig_type == "SELL") or (pos_dir == "SELL" and sig_type == "BUY")

                should_exit, exit_reason, exit_price = risk_eng.check_exit(open_trade, price)

                if not should_exit and is_opposing:
                    if sig_conf >= 75.0:
                        should_exit = True
                        exit_reason = f"REVERSAL ({sig_type} {sig_conf:.0f}%)"
                        exit_price  = price
                        log.runtime.warning(f"⚡ Hard exit triggered: Opposing signal {sig_type} @ {sig_conf:.1f}% confidence")
                    elif sig_conf >= 60.0:
                        atr_val = ind.get("atr", 1.0)
                        # Tighten Stop Loss to Break-Even or 1x ATR buffer
                        if pos_dir == "BUY":
                            tightened_sl = max(open_trade["sl"], open_trade["entry"], price - atr_val)
                            if tightened_sl > open_trade["sl"]:
                                open_trade["sl"] = round(tightened_sl, 4)
                                _console.print(f"  [yellow]🛡 Tightened SL to ${tightened_sl:,.4f} due to opposing {sig_type} ({sig_conf:.0f}%)[/]")
                        elif pos_dir == "SELL":
                            tightened_sl = min(open_trade["sl"], open_trade["entry"], price + atr_val)
                            if tightened_sl < open_trade["sl"]:
                                open_trade["sl"] = round(tightened_sl, 4)
                                _console.print(f"  [yellow]🛡 Tightened SL to ${tightened_sl:,.4f} due to opposing {sig_type} ({sig_conf:.0f}%)[/]")

                if should_exit:
                    d       = open_trade["direction"]
                    pnl_pts = (exit_price - open_trade["entry"]) if d == "BUY" \
                              else (open_trade["entry"] - exit_price)
                    _final_portion_pnl = round(pnl_pts * open_trade["qty"], 2)  # added — may be < full original qty
                    _partial_pnl_earlier = open_trade.get("partial_pnl", 0.0)   # added
                    pnl_usd = round(_partial_pnl_earlier + _final_portion_pnl, 2)  # TRUE total outcome, added
                    risk_eng.on_close(_final_portion_pnl, classification_pnl=pnl_usd)  # only credit final portion; classify by total
                    risk_eng.record_symbol_result(open_trade.get("symbol", "?"), pnl_usd)  # added — cooldown tracking

                    record = {
                        **open_trade,
                        "exit":          exit_price,
                        "pnl":           pnl_usd,
                        "result":        exit_reason,
                        "close_time":    datetime.now().isoformat(),
                        "balance_after": round(risk_eng.balance, 2),
                        "trail_activated": open_trade.get("trail_activated", False),
                        "breakeven_set":   open_trade.get("breakeven_set", False),
                    }
                    storage.save_trade(record)
                    if exit_reason == "TIME":
                        emoji = "⏱ TIME EXIT"
                        ec    = "bold yellow" if pnl_usd >= 0 else "bold red"
                    elif pnl_usd == 0:
                        emoji = "➖ BREAKEVEN"  # added by patch v18 — was mislabeled LOSS
                        ec    = "bold yellow"
                    else:
                        emoji = "💰 WIN" if pnl_usd > 0 else "💸 LOSS"
                        ec    = "bold green" if pnl_usd > 0 else "bold red"
                    trail_note = " [trailing stop]" if exit_reason == "SL" and open_trade.get("trail_activated") else ""
                    if exit_reason == "TIME":
                        trail_note = " [max hours reached]"

                    _console.print(
                        f"\n  [{ec}][{emoji}] {open_trade.get('symbol_display',open_trade['symbol'])} "
                        f"{d} closed @ {exit_price:,.4f}  PnL ${pnl_usd:+.2f}  "
                        f"Balance ${risk_eng.balance:,.2f}{trail_note}[/]"
                    )
                    log.runtime.info(f"CLOSED [{exit_reason}] PnL ${pnl_usd:+.2f}")

                    # ── Adaptive weight feedback ─────────────────────────────
                    _last_breakdown = open_trade.get("breakdown", {})
                    _last_regime    = open_trade.get("regime", "Trending")
                    _last_dir       = open_trade.get("direction", d)
                    adaptive_weights.record_outcome(
                        _last_regime, {"BUY": _last_breakdown, "SELL": _last_breakdown},
                        _last_dir, pnl_usd > 0
                    )

                    # ── Telegram notification ────────────────────────────────
                    _curr_stats = compute_stats(storage.get_trades(), START_BALANCE)
                    tg.notify_trade_close(record, pnl_usd,
                                          risk_eng.balance, exit_reason, _curr_stats)

                    # Risk warnings
                    if risk_eng.consecutive_losses >= 2:
                        tg.notify_risk_warning(
                            f"{risk_eng.consecutive_losses} consecutive losses — "
                            f"position size reduced to 50%"
                        )

                    open_trade = None

                else:
                    # Update level/pattern context for display
                    last_lvl = detect_levels(candles, price)
                    last_pat = detect_patterns(candles)
                    _console_print(
                        open_trade.get("symbol_display", open_trade["symbol"]),
                        open_trade["market"], price, ind, sig, risk_eng,
                        open_trade, iteration,
                        mtf_result=last_mtf, cal_status=last_cal,
                        level_ctx=last_lvl, pat_ctx=last_pat,
                    )

            # ── SCANNING FOR ENTRY ────────────────────────────────────────────
            else:
                if iteration % scan_every == 1 or iteration == 1:
                    best, scan_results = scan_all(registry)
                    _log_feed(  # added by patch v10
                        f"Scanned {len(scan_results)} symbols — best: {best.symbol.display} "
                        f"{best.signal} @ {best.confidence}%" if best
                        else f"Scanned {len(scan_results)} symbols — no actionable signal",
                        kind="scan",
                    )
                else:
                    best = None

                # Build candidate list — try best first, fall through to next if blocked
                candidates = [
                    r for r in scan_results
                    if r.signal not in ("HOLD", "WATCH")
                    and r.confidence >= getattr(config.trading, "min_confidence", 62)
                ] if scan_results else ([best] if best and best.signal not in ("HOLD","WATCH") else [])
                candidates = sorted(candidates, key=lambda r: r.confidence, reverse=True)

                if not candidates and scan_results:
                    # Added by patch v15 — no actionable candidate this tick, but keep
                    # the dashboard's header/mode-banner/signal-gauges consistent with
                    # the freshest scan instead of showing a stale BUY/SELL/blocked
                    # reading left over from whenever a candidate last WAS actionable.
                    _top = max(scan_results, key=lambda r: r.confidence)
                    best  = _top  # safe — candidates is empty, so no trade opens this tick regardless
                    price = _top.price
                    ind   = _top.indicators
                    sig   = compute_signal(
                        _top.indicators, detect_regime(_top.indicators),
                        symbol=_top.symbol.name, candles=_to_dicts(_top.candles)
                    )
                    last_gate_summary = None  # nothing was actually gated this tick

                _trade_opened_this_scan = False
                for _candidate in candidates[:3]:  # try top 3 candidates
                  if _trade_opened_this_scan:
                    break
                  best = _candidate
                  if True:  # scope match
                    can, reason = risk_eng.can_trade()
                    if not can:
                        _console.print(f"  [yellow]⚠ Trade blocked: {reason}[/]")
                        if "Daily" in reason and risk_eng.should_notify_daily_cap():  # added by patch v2
                            if "profit target" in reason.lower():  # added — offer the bypass choice
                                tg.notify_profit_cap_reached(reason, risk_eng.balance)
                            else:
                                tg.notify_risk_warning(
                                    f"{reason} — no more trades today. Scanning continues for tomorrow's setup."
                                )
                        break  # risk block applies to all candidates
                    else:
                        sym_name  = best.symbol.name
                        direction = best.signal

                        # ── Session / schedule check (added by patch v2) ────────
                        _session = get_session()
                        _can_trade_sched, _sched_reason = can_trade_now(sym_name)
                        if not _can_trade_sched:
                            _console.print(f"  [dim]🕐 SKIP: {best.symbol.display} — {_sched_reason}[/]")
                            direction = None  # skip this scan

                        # ── Per-symbol post-loss cooldown (added) ────────────
                        if direction is not None:
                            _cooling, _cooldown_reason = risk_eng.is_symbol_cooling_down(sym_name)
                            if _cooling:
                                _console.print(f"  [dim]🧊 SKIP: {best.symbol.display} — {_cooldown_reason}[/]")
                                direction = None

                        if direction is not None:
                            # ── SMART FILTER GATE ────────────────────────────
                            candles    = _to_dicts(best.candles)
                            price      = best.price

                            # Fetch context for all filters
                            cal_status = check_calendar(sym_name)
                            last_cal   = cal_status

                            mtf = check_mtf_alignment(
                                registry.get_broker(best.broker), sym_name, direction
                            )
                            last_mtf = mtf

                            level_ctx = detect_levels(candles, price)
                            last_lvl  = level_ctx

                            pat_ctx   = detect_patterns(candles)
                            last_pat  = pat_ctx

                            open_list = [open_trade] if open_trade else []

                            # Computed here (added by patch v5) so ADX/MACD hard vetoes
                            # in the gate can see entry-timeframe indicators — previously
                            # this was only computed AFTER the gate had already approved.
                            ind = compute_all(candles)
                            # Computed unconditionally too (added by patch v6) — so /status
                            # reflects whatever candidate is actually being evaluated right
                            # now, even when the gate ends up blocking it.
                            sig = compute_signal(ind, detect_regime(ind), symbol=sym_name, candles=candles)

                            gate = run_gate(
                                symbol=sym_name, direction=direction,
                                confidence=best.confidence,
                                cal_status=cal_status, mtf_result=mtf,
                                level_ctx=level_ctx, pat_ctx=pat_ctx,
                                open_trades=open_list, ind=ind,
                            )
                            last_gate_summary = gate.summary  # added by patch v6
                            _log_feed(gate.summary, kind="gate")  # added by patch v10

                            # Show gate result in terminal
                            if gate.approved:
                                _console.print(
                                    f"  [green]✅ GATE PASSED  score={gate.gate_score:.0f}/{gate.threshold:.0f}"
                                    f"  conf={best.confidence:.0f}%[/]"
                                )
                            else:
                                gc = 'red' if gate.hard_blocked_by else 'yellow'
                                _console.print(f"  [{gc}]{gate.summary}[/]")
                                if gate.hard_blocked_by:
                                    pass  # try next candidate
                                # else: soft rejection, also try next

                            if gate.approved:
                                # ── ALL FILTERS PASSED — OPEN TRADE ──────────────
                                # `ind` (patch v5) and `sig` (patch v6) already computed
                                # above, reused here instead of recomputing.
                                _sig_v4 = sig
                                pos = risk_eng.calc_position(
                                    price, direction, ind["atr"]
                                )
                                if pos:
                                    open_trade = {
                                        **pos,
                                        "symbol":         sym_name,
                                        "symbol_display": best.symbol.display,
                                        "market":         best.market,
                                        "broker":         best.broker,
                                        "confidence":     best.confidence,
                                        "direction":      direction,
                                        "mtf_score":      mtf.alignment_score,
                                        "zone":           level_ctx.trading_zone,
                                        "regime":         detect_regime(ind).value,
                                        "breakdown":      _sig_v4.get("breakdown", {}).get(direction, {}),
                                        "session":        _session.name,
                                    }
                                    risk_eng.on_open()
                                    mtf_label  = f"  MTF={mtf.alignment_score:.0f}%"
                                    zone_label = f"  Zone={level_ctx.trading_zone}"
                                    pat_label  = f"  Pat={pat_ctx.net_bias}"
                                    _console.print(
                                        f"\n  [bold green]⚡ TRADE OPENED "
                                        f"[{_market_color(best.market)}]{best.market}[/] "
                                        f"{best.symbol.display} {direction} @ {price:,.4f}"
                                        f"  SL {pos['sl']:,.4f}  TP {pos['tp1']:,.4f}"
                                        f"  Conf {best.confidence}%"
                                        f"{mtf_label}{zone_label}{pat_label}[/]"
                                    )
                                    log.runtime.info(
                                        f"OPENED {best.symbol.display} {direction} "
                                        f"@ {price:,.4f} Conf={best.confidence}% "
                                        f"MTF={mtf.alignment_score:.0f}% "
                                        f"Zone={level_ctx.trading_zone} "
                                        f"Session={_session.name}"
                                    )
                                    # Telegram open notification
                                    tg.notify_trade_open(
                                        open_trade, best.confidence, _session.name
                                    )
                                    # Auto-open dashboard in browser on first trade
                                    try:
                                        import webbrowser as _wb
                                        _wb.open("http://localhost:5050")
                                    except Exception:
                                        pass

                                    _trade_opened_this_scan = True
                                    sig = _sig_v4
                                    _console_print(
                                        best.symbol.display, best.market, price,
                                        ind, sig, risk_eng, open_trade, iteration,
                                        mtf_result=mtf, cal_status=cal_status,
                                        level_ctx=level_ctx, pat_ctx=pat_ctx,
                                    )

                else:
                    now = datetime.now().strftime("%H:%M:%S")
                    _console.print(f"  [dim][{now}] #{iteration}  Balance ${risk_eng.balance:,.2f}  No signal[/]")

            # ── Dashboard save ─────────────────────────────────────────────────
            trades   = storage.get_trades()
            stats    = compute_stats(trades, START_BALANCE)
            eq_curve = equity_curve(trades, START_BALANCE)
            storage.save_stats(stats)
            storage.save_equity(eq_curve)

            _lp = locals().get("price", open_trade["entry"] if open_trade else 0)
            _ls = (open_trade.get("symbol_display", open_trade.get("symbol","—"))
                   if open_trade else (best.symbol.display if "best" in locals() and best else "—"))
            _lm = (open_trade.get("market","—") if open_trade
                   else (best.market if "best" in locals() and best else "—"))
            _li = locals().get("ind", {})
            _lg = locals().get("sig", {})

            def _sv(s):
                if not s: return "HOLD"
                v = s.get("signal", Signal.HOLD)
                return v.value if hasattr(v,"value") else str(v)
            def _rv(s):
                if not s: return "—"
                v = s.get("regime","—")
                return v.value if hasattr(v,"value") else str(v)

            # Raw API symbol (e.g. BTCUSDT) vs display name (e.g. BTC/USDT)
            _ls_raw = (open_trade.get("symbol", _ls) if open_trade
                       else (best.symbol.name if "best" in locals() and best else _ls))

            _cur_session = get_session()
            _aw_summary  = adaptive_weights.get_engine().to_dict()
            storage.save_dashboard({
                "updated":        datetime.now().isoformat(),
                "version":        "4.0",
                "iteration":      iteration,
                "price":          _lp,
                "symbol":         _ls,
                "symbol_raw":     _ls_raw,
                "chart_symbol":    _normalize_chart_symbol(_ls_raw),
                "market":         _lm,
                "signal":         _sv(_lg),
                "confidence":     _lg.get("confidence", 0) if _lg else 0,
                "buy_score":      _lg.get("buy_score",  0) if _lg else 0,
                "sell_score":     _lg.get("sell_score", 0) if _lg else 0,
                "breakdown":      _lg.get("breakdown",  {}) if _lg else {},
                "regime":         _rv(_lg),
                "indicators":     _li,
                "open_trade":     ({**open_trade, "live_price": _lp} if open_trade else None),
                "stats":          stats,
                "equity":         eq_curve[-50:],
                "api_health":     registry.health_all(),
                "risk":           risk_eng.to_dict(),
                "recent_trades":  trades[-20:],
                "markets":        [b.market_type.value for b in registry.all_brokers()],
                "mtf":            {
                    "aligned":    last_mtf.aligned         if last_mtf else None,
                    "score":      last_mtf.alignment_score if last_mtf else None,
                    "bias_1h":    last_mtf.bias_1h         if last_mtf else None,
                },
                "calendar": {
                    "safe":   last_cal.safe_to_trade if last_cal else True,
                    "reason": last_cal.reason        if last_cal else "",
                },
                "levels": {
                    "zone":    last_lvl.trading_zone               if last_lvl else None,
                    "res_pct": last_lvl.distance_to_resistance_pct if last_lvl else None,
                    "sup_pct": last_lvl.distance_to_support_pct    if last_lvl else None,
                },
                "pattern": {
                    "bias":    last_pat.net_bias              if last_pat else None,
                    "name":    last_pat.strongest_pattern.name if last_pat and last_pat.strongest_pattern else None,
                },
                "gate_summary": last_gate_summary,  # added by patch v6
                "mode": risk_eng.get_settings(),  # added by patch v8 (scalp/schedule/paused)
                "scan_results": [  # added by patch v10
                    {
                        "symbol":     r.symbol.display,
                        "symbol_raw": r.symbol.name,
                        "market":     r.market,
                        "signal":     r.signal,
                        "confidence": r.confidence,
                        "regime":     r.regime,
                    }
                    for r in locals().get("scan_results", []) or []
                ],
                "activity_log": list(_activity_log),  # added by patch v10
                "session": {
                    "name":     _cur_session.name,
                    "quality":  _cur_session.quality,
                    "modifier": get_position_size_modifier(_cur_session),  # fixed by patch v2 (was nonexistent .confidence_modifier)
                    "dead_zone": (_cur_session.quality == "LOW" and _cur_session.name == "Off Hours"),  # fixed by patch v2 (was nonexistent .is_dead_zone)
                },
                "adaptive_weights": _aw_summary,
            })

            time.sleep(config.trading.check_interval)

        except KeyboardInterrupt:
            _console.print("\n  [yellow]Stopped.[/]")
            s = compute_stats(storage.get_trades(), START_BALANCE)
            _console.print(f"  [cyan]Final: Trades {s['total_trades']} | WR {s['win_rate']}% | PnL ${s['total_pl']:+.2f}[/]")
            sys.exit(0)

        except Exception as e:
            log.errors.error(f"Main loop error: {e}", exc_info=True)
            _console.print(f"  [red]⚠ Error: {e} — continuing in 15s[/]")
            time.sleep(15)


if __name__ == "__main__":
    run()
