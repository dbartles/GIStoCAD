"""Validation and sizing helpers for line-direction arrows."""
import math


MIN_ARROW_SIZE = 0.0001
MAX_ARROW_SIZE = 1_000_000_000.0


def validate_arrow_size(size):
    """Return validation errors; None means inherit the next default."""
    if size is None:
        return []
    if not isinstance(size, dict):
        return ["Arrow size must contain length and width."]
    errors = []
    for key in ("length", "width"):
        value = size.get(key)
        if (isinstance(value, bool) or not isinstance(value, (int, float))
                or not MIN_ARROW_SIZE <= value <= MAX_ARROW_SIZE or not math.isfinite(value)):
            errors.append(f"Arrow {key} must be between {MIN_ARROW_SIZE:g} and {MAX_ARROW_SIZE:g} coordinate units.")
    return errors


def default_arrow_size(label_height):
    """Original tip-to-base length and full base width, in coordinate units."""
    return {"length": label_height * 1.5, "width": label_height * 1.2}
