"""Validation and formatting for per-asset label settings."""
import math

from qgis.PyQt.QtCore import QVariant


def validate_label_settings(settings, columns):
    """Return problems; None means the original built-in label behavior."""
    if settings is None:
        return []
    if not isinstance(settings, dict):
        return ["Label settings must be an object."]
    mode = settings.get("mode")
    if mode not in ("custom", "disabled"):
        return ["Unknown label mode."]
    if mode == "disabled":
        return []
    errors = []
    fields = settings.get("fields", [])
    if not isinstance(fields, list) or any(not isinstance(f, str) or not f for f in fields):
        errors.append("Label fields must be a list of field names.")
        fields = []
    missing = [name for name in fields if name not in columns]
    if missing:
        errors.append("Missing label fields: " + ", ".join(missing))
    for key in ("separator", "prefix", "suffix"):
        value = settings.get(key, " " if key == "separator" else "")
        if not isinstance(value, str) or "\n" in value or "\r" in value:
            errors.append(f"Label {key} must be single-line text.")
    prefix, suffix = settings.get("prefix", ""), settings.get("suffix", "")
    if not fields and not any(isinstance(v, str) and v.strip() for v in (prefix, suffix)):
        errors.append("Choose at least one field or enter fixed text.")
    height = settings.get("height")
    if height is not None:
        if isinstance(height, bool) or not isinstance(height, (int, float)) or not math.isfinite(height) or height <= 0:
            errors.append("Label height must be a positive finite number.")
    if not isinstance(settings.get("include_abandoned", False), bool):
        errors.append("The abandoned-label setting must be true or false.")
    return errors


def label_value(value):
    """Convert a source value to single-line text without printing GIS nulls."""
    if value is None:
        return ""
    if isinstance(value, QVariant):
        if value.isNull():
            return ""
        value = value.value()
        if value is None:
            return ""
    return str(value).replace("\r", " ").replace("\n", " ").strip()


def format_custom_label(settings, value_for_field):
    """Join non-empty values; don't emit a prefix alone for empty field values."""
    fields = settings.get("fields", [])
    values = [label_value(value_for_field(name)) for name in fields]
    nonempty = [value for value in values if value]
    if fields and not nonempty:
        return ""
    text = settings.get("separator", " ").join(nonempty)
    return (settings.get("prefix", "") + text + settings.get("suffix", "")).strip()
