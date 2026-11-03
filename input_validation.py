import datetime
import math


def whole_credit(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and float(value).is_integer():
        return int(value)
    return None


def restored_time(value, fallback):
    """Normalize old DB values without passing blank/invalid state into widgets."""
    if isinstance(value, datetime.time):
        return value
    if isinstance(value, str):
        try:
            return datetime.time.fromisoformat(value)
        except ValueError:
            pass
    return fallback
