"""
GeeTools Trader v4.0 — OANDA Forex Adapter
Forex: EUR/USD, GBP/USD, USD/JPY, GBP/JPY, XAU/USD (Gold)

Setup:
1. Create a FREE demo account at https://www.oanda.com/register/
2. Go to Manage API Access → generate a Personal Access Token
3. Add to config.yaml:
   oanda:
     api_key: "YOUR_TOKEN_HERE"
     account_id: "YOUR_ACCOUNT_ID"
     practice: true   # true = demo, false = live
"""
import time
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from typing import Optional, List
from datetime import datetime

from brokers.base import BrokerAdapter, Candle, Symbol, MarketType
from brokers.proxy import detect_proxy, apply_to_session
import config
import logger as log


# Interval mapping: our "5" (minutes) → OANDA granularity
INTERVAL_MAP = {
    "1":  "M1",  "5":  "M5",  "15": "M15",
    "30": "M30", "60": "H1",  "240":"H4",  "D": "D",
}

FOREX_SYMBOLS = [
    Symbol("EUR_USD", "EUR/USD", MarketType.FOREX,  0.0001, "oanda"),
    Symbol("GBP_USD", "GBP/USD", MarketType.FOREX,  0.0001, "oanda"),
    Symbol("USD_JPY", "USD/JPY", MarketType.FOREX,  0.01,   "oanda"),
    Symbol("GBP_JPY", "GBP/JPY", MarketType.FOREX,  0.01,   "oanda"),
    Symbol("AUD_USD", "AUD/USD", MarketType.FOREX,  0.0001, "oanda"),
    Symbol("XAU_USD", "XAU/USD", MarketType.GOLD,   0.01,   "oanda"),  # Gold
]


class OANDAAdapter(BrokerAdapter):

    def __init__(self):
        cfg = getattr(config, '_cfg', {}).get('oanda', {})
        self.api_key    = cfg.get('api_key', '')
        self.account_id = cfg.get('account_id', '')
        self.practice   = cfg.get('practice', True)
        self.base = (
            "https://api-fxpractice.oanda.com"
            if self.practice else
            "https://api-fxtrade.oanda.com"
        )
        self._proxies    = detect_proxy() if False else None  # OANDA works via DNS, skip proxy
        self._session    = self._make_session()
        self.connected   = False
        self.latency_ms  = 0
        self.total_requests  = 0
        self.total_success   = 0
        self.consecutive_fails = 0
        self.last_success    = None

    @property
    def name(self):        return "oanda"

    @property
    def market_type(self): return MarketType.FOREX

    def get_symbols(self): return FOREX_SYMBOLS

    def is_configured(self) -> bool:
        return bool(self.api_key and self.account_id)

    def _make_session(self):
        s = requests.Session()
        if self.api_key:
            s.headers.update({
                "Authorization":  f"Bearer {self.api_key}",
                "Content-Type":   "application/json",
                "Accept-Encoding":"gzip",
            })
        retry = Retry(total=3, backoff_factor=1.5, status_forcelist=[429, 500, 503])
        s.mount("https://", HTTPAdapter(max_retries=retry))
        return apply_to_session(s, self._proxies)

    def _get(self, endpoint: str, params: dict = None):
        url = f"{self.base}{endpoint}"
        self.total_requests += 1
        t0 = time.time()
        try:
            r = self._session.get(url, params=params or {}, timeout=15)
            self.latency_ms = int((time.time() - t0) * 1000)
            r.raise_for_status()
            self.connected          = True
            self.consecutive_fails  = 0
            self.total_success     += 1
            self.last_success       = datetime.now()
            return r.json()
        except Exception as e:
            self.connected          = False
            self.consecutive_fails += 1
            log.errors.warning(f"[OANDA] {endpoint}: {e}")
            return None

    def fetch_candles(self, symbol: str, interval: str = "5", limit: int = 100) -> Optional[List[Candle]]:
        if not self.is_configured():
            log.errors.warning("[OANDA] Not configured — add api_key and account_id to config.yaml")
            return None

        gran = INTERVAL_MAP.get(interval, "M5")
        data = self._get(
            f"/v3/instruments/{symbol}/candles",
            {"granularity": gran, "count": limit, "price": "M"}
        )
        if not data or "candles" not in data:
            return None

        candles = []
        for c in data["candles"]:
            if not c.get("complete", True):
                continue
            mid = c.get("mid", {})
            candles.append(Candle(
                time=datetime.fromisoformat(c["time"].replace("Z", "+00:00")),
                open=float(mid.get("o", 0)),
                high=float(mid.get("h", 0)),
                low=float(mid.get("l", 0)),
                close=float(mid.get("c", 0)),
                volume=float(c.get("volume", 0)),
            ))
        return candles if candles else None

    def fetch_price(self, symbol: str) -> Optional[float]:
        if not self.is_configured():
            return None
        data = self._get(f"/v3/instruments/{symbol}/candles",
                         {"granularity": "S5", "count": 1, "price": "M"})
        if not data or not data.get("candles"):
            return None
        try:
            price = float(data["candles"][-1]["mid"]["c"])
            # Added — observational only, no behavior change. Same diagnostic
            # as the Bybit side: logs OANDA's own reported candle timestamp
            # alongside the price, to distinguish genuine market stillness
            # from a possibly-stale response.
            log.runtime.info(
                f"[PriceFetch] {symbol} price={price} "
                f"oanda_candle_time={data['candles'][-1].get('time')} "
                f"local_time={datetime.now().isoformat()} latency_ms={self.latency_ms}"
            )
            return price
        except (KeyError, IndexError):
            return None

    def ping(self) -> bool:
        if not self.is_configured():
            return False
        data = self._get(f"/v3/accounts/{self.account_id}/summary")
        return data is not None

    def health_dict(self):
        return {
            "broker":             self.name,
            "market":             self.market_type.value,
            "connected":          self.connected,
            "configured":         self.is_configured(),
            "latency_ms":         self.latency_ms,
            "success_rate":       round(self.total_success / max(self.total_requests, 1) * 100, 1),
            "total_requests":     self.total_requests,  # added by patch v16 — was computed but never exposed
            "consecutive_fails":  self.consecutive_fails,
        }
