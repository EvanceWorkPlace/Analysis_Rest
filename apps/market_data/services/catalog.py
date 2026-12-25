"""Cached market catalogue with a safe static fallback when Deriv discovery is unavailable."""
from django.core.cache import cache

from apps.analysis.config import DERIV_PAIRS, FOREX_PAIRS, MARKET_CATEGORIES
from apps.market_data.providers.twelvedata import ProviderError

CATALOG_CACHE_KEY = "market-catalog:deriv"
SYMBOL_CACHE_KEY = "market-catalog:deriv-symbols"


def static_catalog() -> list[dict]:
    return [{"name": name, "symbols": [{"symbol": symbol, "display_name": _display_name(symbol), "source": "static"}
                                       for symbol in symbols]}
            for name, symbols in MARKET_CATEGORIES.items()]


def _display_name(symbol: str) -> str:
    if symbol.startswith("1HZ") and symbol.endswith("V"):
        return f"Volatility {symbol[3:-1]} (1s) Index"
    if symbol.startswith("R_") and symbol[2:].isdigit():
        return f"Volatility {symbol[2:]} Index"
    if symbol.startswith(("BOOM", "CRASH")):
        family, suffix = ("Boom", symbol[4:]) if symbol.startswith("BOOM") else ("Crash", symbol[5:])
        return f"{family} {suffix} Index"
    if symbol.startswith("JD") and symbol[2:].isdigit():
        return f"Jump {symbol[2:]} Index"
    if symbol.startswith("stpRNG"):
        return "Step Index" if symbol == "stpRNG" else f"Step Index {symbol[-1]}"
    if symbol == "VIX":
        return "Volatility Index (VIX)"
    return symbol


def get_market_catalog(refresh: bool = False) -> dict:
    if not refresh:
        cached = cache.get(CATALOG_CACHE_KEY)
        if cached:
            return cached
    from apps.market_data.providers.deriv import DerivProvider

    try:
        symbols = DerivProvider().fetch_symbols()
        groups: dict[str, list[dict]] = {}
        for item in symbols:
            symbol = item["symbol"]
            category = _category(item)
            groups.setdefault(category, []).append({
                "symbol": symbol, "display_name": item.get("display_name") or symbol, "source": "deriv",
            })
        for fallback_group in static_catalog():
            rows = groups.setdefault(fallback_group["name"], [])
            known = {row["symbol"] for row in rows}
            rows.extend(row for row in fallback_group["symbols"] if row["symbol"] not in known)
        catalog = {"markets": [{"name": name, "symbols": sorted(rows, key=lambda row: row["symbol"])}
                                for name, rows in sorted(groups.items())], "source": "deriv", "error": ""}
        cache.set(SYMBOL_CACHE_KEY, [item["symbol"] for item in symbols if item["symbol"] not in FOREX_PAIRS], 3600)
        cache.set(CATALOG_CACHE_KEY, catalog, 1800)
        return catalog
    except ProviderError as exc:
        cached = cache.get(CATALOG_CACHE_KEY)
        if cached and cached.get("source") == "deriv":
            cached["error"] = str(exc)
            return cached
        return {"markets": static_catalog(), "source": "static", "error": str(exc)}


def _category(item: dict) -> str:
    symbol = item["symbol"]
    for name, symbols in MARKET_CATEGORIES.items():
        if symbol in symbols:
            return name
    market = str(item.get("market_display_name", "")).lower()
    submarket = str(item.get("submarket_display_name", "")).lower()
    if "forex" in market:
        return "Forex"
    if "commodit" in market:
        return "Commodities"
    if "stock" in market or "index" in market:
        return "Stock indices"
    if "derived" in market or symbol in DERIV_PAIRS:
        if "volatility" in submarket or symbol.startswith(("R_", "1HZ")):
            return "Volatility indices"
        if "jump" in submarket or symbol.startswith("JD"):
            return "Jump indices"
        if "boom" in submarket or "crash" in submarket or symbol.startswith(("BOOM", "CRASH")):
            return "Boom & Crash"
        return "Step & derived"
    return item.get("market_display_name") or "Other markets"


def supported_symbols() -> set[str]:
    return set(FOREX_PAIRS) | set(cache.get(SYMBOL_CACHE_KEY, []))
