"""
GeeTools Trader v1.5 — API Client
Bybit V5 with connection pooling, retry, backoff, health monitoring
"""
import time
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from typing import Optional, List, Dict
from datetime import datetime
import config
import logger as log

class APIHealth:
    def __init__(self):
        self.connected        = False
        self.latency_ms       = 0
        self.last_success     = None
        self.consecutive_fails = 0
        self.total_requests   = 0
        self.total_success    = 0

    @property
    def success_rate(self) -> float:
        if self.total_requests == 0:
            return 0.0
        return round(self.total_success / self.total_requests * 100, 1)

    def to_dict(self) -> dict:
        return {
            "connected":         self.connected,
            "latency_ms":        self.latency_ms,
            "last_success":      self.last_success.isoformat() if self.last_success else None,
            "consecutive_fails": self.consecutive_fails,
            "total_requests":    self.total_requests,
            "success_rate":      self.success_rate,
        }


class APIClient:
    def __init__(self):
        self.base_url = config.api.base_url
        self.health   = APIHealth()
        self.session  = self._make_session()

    def _make_session(self) -> requests.Session:
        s = requests.Session()
        retry = Retry(
            total=config.api.max_retries,
            backoff_factor=config.api.backoff_factor,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["GET"],
            raise_on_status=False,
        )
        adapter = HTTPAdapter(
            max_retries=retry,
            pool_connections=4,
            pool_maxsize=10,
        )
        s.mount("https://", adapter)
        s.mount("http://",  adapter)
        s.headers.update({
            "User-Agent":      "GeeTools-Trader/1.5",
            "Accept-Encoding": "gzip, deflate",
            "Connection":      "keep-alive",
        })
        return s

    def _get(self, endpoint: str, params: dict) -> Optional[dict]:
        url = f"{self.base_url}{endpoint}"
        self.health.total_requests += 1
        t0 = time.time()
        try:
            r = self.session.get(url, params=params, timeout=config.api.timeout)
            latency = int((time.time() - t0) * 1000)
            self.health.latency_ms = latency
            r.raise_for_status()
            data = r.json()
            if data.get("retCode", 0) != 0:
                raise ValueError(f"Bybit error: {data.get('retMsg')}")
            self.health.connected         = True
            self.health.consecutive_fails = 0
            self.health.total_success    += 1
            self.health.last_success      = datetime.now()
            log.api_log.debug(f"GET {endpoint} | {latency}ms | OK")
            return data
        except Exception as e:
            self.health.connected          = False
            self.health.consecutive_fails += 1
            log.errors.warning(f"API error [{endpoint}]: {e}")
            log.api_log.warning(f"GET {endpoint} FAILED | {e}")
            return None

    def fetch_candles(self, limit: int = None) -> Optional[List[Dict]]:
        limit = limit or config.api.candle_limit
        data = self._get("/v5/market/kline", {
            "category": "spot",
            "symbol":   config.trading.symbol,
            "interval": config.trading.interval,
            "limit":    limit,
        })
        if not data:
            return None
        candles = []
        for c in reversed(data["result"]["list"]):
            candles.append({
                "time":   datetime.fromtimestamp(int(c[0]) / 1000),
                "open":   float(c[1]),
                "high":   float(c[2]),
                "low":    float(c[3]),
                "close":  float(c[4]),
                "volume": float(c[5]),
            })
        return candles

    def fetch_price(self) -> Optional[float]:
        data = self._get("/v5/market/tickers", {
            "category": "spot",
            "symbol":   config.trading.symbol,
        })
        if not data:
            return None
        return float(data["result"]["list"][0]["lastPrice"])

    def ping(self) -> bool:
        data = self._get("/v5/market/time", {})
        return data is not None

    def reconnect(self):
        log.runtime.info("Reconnecting API session...")
        self.session.close()
        self.session = self._make_session()

    def fetch_candles_for(self, symbol: str, limit: int = None) -> Optional[List[Dict]]:
        """Fetch candles for a specific symbol (used by scanner)."""
        limit = limit or config.api.candle_limit
        data = self._get("/v5/market/kline", {
            "category": "spot",
            "symbol":   symbol,
            "interval": config.trading.interval,
            "limit":    limit,
        })
        if not data:
            return None
        candles = []
        for c in reversed(data["result"]["list"]):
            candles.append({
                "time":   datetime.fromtimestamp(int(c[0]) / 1000),
                "open":   float(c[1]),
                "high":   float(c[2]),
                "low":    float(c[3]),
                "close":  float(c[4]),
                "volume": float(c[5]),
            })
        return candles

    def fetch_price_for(self, symbol: str) -> Optional[float]:
        """Fetch price for a specific symbol."""
        data = self._get("/v5/market/tickers", {
            "category": "spot",
            "symbol":   symbol,
        })
        if not data:
            return None
        return float(data["result"]["list"][0]["lastPrice"])
