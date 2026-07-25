"""Configuration loader for GeeTools Trader v3.0"""
import yaml
import os

# --- Secrets from .env (added by patch v4) ------------------------------
# Real credentials live in .env (gitignored), never in config.yaml.
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass  # python-dotenv not installed — falls back to config.yaml / OS env

CONFIG_PATH = os.path.join(os.path.dirname(__file__), "config.yaml")


def _apply_env_overrides(cfg: dict) -> dict:
    """Added by patch v4. Injects secrets from environment variables (loaded
    from .env) on top of whatever's in config.yaml. If an env var isn't set,
    the existing config.yaml value (often blank now) is kept — non-breaking
    if .env is ever missing."""
    tg = cfg.setdefault("telegram", {})
    tg["token"]   = os.environ.get("TELEGRAM_BOT_TOKEN", tg.get("token", ""))
    tg["chat_id"] = os.environ.get("TELEGRAM_CHAT_ID", tg.get("chat_id", ""))

    oa = cfg.setdefault("oanda", {})
    oa["api_key"]    = os.environ.get("OANDA_API_KEY", oa.get("api_key", ""))
    oa["account_id"] = os.environ.get("OANDA_ACCOUNT_ID", oa.get("account_id", ""))
    return cfg


def _load() -> dict:
    with open(CONFIG_PATH, "r") as f:
        cfg = yaml.safe_load(f)
    return _apply_env_overrides(cfg)

_cfg = _load()

class _Section:
    def __init__(self, d: dict):
        for k, v in d.items():
            setattr(self, k, v)
    def get(self, key, default=None):
        return getattr(self, key, default)

trading    = _Section(_cfg["trading"])
indicators = _Section(_cfg["indicators"])
weights    = _Section(_cfg["signal_weights"])
risk       = _Section(_cfg["risk"])
api        = _Section(_cfg["api"])
dashboard  = _Section(_cfg["dashboard"])
filters    = _Section(_cfg.get("filters", {}))
scalp      = _Section(_cfg.get("scalp", {}))  # added by patch
app        = _Section(_cfg.get("app", {}))    # added by patch
schedule   = _Section(_cfg.get("schedule", {}))  # added by patch v2
telegram   = _Section(_cfg.get("telegram", {}))  # added by patch v4 (was never wired up before!)
oanda      = _Section(_cfg.get("oanda", {}))     # added by patch v4 (was never wired up before!)
watchlist: list = _cfg.get("watchlist", ["BTCUSDT"])

def reload():
    global _cfg, trading, indicators, weights, risk, api, dashboard, filters, watchlist, scalp, app, schedule, telegram, oanda
    _cfg       = _load()
    trading    = _Section(_cfg["trading"])
    indicators = _Section(_cfg["indicators"])
    weights    = _Section(_cfg["signal_weights"])
    risk       = _Section(_cfg["risk"])
    api        = _Section(_cfg["api"])
    dashboard  = _Section(_cfg["dashboard"])
    filters    = _Section(_cfg.get("filters", {}))
    scalp      = _Section(_cfg.get("scalp", {}))  # added by patch
    app        = _Section(_cfg.get("app", {}))    # added by patch
    schedule   = _Section(_cfg.get("schedule", {}))  # added by patch v2
    telegram   = _Section(_cfg.get("telegram", {}))  # added by patch v4
    oanda      = _Section(_cfg.get("oanda", {}))     # added by patch v4
    watchlist  = _cfg.get("watchlist", ["BTCUSDT"])
