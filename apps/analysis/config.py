"""
Central, dependency-free configuration for the analysis engine.

Everything in here is an *assumption you can change*, not market data.
Values such as spreads are conservative placeholders: replace them with the
real spreads quoted by your own broker before trusting any cost-aware result.
"""
from __future__ import annotations

from dataclasses import dataclass, field

SAST_TZ = "Africa/Johannesburg"  # UTC+2, no daylight saving
ACCOUNT_CURRENCY = "ZAR"

# Pair universe (merged from the original pair_universe.py / pairs.py).
FOREX_PAIRS = [
    "USD/ZAR", "EUR/ZAR", "GBP/ZAR",
    "XAU/USD", "XAG/USD",
    "EUR/USD", "GBP/USD", "USD/JPY", "USD/CHF", "AUD/USD", "USD/CAD", "NZD/USD",
    "EUR/GBP", "EUR/JPY", "EUR/CHF", "EUR/AUD", "EUR/CAD",
    "GBP/JPY", "GBP/CHF", "GBP/AUD", "GBP/CAD",
    "AUD/JPY", "AUD/NZD", "AUD/CAD", "NZD/JPY", "NZD/CAD", "CAD/JPY",
    "R_10", "R_25", "R_50", "R_75", "R_100",
    "1HZ10V", "1HZ15V", "1HZ25V", "1HZ30V", "1HZ50V", "1HZ75V", "1HZ80V", "1HZ90V",
    "1HZ100V", "1HZ150V", "1HZ200V", "1HZ250V", "BOOM300N", "BOOM500", "BOOM600", "BOOM900",
    "BOOM1000", "CRASH300N", "CRASH500", "CRASH600", "CRASH900", "CRASH1000",
    "JD10", "JD25", "JD50", "JD75", "JD100", "stpRNG", "stpRNG2", "stpRNG3", "stpRNG4", "stpRNG5",
    "RDBEAR", "RDBULL", "USTEC", "VIX",
]
DERIV_PAIRS = {
    "R_10", "R_25", "R_50", "R_75", "R_100",
    "1HZ10V", "1HZ15V", "1HZ25V", "1HZ30V", "1HZ50V", "1HZ75V", "1HZ80V", "1HZ90V",
    "1HZ100V", "1HZ150V", "1HZ200V", "1HZ250V",
    "BOOM300N", "BOOM500", "BOOM600", "BOOM900", "BOOM1000",
    "CRASH300N", "CRASH500", "CRASH600", "CRASH900", "CRASH1000",
    "JD10", "JD25", "JD50", "JD75", "JD100",
    "stpRNG", "stpRNG2", "stpRNG3", "stpRNG4", "stpRNG5", "RDBEAR", "RDBULL", "USTEC",
}
DERIV_24_7_PAIRS = DERIV_PAIRS - {"USTEC"}

MARKET_CATEGORIES = {
    "Forex": [p for p in FOREX_PAIRS if "/" in p and not p.startswith(("XAU/", "XAG/"))],
    "Metals": ["XAU/USD", "XAG/USD"],
    "Volatility indices": sorted(p for p in DERIV_PAIRS if p.startswith(("R_", "1HZ"))),
    "Boom & Crash": sorted(p for p in DERIV_PAIRS if p.startswith(("BOOM", "CRASH"))),
    "Jump indices": sorted(p for p in DERIV_PAIRS if p.startswith("JD")),
    "Step & derived": sorted(p for p in DERIV_PAIRS if p.startswith(("stp", "RDB"))),
    "Stock indices": ["USTEC", "VIX"],
}

# Timeframes -> minutes.
TIMEFRAME_MINUTES = {"5m": 5, "15m": 15, "1h": 60, "4h": 240, "1d": 1440}

# Original multi-timeframe weights (higher timeframes matter more).
MTF_WEIGHTS = {"1d": 0.30, "4h": 0.25, "1h": 0.25, "15m": 0.15, "5m": 0.05}


def context_timeframes(base: str) -> list[str]:
    """Timeframes strictly higher than ``base`` that give it context."""
    base_min = TIMEFRAME_MINUTES[base]
    return [tf for tf, m in TIMEFRAME_MINUTES.items() if m > base_min]


