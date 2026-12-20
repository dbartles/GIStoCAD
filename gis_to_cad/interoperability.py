"""Rotation conventions and safe, typed GIS metadata in DXF XDATA."""
import base64
import datetime
import json
import math

from qgis.PyQt.QtCore import QByteArray, QDate, QDateTime, QTime, Qt, QVariant

APPID = "GIS_TO_CAD"
MARKER = "GIS_TO_CAD_V1"
ROTATION_CONVENTIONS = ("ccw_east", "cw_east", "cw_north", "ccw_north")
# Conservative budget, including UTF-16 size and per-tag overhead, below 16 KiB.
XDATA_BUDGET = 12000
XDATA_CHUNK = 200


def validate_rotation_settings(settings, columns):
    if settings is None:
        return []
    if not isinstance(settings, dict):
        return ["Rotation settings must be an object."]
    errors = []
    field = settings.get("field")
    if not isinstance(field, str) or not field:
        errors.append("Select a rotation field.")
    elif field not in columns:
        errors.append(f"Rotation field not found: {field}.")
    if settings.get("convention") not in ROTATION_CONVENTIONS:
        errors.append("Select a supported rotation convention.")
    base = settings.get("base_angle", 0.0)
    if (isinstance(base, bool) or not isinstance(base, (int, float))
            or not -360 <= base <= 360 or not math.isfinite(base)):
        errors.append("The symbol reference angle must be between -360° and 360°.")
    return errors


def rotation_degrees(value, convention, base_angle=0.0):
    """Convert source degrees to DXF counterclockwise degrees from east.

    Missing or nonnumeric values raise ValueError; callers may report a zero
    fallback without confusing it with a valid zero-degree source value.
    """
    if isinstance(value, QVariant):
        value = None if value.isNull() else value.value()
    if value is None or isinstance(value, bool) or (isinstance(value, str) and not value.strip()):
        raise ValueError("missing rotation")
    if convention not in ROTATION_CONVENTIONS:
        raise ValueError("unsupported rotation convention")
    if (isinstance(base_angle, bool) or not isinstance(base_angle, (int, float))
            or not -360 <= base_angle <= 360 or not math.isfinite(base_angle)):
        raise ValueError("invalid symbol reference angle")
    try:
        angle = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("nonnumeric rotation") from exc
    if not math.isfinite(angle):
        raise ValueError("nonfinite rotation")
    if convention == "cw_east":
        angle = -angle
    elif convention == "cw_north":
        angle = 90 - angle
    elif convention == "ccw_north":
        angle = 90 + angle
    return (angle - base_angle) % 360.0


def validate_attribute_settings(settings, columns):
    if settings is None:
        return []
    if not isinstance(settings, dict):
        return ["GIS attribute settings must be an object."]
    mode = settings.get("mode")
    if mode == "all":
        return []
    if mode != "selected":
        return ["Choose selected fields or all fields for GIS attributes."]
    fields = settings.get("fields")
    if not isinstance(fields, list) or not fields or any(not isinstance(f, str) or not f for f in fields):
        return ["Select at least one GIS attribute field."]
    if len(set(fields)) != len(fields):
        return ["GIS attribute fields must not be repeated."]
    missing = [field for field in fields if field not in columns]
    return ["GIS attribute fields not found: " + ", ".join(missing)] if missing else []


def _json_value(value):
    if isinstance(value, QVariant):
        value = None if value.isNull() else value.value()
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else {"encoding": "nonfinite_float", "value": str(value)}
    if isinstance(value, (QDateTime, QTime)):
        return value.toString(Qt.ISODateWithMs) if value.isValid() else None
    if isinstance(value, QDate):
        return value.toString(Qt.ISODate) if value.isValid() else None
    if isinstance(value, (datetime.datetime, datetime.date, datetime.time)):
        return value.isoformat()
    if isinstance(value, (QByteArray, bytes, bytearray)):
        return {"encoding": "base64", "value": base64.b64encode(bytes(value)).decode("ascii")}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    if isinstance(value, dict) and all(isinstance(key, str) for key in value):
        return {key: _json_value(item) for key, item in value.items()}
    raise ValueError(f"unsupported GIS attribute type: {type(value).__name__}")


def make_xdata_tags(asset_key, layer_name, feature, fields):
    """Encode identity and chosen typed fields without truncation or evaluation."""
    attributes = []
    for field in fields:
        name = field.name()
        try:
            value = _json_value(feature[name])
        except (ValueError, TypeError) as exc:
            raise ValueError(f"{asset_key}, feature {feature.id()}, field {name}: {exc}") from exc
        attributes.append({"name": name, "type": field.typeName(), "value": value})
    record = {"version": 1, "asset_type": asset_key, "source_layer": layer_name,
              "feature_id": str(feature.id()), "attributes": attributes}
    text = json.dumps(record, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
    chunks = [text[i:i + XDATA_CHUNK] for i in range(0, len(text), XDATA_CHUNK)]
    estimate = len(text.encode("utf-16-le")) + (len(chunks) + 2) * 16 + len(APPID) * 2
    if estimate > XDATA_BUDGET:
        raise ValueError(f"{asset_key}, feature {feature.id()}: GIS attributes exceed the safe "
                         "XDATA size limit; choose fewer or shorter fields. No DXF was saved.")
    return [(1000, MARKER)] + [(1000, chunk) for chunk in chunks]


def read_xdata_record(entity):
    """Return our decoded record or None; reject malformed or unknown records."""
    if not entity.has_xdata(APPID):
        return None
    tags = entity.get_xdata(APPID)
    if not tags or any(tag.code != 1000 for tag in tags) or tags[0].value != MARKER:
        raise ValueError(f"Unsupported or malformed GIS XDATA on entity {entity.dxf.handle}.")
    try:
        record = json.loads("".join(tag.value for tag in tags[1:]))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid GIS XDATA on entity {entity.dxf.handle}.") from exc
    if (not isinstance(record, dict) or record.get("version") != 1
            or any(not isinstance(record.get(key), str)
                   for key in ("asset_type", "source_layer", "feature_id"))
            or not isinstance(record.get("attributes"), list)
            or any(not isinstance(a, dict) or not isinstance(a.get("name"), str)
                   or not isinstance(a.get("type"), str) or "value" not in a
                   for a in record["attributes"])):
        raise ValueError(f"Invalid GIS XDATA record on entity {entity.dxf.handle}.")
    return record
