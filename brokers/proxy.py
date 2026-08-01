"""
GeeTools Trader v4.0 — Proxy Manager
Automatically detects and uses available proxy to bypass ISP DNS blocking.

Priority order:
1. config.yaml proxy settings (if set)
2. NordVPN local SOCKS5 (127.0.0.1:1080)
3. Surfshark local SOCKS5 (127.0.0.1:1080)
4. Tor SOCKS5 (127.0.0.1:9050)
5. Direct connection (no proxy)

To force a specific proxy, add to config.yaml:
  proxy:
    enabled: true
    host: "127.0.0.1"
    port: 1080
    type: "socks5"   # or "http"
"""
import socket
import requests
import logger as log
from typing import Optional, Dict


# Known local proxy ports to auto-detect
_CANDIDATES = [
    ("socks5", "127.0.0.1", 1080),   # NordVPN / Surfshark / generic SOCKS5
    ("socks5", "127.0.0.1", 1081),   # alternative SOCKS5
    ("socks5", "127.0.0.1", 9050),   # Tor
    ("http",   "127.0.0.1", 8888),   # some VPN HTTP proxies
    ("http",   "127.0.0.1", 3128),   # Squid / common HTTP proxy
]

_TEST_URL   = "https://api.bybit.com/v5/market/time"
_TIMEOUT    = 6


def _is_port_open(host: str, port: int) -> bool:
    """Quick TCP check — is anything listening on this port?"""
    try:
        with socket.create_connection((host, port), timeout=2):
            return True
    except OSError:
        return False


def _test_proxy(ptype: str, host: str, port: int) -> bool:
    """Does this proxy actually reach Bybit?"""
    try:
        proxies = {
            "http":  f"{ptype}://{host}:{port}",
            "https": f"{ptype}://{host}:{port}",
        }
        r = requests.get(_TEST_URL, proxies=proxies, timeout=_TIMEOUT)
        return r.status_code == 200
    except Exception:
        return False


def detect_proxy() -> Optional[Dict[str, str]]:
    """
    Returns a requests-compatible proxies dict if a working proxy is found,
    or None if direct connection works fine.
    """
    # Check config for manual proxy override
    try:
        import config as _cfg
        proxy_cfg = getattr(_cfg, '_cfg', {}).get('proxy', {})
        if not proxy_cfg.get('enabled', True):
            log.runtime.info("Proxy disabled in config — using direct connection")
            return None
        if proxy_cfg.get('host') and proxy_cfg.get('port'):
            ptype = proxy_cfg.get('type', 'socks5')
            host  = proxy_cfg['host']
            port  = proxy_cfg['port']
            proxies = {"http": f"{ptype}://{host}:{port}", "https": f"{ptype}://{host}:{port}"}
            log.runtime.info(f"Using configured proxy: {ptype}://{host}:{port}")
            return proxies
    except Exception:
        pass

    # First check if direct connection works
    try:
        r = requests.get(_TEST_URL, timeout=_TIMEOUT)
        if r.status_code == 200:
            log.runtime.info("Direct connection to Bybit: OK — no proxy needed")
            return None
    except Exception:
        log.runtime.warning("Direct connection to Bybit failed — scanning for proxy...")

    # Scan candidates
    for ptype, host, port in _CANDIDATES:
        if not _is_port_open(host, port):
            continue
        log.runtime.info(f"Found open port {ptype}://{host}:{port} — testing...")
        if _test_proxy(ptype, host, port):
            proxies = {
                "http":  f"{ptype}://{host}:{port}",
                "https": f"{ptype}://{host}:{port}",
            }
            log.runtime.info(f"✅ Proxy working: {ptype}://{host}:{port}")
            return proxies
        else:
            log.runtime.info(f"Port open but proxy test failed: {host}:{port}")

    log.runtime.warning("No working proxy found — will attempt direct connection anyway")
    return None


def apply_to_session(session: requests.Session, proxies: Optional[Dict]) -> requests.Session:
    """Apply proxy dict to an existing session."""
    if proxies:
        session.proxies.update(proxies)
    return session