def pip_size(pair: str) -> float:
    """Price distance of one pip; metal pip conventions are explicit and broker-dependent."""
    if pair == "XAU/USD":
        return 0.01
    if pair == "XAG/USD":
        return 0.001
    if pair in DERIV_PAIRS:
        return 1.0
    if "/" not in pair:
        return 1.0
    return 0.01 if pair.split("/")[1] == "JPY" else 0.0001


# Assumed round-trip spread in pips. PLACEHOLDERS - set to your broker's real values.
DEFAULT_SPREAD_PIPS = {
    "USD/ZAR": 25.0, "EUR/ZAR": 45.0, "GBP/ZAR": 55.0,
    "XAU/USD": 35.0, "XAG/USD": 5.0,
    "R_10": 1.0, "R_75": 2.0, "R_100": 2.0, "1HZ80V": 2.0, "USTEC": 2.0, "VIX": 1.0,
}
DEFAULT_SPREAD_PIPS_MAJOR = 1.2
DEFAULT_SPREAD_PIPS_CROSS = 2.0


def assumed_spread_pips(pair: str) -> float:
    if pair in DEFAULT_SPREAD_PIPS:
        return DEFAULT_SPREAD_PIPS[pair]
    if pair in DERIV_PAIRS:
        return 2.0
    if "/" not in pair:
        return 1.0
    base, quote = pair.split("/")
    majors = {"EUR/USD", "USD/JPY", "GBP/USD", "USD/CHF", "AUD/USD", "USD/CAD", "NZD/USD"}
    return DEFAULT_SPREAD_PIPS_MAJOR if pair in majors else DEFAULT_SPREAD_PIPS_CROSS


# Forex sessions in UTC hours (start, end). Real hours shift ~1h with northern DST;
# this is a documented approximation. SAST = UTC+2 all year.
SESSIONS_UTC = {
    "Sydney": (22, 7),
    "Tokyo": (0, 9),
    "London": (8, 17),
    "New York": (13, 22),
}

# Weak prior for how liquid a session label is. Used only for a small score component
# and replaced by measured per-session backtest statistics once enough trades exist.
SESSION_PRIOR = {
    "London-New York": 0.90, "London": 0.80, "New York": 0.75, "Tokyo-London": 0.65,
    "Tokyo": 0.55, "Sydney": 0.45, "Off-hours": 0.35, "Closed": 0.0,
}


@dataclass
class SignalConfig:
    """Tunable rule-engine parameters. Defaults are heuristics, NOT optimised values."""

    # directional component weights (re-normalised internally)
    w_trend: float = 0.20
    w_momentum: float = 0.15
    w_structure: float = 0.20
    w_pattern: float = 0.10
    w_smc: float = 0.15
    w_mtf: float = 0.20

    entry_threshold: float = 0.35      # |net directional score| needed to leave WAIT
    mtf_veto: float = 0.50             # higher-timeframe opposition that vetoes a trade
    min_rr: float = 1.5                # minimum acceptable reward:risk
    target_rr: float = 2.0             # take-profit = target_rr * risk
    sl_atr_min: float = 1.2            # minimum stop distance in ATRs
    sl_atr_max: float = 3.0            # maximum stop distance in ATRs
    sl_atr_default: float = 1.5
    max_cost_to_risk: float = 0.25     # spread may be at most 25% of the stop distance
    atr_floor_ratio: float = 0.5       # ATR below 0.5x its 100-bar median -> dead market
    atr_ceiling_ratio: float = 3.0     # ATR above 3x median -> disorderly market
    max_hold_bars: int = 48            # timeout for a trade (bars of the base timeframe)
    swing_k: int = 3                   # bars either side to confirm a swing point
    structure_memory: int = 20         # bars a BOS/CHoCH stays "fresh"
    block_rollover: bool = True

    def weights(self) -> dict:
        w = {
            "trend": self.w_trend, "momentum": self.w_momentum,
            "structure": self.w_structure, "pattern": self.w_pattern,
            "smc": self.w_smc, "mtf": self.w_mtf,
        }
        total = sum(w.values())
        return {k: v / total for k, v in w.items()}
