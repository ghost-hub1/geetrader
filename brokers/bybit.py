"""
GeeTools Trader v4.0 — Bybit Broker Adapter
Crypto: BTC, ETH, SOL, BNB, XRP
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


class BybitAdapter(BrokerAdapter):
    BASE = "https://api.bybit.com"

    SYMBOLS = [
        Symbol("BTCUSDT",  "BTC/USDT",  MarketType.CRYPTO, 1.0,    "bybit"),
        Symbol("ETHUSDT",  "ETH/USDT",  MarketType.CRYPTO, 0.01,   "bybit"),
        Symbol("SOLUSDT",  "SOL/USDT",  MarketType.CRYPTO, 0.001,  "bybit"),
        Symbol("BNBUSDT",  "BNB/USDT",  MarketType.CRYPTO, 0.01,   "bybit"),
        Symbol("XRPUSDT",  "XRP/USDT",  MarketType.CRYPTO, 0.0001, "bybit"),
    ]

    def __init__(self):
        self._proxies = detect_proxy()
        self._session = self._make_session()
        self.latency_ms       = 0
        self.total_requests   = 0
        self.total_success    = 0
        self.consecutive_fails = 0
        self.connected        = False
        self.last_success     = None

    @property
    def name(self): return "bybit"

    @property
    def market_type(self): return MarketType.CRYPTO

    def get_symbols(self): return self.SYMBOLS

    def _make_session(self):
        s = requests.Session()
        retry = Retry(total=4, backoff_factor=2.0,
                      status_forcelist=[429, 500, 502, 503, 504])
        s.mount("https://", HTTPAdapter(max_retries=retry, pool_connections=4, pool_maxsize=10))
        # Added by patch v14 — a browser-like header set instead of a
        # self-identifying bot User-Agent, which is an easy, needless
        # fingerprint for any exchange's traffic-shaping/WAF to flag.
        s.headers.update({
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
            ),
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "en-US,en;q=0.9",
            "Accept-Encoding": "gzip", "Connection": "keep-alive",
        })
        return apply_to_session(s, self._proxies)

    def _get(self, endpoint, params):
        url = f"{self.BASE}{endpoint}"
        self.total_requests += 1
        t0 = time.time()
        try:
            r = self._session.get(url, params=params, timeout=15)
            self.latency_ms = int((time.time() - t0) * 1000)
            r.raise_for_status()
            data = r.json()
            if data.get("retCode", 0) != 0:
                raise ValueError(f"Bybit: {data.get('retMsg')}")
            self.connected          = True
            self.consecutive_fails  = 0
            self.total_success     += 1
            self.last_success       = datetime.now()
            return data
        except Exception as e:
            self.connected          = False
            self.consecutive_fails += 1
            log.errors.warning(f"[Bybit] {endpoint}: {e}")
            return None

    def fetch_candles(self, symbol: str, interval: str = "5", limit: int = 100) -> Optional[List[Candle]]:
        data = self._get("/v5/market/kline", {
            "category": "spot", "symbol": symbol,
            "interval": interval, "limit": limit,
        })
        if not data:
            return None
        return [
            Candle(
                time=datetime.fromtimestamp(int(c[0]) / 1000),
                open=float(c[1]), high=float(c[2]),
                low=float(c[3]),  close=float(c[4]), volume=float(c[5])
            )
            for c in reversed(data["result"]["list"])
        ]

    def fetch_price(self, symbol: str) -> Optional[float]:
        data = self._get("/v5/market/tickers", {"category": "spot", "symbol": symbol})
        if not data:
            return None
        price = float(data["result"]["list"][0]["lastPrice"])
        # Added — observational only, no behavior change. Logs the exchange's
        # own reported server timestamp alongside the price, so a repeated
        # identical price can be checked: different server_time each call
        # means genuine market stillness; identical server_time means
        # something is serving a stale response.
        log.runtime.info(
            f"[PriceFetch] {symbol} price={price} bybit_server_time={data.get('time')} "
            f"local_time={datetime.now().isoformat()} latency_ms={self.latency_ms}"
        )
        return price

    def ping(self) -> bool:
        data = self._get("/v5/market/time", {})
        return data is not None

    def health_dict(self):
        return {
            "broker":           self.name,
            "market":           self.market_type.value,
            "connected":        self.connected,
            "latency_ms":       self.latency_ms,
            "success_rate":     round(self.total_success / max(self.total_requests, 1) * 100, 1),
            "total_requests":   self.total_requests,  # added by patch v16 — was computed but never exposed
            "consecutive_fails": self.consecutive_fails,
            "last_success":     self.last_success.isoformat() if self.last_success else None,
        }
