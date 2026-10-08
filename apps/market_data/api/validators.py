from rest_framework.exceptions import ValidationError

from apps.analysis.config import FOREX_PAIRS, TIMEFRAME_MINUTES


def clean_pair(value) -> str:
    if value not in FOREX_PAIRS:
        raise ValidationError({"pair": f"Unsupported pair. Choose one of: {', '.join(FOREX_PAIRS)}"})
    return value


def clean_timeframe(value) -> str:
    if value not in TIMEFRAME_MINUTES:
        raise ValidationError({"timeframe": f"Unsupported timeframe. Choose one of: {', '.join(TIMEFRAME_MINUTES)}"})
    return value


def clean_int(value, name, default, lo, hi) -> int:
    try:
        v = int(value if value not in (None, "") else default)
    except (TypeError, ValueError):
        raise ValidationError({name: "Must be an integer."})
    if not lo <= v <= hi:
        raise ValidationError({name: f"Must be between {lo} and {hi}."})
    return v


def clean_float(value, name, default, lo, hi) -> float:
    try:
        v = float(value if value not in (None, "") else default)
    except (TypeError, ValueError):
        raise ValidationError({name: "Must be a number."})
    if not (lo <= v <= hi) or v != v:
        raise ValidationError({name: f"Must be between {lo} and {hi}."})
    return v
