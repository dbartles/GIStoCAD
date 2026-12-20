"""
dxf_exporter.py — DXF Export Engine
=====================================
Reads configured GeoPackage layers and writes a structured AutoCAD DXF file.

Three rendering states per asset:
  Public / active  →  full system colour, CONTINUOUS linetype
  Private / active →  full system colour, DASHED linetype
  Abandoned        →  ACI 8 (dark grey), DASHED linetype  [takes priority]

Private is triggered by:
  • LIFESTATUS value in the asset's dashed_vals list, OR
  • OWNERSHIP value NOT in the asset's public_owner_vals list

Abandoned is triggered by:
  • LIFESTATUS value in the asset's abandoned_vals list
"""

import math
import os
import stat
import uuid
from collections import Counter
from typing import Dict, Any, List, Callable, Optional

import ezdxf
from ezdxf import colors as dxf_colors

from qgis.core import QgsVectorLayer, QgsWkbTypes
from qgis.PyQt.QtCore import QVariant

# ACI 8 (dark grey) is the standard colour for abandoned infrastructure
# in most municipal CAD systems and the National CAD Standard (NCS).
ABANDONED_COLOR = 8


# ── Public entry point ─────────────────────────────────────────────────────────

def validate_export_paths(gpkg_path, output_path):
    """Reject unsafe or unusable inputs before any DXF is written."""
    if not isinstance(gpkg_path, str) or not gpkg_path or not os.path.isfile(gpkg_path):
        raise ValueError("Select an existing input GeoPackage file.")
    if not isinstance(output_path, str) or not output_path.strip():
        raise ValueError("Specify an output DXF path.")
    input_real = os.path.normcase(os.path.realpath(gpkg_path))
    output_real = os.path.normcase(os.path.realpath(output_path))
    if input_real == output_real or (os.path.exists(output_path) and os.path.samefile(gpkg_path, output_path)):
        raise ValueError("The output must not overwrite the input GeoPackage.")
    if not output_path.lower().endswith(".dxf"):
        raise ValueError("The output filename must end in .dxf.")
    if os.path.isdir(output_path):
        raise ValueError("The output path is a directory, not a file.")
    if not os.path.isdir(os.path.dirname(os.path.realpath(output_path))):
        raise ValueError("The output folder does not exist.")


def _save_document_safely(doc, output_path):
    """Write beside the destination and replace it only after a complete save."""
    # Follow an existing symlink instead of replacing the link itself.
    destination = os.path.realpath(output_path)
    directory = os.path.dirname(destination)
    basename = os.path.basename(destination)
    temp_path = None
    try:
        for _ in range(10):
            candidate = os.path.join(directory, f".{basename}.{uuid.uuid4().hex}.tmp")
            try:
                fd = os.open(candidate, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
            except FileExistsError:
                continue
            temp_path = candidate
            os.close(fd)
            break
        if temp_path is None:
            raise OSError("Could not allocate a temporary DXF file.")
        if os.path.exists(destination):
            os.chmod(temp_path, stat.S_IMODE(os.stat(destination).st_mode))
        doc.saveas(temp_path)
        os.replace(temp_path, destination)
    finally:
        if temp_path and os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except OSError:
                pass  # Keep the original export error if cleanup is not possible.


def export_to_dxf(config: Dict[str, Any], progress_cb: Optional[Callable] = None) -> List[str]:
    """
    Run the full GIS → DXF conversion.

    config keys:
        gpkg_path     str   path to GeoPackage
        output_path   str   path for output .dxf
        label_height  float text height in coordinate units
        dxf_units     int   DXF INSUNITS value (2=feet, 4=mm, 6=m, 21=US survey feet)
        arrow_direction str  "off" (default), "forward" or "reverse" relative
                             to digitized line geometry, not verified flow
        arrow_min_length float  minimum length (coord units) for built-in line
                              arrows; 0 or omitted disables built-in arrows
        arrow_size    dict|None global tip-to-base length and full base width;
                              None preserves the original label-relative size
        lineweights   dict|None global CAD layer lineweights in 0.01 mm units
        assets        dict  keyed by asset key → {
                              enabled           bool
                              layer_name        str
                              field_map         dict  logical_key → column_name
                              dashed_vals       list  LIFESTATUS → private
                              abandoned_vals    list  LIFESTATUS → abandoned
                              public_owner_vals list  OWNERSHIP  → public
                              label_settings    dict|None per-asset text settings
                              arrow_size        dict|None per-asset size override
                              lineweights       dict|None per-asset CAD overrides
                              rotation_settings dict|None point rotation field/convention
                              attribute_settings dict|None opt-in GIS XDATA fields
                            }
        custom_assets list  optional — user-defined asset type dicts (see
                              asset_config.build_custom_asset_def); their keys
                              take precedence over the built-in registry
    """
    from .asset_config import migrate_water_main_config
    from .arrow_settings import validate_arrow_size
    from .interoperability import (APPID, make_xdata_tags, rotation_degrees,
                                   validate_attribute_settings, validate_rotation_settings)
    config, warnings = migrate_water_main_config(config)
    validate_export_paths(config.get("gpkg_path"), config.get("output_path"))
    global_arrow_size = config.get("arrow_size")
    global_size_errors = validate_arrow_size(global_arrow_size)
    if global_size_errors:
        warnings.append("Global arrow size invalid; inherited arrows disabled — " +
                        "; ".join(global_size_errors))
    arrow_direction = config.get("arrow_direction", "off")
    if arrow_direction not in ("off", "forward", "reverse"):
        warnings.append("Unrecognized arrow direction; direction arrows were disabled.")
        arrow_direction = "off"

    def progress(msg, pct=None):
        if progress_cb:
            progress_cb(msg, pct)

    from .asset_config import build_custom_asset_def
    custom_defs = {
        d["key"]: build_custom_asset_def(d)
        for d in config.get("custom_assets", []) if d.get("key")
    }

    progress("Initialising DXF document…", 0)
    doc, msp = _create_document(config.get("dxf_units", 6))

    progress("Defining layers and symbols…", 5)
    _setup_layers(doc, config, custom_defs, warnings)
    _define_blocks(doc)
    if any(asset.get("enabled") and asset.get("attribute_settings") is not None
           for asset in config.get("assets", {}).values()):
        doc.appids.add(APPID)

    gpkg = config["gpkg_path"]
    assets = config.get("assets", {})
    enabled = [key for key, cfg in assets.items() if cfg.get("enabled")]

    total = len(enabled)
    written_total = 0
    for idx, key in enumerate(enabled):
        asset_cfg = assets[key]
        layer_name = asset_cfg.get("layer_name", "")
        if not layer_name:
            warnings.append(f"{key}: no layer selected — skipped.")
            continue

        pct = 10 + int(85 * idx / max(total, 1))
        progress(f"Processing {key} ({layer_name})…", pct)

        vlayer = QgsVectorLayer(f"{gpkg}|layername={layer_name}", layer_name, "ogr")
        if not vlayer.isValid():
            warnings.append(f"{key}: could not open layer '{layer_name}' — skipped.")
            continue

        available_cols = {f.name() for f in vlayer.fields()}
        from .label_settings import format_custom_label, validate_label_settings
        label_settings = asset_cfg.get("label_settings")
        label_errors = validate_label_settings(label_settings, available_cols)
        if label_errors:
            warnings.append(f"{key}: labels skipped — " + "; ".join(label_errors))
            label_settings = {"mode": "disabled"}
        fmap = asset_cfg.get("field_map", {})
        missing_columns = sorted({col for col in fmap.values() if col and col not in available_cols})
        if missing_columns:
            warnings.append(f"{key} ({layer_name}): mapped columns not found: " +
                            ", ".join(missing_columns) + "; their values will be blank.")
        dashed_vals       = set(asset_cfg.get("dashed_vals", []))
        abandoned_vals    = set(asset_cfg.get("abandoned_vals", []))
        public_owner_vals = set(asset_cfg.get("public_owner_vals", []))

        from .asset_config import ASSET_REGISTRY
        asset_def = custom_defs.get(key) or next(
            (a for a in ASSET_REGISTRY if a.key == key), None)
        if asset_def is None:
            warnings.append(f"{key}: not found in ASSET_REGISTRY — skipped.")
            continue
        rotation_settings = asset_cfg.get("rotation_settings")
        attribute_settings = asset_cfg.get("attribute_settings")
        interop_errors = (validate_rotation_settings(rotation_settings, available_cols) +
                          validate_attribute_settings(attribute_settings, available_cols))
        if rotation_settings is not None and asset_def.geometry_type != "point":
            interop_errors.append("Symbol rotation is supported only for point assets.")
        if interop_errors:
            raise ValueError(f"{key} ({layer_name}): " + "; ".join(interop_errors))
        source_fields = list(vlayer.fields())
        if attribute_settings is None:
            metadata_fields = None
        elif attribute_settings["mode"] == "all":
            metadata_fields = source_fields
        else:
            by_name = {field.name(): field for field in source_fields}
            metadata_fields = [by_name[name] for name in attribute_settings["fields"]]

        lbl_height = config.get("label_height", 1.0)
        text_height = (label_settings.get("height") or lbl_height
                       if label_settings and label_settings.get("mode") == "custom"
                       else lbl_height)
        include_abandoned = bool(label_settings and label_settings.get("mode") == "custom"
                                 and label_settings.get("include_abandoned", False))
        arrow_min_length = float(config.get("arrow_min_length", 0) or 0)
        asset_arrow_size = asset_cfg.get("arrow_size")
        asset_direction = arrow_direction
        if asset_def.geometry_type == "line":
            size_errors = validate_arrow_size(asset_arrow_size)
            if size_errors:
                warnings.append(f"{key}: arrows disabled — " + "; ".join(size_errors))
                asset_direction = "off"
            elif asset_arrow_size is None and global_size_errors:
                asset_direction = "off"
        effective_arrow_size = (asset_arrow_size if asset_arrow_size is not None else global_arrow_size)
        sym_scale  = lbl_height * 2.0  # global height continues to control symbols

        expected_type = {"line": QgsWkbTypes.LineGeometry, "point": QgsWkbTypes.PointGeometry,
                         "polygon": QgsWkbTypes.PolygonGeometry}.get(asset_def.geometry_type)
        if expected_type is None:
            warnings.append(f"{key}: unsupported asset geometry type '{asset_def.geometry_type}' — layer skipped.")
            continue
        count = 0
        skipped = Counter()
        partial_parts = 0
        invalid_polygon_count = 0
        invalid_rotation_count = 0
        for feature in vlayer.getFeatures():
            geom = feature.geometry()
            if geom is None or geom.isNull() or geom.isEmpty():
                skipped["null or empty geometry"] += 1
                continue
            wkb_type = geom.wkbType()
            if QgsWkbTypes.geometryType(wkb_type) != expected_type:
                skipped[f"incompatible geometry (expected {asset_def.geometry_type})"] += 1
                continue
            if QgsWkbTypes.isCurvedType(wkb_type):
                skipped["unsupported curved geometry"] += 1
                continue
            if asset_def.geometry_type == "point" and QgsWkbTypes.isMultiType(wkb_type):
                skipped["unsupported multipart point geometry"] += 1
                continue

            def fval(logical_key, _fmap=fmap, _available=available_cols, _feat=feature):
                col = _fmap.get(logical_key, "")
                if col and col in _available:
                    v = _feat[col]
                    return "" if v is None or (isinstance(v, QVariant) and v.isNull()) else str(v)
                return ""

            lifestatus = fval("lifestatus")
            ownership  = fval("ownership")

            # Determine rendering state — abandoned beats private
            is_abandoned = lifestatus in abandoned_vals
            is_private   = (not is_abandoned) and (
                lifestatus in dashed_vals
                or (ownership and public_owner_vals and ownership not in public_owner_vals)
            )

            label_text = None
            if label_settings is not None:
                label_text = (format_custom_label(label_settings, lambda col: feature[col])
                              if label_settings.get("mode") == "custom" else "")

            bad_parts = 0
            skip_reason = "degenerate or nonfinite geometry"
            invalid_polygon = (asset_def.geometry_type == "polygon" and not geom.isGeosValid())
            invalid_rotation = False
            rotation = 0.0
            if rotation_settings is not None:
                try:
                    rotation = rotation_degrees(feature[rotation_settings["field"]],
                                                rotation_settings["convention"],
                                                rotation_settings.get("base_angle", 0.0))
                except ValueError:
                    invalid_rotation = True

            metadata_cache = []
            def attach_metadata(entity):
                if metadata_fields is not None:
                    if not metadata_cache:
                        metadata_cache.extend(make_xdata_tags(key, layer_name, feature, metadata_fields))
                    entity.set_xdata(APPID, metadata_cache)
            if asset_def.geometry_type == "line":
                written, bad_parts = _add_pipe(
                    msp, geom, asset_def, is_abandoned, is_private,
                    fval, lbl_height, arrow_min_length, asset_direction,
                    is_custom=key in custom_defs, label_text=label_text,
                    text_height=text_height, include_abandoned=include_abandoned,
                    arrow_size=effective_arrow_size, on_entity=attach_metadata)
            elif asset_def.geometry_type == "polygon":
                written, bad_parts = _add_polygon(msp, geom, asset_def, is_abandoned,
                                                 on_entity=attach_metadata)
            else:
                if label_text is None:
                    label_text = _make_point_label(asset_def, fval)
                written, skip_reason = _add_point_asset(
                    msp, geom, asset_def, is_abandoned, sym_scale, text_height,
                    label_text, include_abandoned, rotation=rotation, on_entity=attach_metadata)

            if written:
                count += 1
                partial_parts += bad_parts
                if invalid_polygon:
                    invalid_polygon_count += 1
                if invalid_rotation:
                    invalid_rotation_count += 1
            else:
                skipped[skip_reason] += 1

        written_total += count
        if skipped:
            details = "; ".join(f"{number} {reason}" for reason, number in sorted(skipped.items()))
            warnings.append(f"{key} ({layer_name}): skipped {sum(skipped.values())} feature(s): {details}.")
        if partial_parts:
            warnings.append(f"{key} ({layer_name}): skipped {partial_parts} invalid or degenerate part(s) "
                            "within exported features.")
        if invalid_polygon_count:
            warnings.append(f"{key} ({layer_name}): {invalid_polygon_count} polygon(s) have invalid topology; "
                            "their outlines were exported. Review the source geometry.")
        if invalid_rotation_count:
            warnings.append(f"{key} ({layer_name}): {invalid_rotation_count} point(s) had missing or invalid "
                            "rotation values and used 0° CAD rotation.")
        if count == 0 and not skipped:
            warnings.append(f"{key} ({layer_name}): no features were available to export.")
        progress(f"  → {count} features written; {sum(skipped.values())} skipped", pct)

    if not written_total:
        detail = "\n" + "\n".join(warnings) if warnings else ""
        raise ValueError("No features were exported; no DXF was saved." + detail)

    progress("Saving DXF file…", 97)
    _save_document_safely(doc, config["output_path"])
    progress("Done.", 100)

    return warnings


# ── DXF document setup ─────────────────────────────────────────────────────────

def _create_document(dxf_units: int):
    doc = ezdxf.new(dxfversion="R2010")
    doc.header["$INSUNITS"] = dxf_units
    doc.header["$LTSCALE"] = 1.0
    doc.linetypes.add("DASHED",  pattern=[0.5,  0.25, -0.25])
    doc.linetypes.add("DASHED2", pattern=[0.25, 0.125, -0.125])
    msp = doc.modelspace()
    return doc, msp


def _setup_layers(doc, config: dict, custom_defs: dict = None, warnings=None):
    """Create all DXF layers needed for enabled assets.

    Layer naming follows a common municipal CAD convention:
      {BASE}-PUB   active public asset   — system colour, CONTINUOUS
      {BASE}-PRV   active private asset  — system colour, DASHED
      {BASE}-ABN   abandoned asset       — ACI 8 (grey),  DASHED
      {BASE}-LBL   labels                — ACI 7 (white/black)
    """
    from .asset_config import ASSET_REGISTRY
    from .lineweight_settings import resolve_lineweight, validate_lineweights

    if warnings is None:
        warnings = []
    assets = config.get("assets", {})
    global_weights = config.get("lineweights")
    errors = validate_lineweights(global_weights)
    if errors:
        warnings.append("Invalid global lineweights; CAD defaults used — " + "; ".join(errors))
        global_weights = None
    created = {}

    def add_layer(name, color, linetype="CONTINUOUS", lineweight=None):
        # CAD layer names are case-insensitive. One layer cannot carry two weights.
        key = name.upper()
        if key in created:
            if created[key] != lineweight:
                warnings.append(f"Layer '{name}' has conflicting lineweights; the first setting was used.")
            return
        options = {"color": color, "linetype": linetype}
        if lineweight is not None:
            options["lineweight"] = lineweight
        doc.layers.add(name, **options)
        created[key] = lineweight

    defs = list(ASSET_REGISTRY)
    if custom_defs:
        defs.extend(custom_defs.values())
    for asset_def in defs:
        if not assets.get(asset_def.key, {}).get("enabled"):
            continue

        c    = asset_def.cad_color
        base = asset_def.cad_layer
        override = assets.get(asset_def.key, {}).get("lineweights")
        errors = validate_lineweights(override, override=True)
        if errors:
            warnings.append(f"{asset_def.key}: invalid lineweights; global settings used — " +
                            "; ".join(errors))
            override = None

        def weight(category):
            return resolve_lineweight(global_weights, override, category)

        if asset_def.geometry_type == "line":
            add_layer(f"{base}-PUB", c,               "CONTINUOUS", weight("active"))
            add_layer(f"{base}-PRV", c,               "DASHED", weight("private"))
            add_layer(f"{base}-ABN", ABANDONED_COLOR, "DASHED", weight("abandoned"))
            add_layer(f"{base}-LBL", 7, lineweight=weight("labels"))
        else:
            add_layer(base,          c,               "CONTINUOUS", weight("active"))
            add_layer(f"{base}-ABN", ABANDONED_COLOR, "CONTINUOUS", weight("abandoned"))
            label_settings = assets.get(asset_def.key, {}).get("label_settings")
            if asset_def.label_template or (isinstance(label_settings, dict)
                                            and label_settings.get("mode") == "custom"):
                add_layer(f"{base}-LBL", 7, lineweight=weight("labels"))


# ── Point asset symbols (DXF Blocks) ──────────────────────────────────────────

def _define_blocks(doc):
    """
    Define all point symbol blocks.  Each block is drawn in a ~1-unit bounding
    box centred on (0,0).  Scale at insert time with xscale/yscale.
    """

    def new(name):
        return doc.blocks.get(name) if name in doc.blocks else doc.blocks.new(name)

    # ── Water ──────────────────────────────────────────────────────────────────

    b = new("HYDRANT")
    b.add_lwpolyline([(-0.30, -0.40), (0.30, -0.40), (0.30, 0.15), (-0.30, 0.15)], close=True)
    b.add_circle((0, 0.15), radius=0.15)
    b.add_line((-0.10, -0.40), (-0.10, -0.55))
    b.add_line(( 0.10, -0.40), ( 0.10, -0.55))
    b.add_line((-0.15, -0.55), ( 0.15, -0.55))
    b.add_line((-0.30,  0.00), (-0.45,  0.00))
    b.add_line(( 0.30,  0.00), ( 0.45,  0.00))

    b = new("WATER_VALVE")
    b.add_circle((0, 0), radius=0.35)
    b.add_line((-0.35, 0), (0.35, 0))
    b.add_line((0, 0), (0, 0.50))

    b = new("PRV")
    b.add_lwpolyline([(0, 0.45), (0.45, 0), (0, -0.45), (-0.45, 0)], close=True)
    b.add_text("PRV", dxfattribs={"height": 0.20, "insert": (-0.20, -0.10)})

    b = new("AIR_VALVE")
    b.add_circle((0, 0), radius=0.35)
    b.add_lwpolyline([(-0.15, -0.10), (0.15, -0.10), (0, 0.20)], close=True)

    b = new("WATER_METER")
    b.add_lwpolyline([(-0.30, -0.20), (0.30, -0.20), (0.30, 0.20), (-0.30, 0.20)], close=True)
    b.add_text("M", dxfattribs={"height": 0.25, "insert": (-0.10, -0.12)})

    b = new("PUMP_STATION")
    b.add_circle((0, 0), radius=0.45)
    b.add_circle((0, 0), radius=0.30)
    b.add_line((-0.20, 0), (0.20, 0))
    b.add_line((0.10,  0.10), (0.20, 0))
    b.add_line((0.10, -0.10), (0.20, 0))

    b = new("STORAGE_TANK")
    b.add_circle((0, 0), radius=0.45)
    b.add_circle((0, 0), radius=0.30)
    b.add_text("T", dxfattribs={"height": 0.25, "insert": (-0.10, -0.12)})

    # Backflow Preventer — circle with BP tag (standard general-drawing symbol)
    b = new("BACKFLOW_PREVENTER")
    b.add_circle((0, 0), radius=0.35)
    b.add_text("BP", dxfattribs={"height": 0.20, "insert": (-0.16, -0.10)})

    # Washout / Flush Connection — stubbed circle (flush hydrant plan view)
    b = new("WASHOUT")
    b.add_circle((0, 0), radius=0.30)
    b.add_line((0, -0.30), (0, -0.50))
    b.add_line((-0.12, -0.50), (0.12, -0.50))
    b.add_text("W", dxfattribs={"height": 0.20, "insert": (-0.08, -0.10)})

    # ── Sanitary ───────────────────────────────────────────────────────────────

    b = new("MANHOLE")
    b.add_circle((0, 0), radius=0.45)
    b.add_line((-0.45, 0), (0.45, 0))
    b.add_line((0, -0.45), (0, 0.45))

    b = new("LIFT_STATION")
    b.add_circle((0, 0), radius=0.45)
    b.add_line((0, -0.30), (0,  0.30))
    b.add_line((-0.15, 0.12), (0, 0.30))
    b.add_line(( 0.15, 0.12), (0, 0.30))
    b.add_text("LS", dxfattribs={"height": 0.18, "insert": (-0.16, -0.38)})

    b = new("CLEANOUT")
    b.add_lwpolyline([(-0.25, -0.25), (0.25, -0.25), (0.25, 0.25), (-0.25, 0.25)], close=True)
    b.add_line((-0.25, -0.25), (0.25, 0.25))

    # Sanitary Valve — bowtie (two triangles meeting at centre)
    b = new("SEWER_VALVE")
    b.add_lwpolyline([(-0.45, -0.30), (-0.45, 0.30), (0, 0)], close=True)
    b.add_lwpolyline([(0.45, -0.30), (0.45, 0.30), (0, 0)], close=True)

    # ── Storm ──────────────────────────────────────────────────────────────────

    b = new("CATCH_BASIN")
    b.add_lwpolyline([(-0.40, -0.40), (0.40, -0.40), (0.40, 0.40), (-0.40, 0.40)], close=True)
    b.add_circle((0, 0), radius=0.18)

    b = new("STORM_MANHOLE")
    b.add_circle((0, 0), radius=0.45)
    b.add_line((-0.45, 0), (0.45, 0))
    b.add_line((0, -0.45), (0, 0.45))

    b = new("STORM_INLET")
    b.add_lwpolyline([(-0.40, -0.25), (0.40, -0.25), (0.40, 0.25), (-0.40, 0.25)], close=True)
    for x in (-0.20, 0, 0.20):
        b.add_line((x, -0.25), (x, 0.25))

    # Oil & Grit Separator — dual-chamber rectangle
    b = new("OIL_GRIT_SEP")
    b.add_lwpolyline([(-0.45, -0.30), (0.45, -0.30), (0.45, 0.30), (-0.45, 0.30)], close=True)
    b.add_line((0, -0.30), (0, 0.30))          # centre divider
    b.add_text("OGS", dxfattribs={"height": 0.18, "insert": (-0.40, -0.14)})

    # Drywell / Soakaway — circle with radiating dashes (infiltration)
    b = new("DRYWELL")
    b.add_circle((0, 0), radius=0.40)
    # Radiating dashes to suggest seeping/infiltration
    import math as _math
    for angle_deg in range(0, 360, 45):
        a = _math.radians(angle_deg)
        x1, y1 = 0.25 * _math.cos(a), 0.25 * _math.sin(a)
        x2, y2 = 0.40 * _math.cos(a), 0.40 * _math.sin(a)
        b.add_line((x1, y1), (x2, y2))
    b.add_text("DW", dxfattribs={"height": 0.18, "insert": (-0.14, -0.09)})

    # Underground Detention Basin / Storage Vault — vault plan view
    b = new("DETENTION_BASIN")
    b.add_lwpolyline([(-0.45, -0.32), (0.45, -0.32), (0.45, 0.32), (-0.45, 0.32)], close=True)
    b.add_lwpolyline([(-0.28, -0.18), (0.28, -0.18), (0.28, 0.18), (-0.28, 0.18)], close=True)
    b.add_text("DB", dxfattribs={"height": 0.16, "insert": (-0.13, -0.08)})

    b = new("OUTFALL")
    b.add_lwpolyline([(-0.35, 0.30), (0.20, 0), (-0.35, -0.30)], close=True)
    b.add_text("OF", dxfattribs={"height": 0.18, "insert": (-0.16, -0.38)})

    b = new("HEADWALL")
    b.add_lwpolyline([(-0.45, -0.35), (0.45, -0.35), (0.45, 0.35), (-0.45, 0.35)], close=True)
    b.add_line((-0.20, -0.35), (-0.20, 0.35))
    b.add_line(( 0.20, -0.35), ( 0.20, 0.35))


# ── Feature writers ────────────────────────────────────────────────────────────

def _add_pipe(msp, geom, asset_def, is_abandoned: bool, is_private: bool,
              fval, label_height: float, arrow_min_length: float = 0.0,
              arrow_direction: str = "off", is_custom: bool = False,
              label_text=None, text_height=None, include_abandoned: bool = False,
              arrow_size=None, on_entity=None):
    """Write pipe geometry and labels; optional arrows follow geometry direction.

    Direction must be explicitly enabled. Custom assets use ``arrow_at_end``;
    built-in assets use the length threshold. Both obey the global off setting.
    """
    base = asset_def.cad_layer

    if is_abandoned:
        line_layer = f"{base}-ABN"
    elif is_private:
        line_layer = f"{base}-PRV"
    else:
        line_layer = f"{base}-PUB"

    geom_type = QgsWkbTypes.geometryType(geom.wkbType())
    if geom_type != QgsWkbTypes.LineGeometry:
        return False, 0

    parts = geom.asMultiPolyline() if QgsWkbTypes.isMultiType(geom.wkbType()) else [geom.asPolyline()]
    first_coords = None
    bad_parts = 0
    for part in parts:
        coords = [(pt.x(), pt.y()) for pt in part]
        if (len(coords) < 2 or len(set(coords)) < 2
                or not all(math.isfinite(x) and math.isfinite(y) for x, y in coords)):
            bad_parts += 1
            continue
        entity = msp.add_lwpolyline(coords, dxfattribs={"layer": line_layer})
        if on_entity:
            on_entity(entity)
        if first_coords is None:
            first_coords = coords

        # Direction is an assumption about digitized geometry, not measured flow.
        arrows_enabled = (asset_def.arrow_at_end if is_custom else
                          arrow_min_length > 0 and _polyline_length(coords) > arrow_min_length)
        if arrow_direction in ("forward", "reverse") and arrows_enabled:
            arrow_coords = list(reversed(coords)) if arrow_direction == "reverse" else coords
            _add_flow_arrow(msp, arrow_coords, line_layer, label_height, arrow_size)

    # Preserve the original template when no per-asset settings are supplied.
    if label_text is None and asset_def.label_template:
        label_text = asset_def.label_template.format(
            diameter=fval("diameter"), material=fval("material")
        ).strip()
    if label_text and first_coords and (include_abandoned or not is_abandoned):
        _add_pipe_label(msp, first_coords, label_text, f"{base}-LBL", text_height or label_height)
    return first_coords is not None, bad_parts


def _polyline_length(coords) -> float:
    """Total length of a 2D polyline in coordinate units."""
    return sum(math.hypot(b[0] - a[0], b[1] - a[1])
               for a, b in zip(coords, coords[1:]))


def _add_flow_arrow(msp, coords, layer, label_height: float, arrow_size=None):
    """Draw an arrow along geometry order; this does not establish actual flow.

    None preserves the original size relative to global label height. Otherwise
    length is tip to base and width is the full arrowhead base width.
    """
    x2, y2 = coords[-1]
    # Repeated endpoint vertices must not suppress otherwise valid arrows.
    for x1, y1 in reversed(coords[:-1]):
        dx, dy = x2 - x1, y2 - y1
        seg_len = math.hypot(dx, dy)
        if seg_len > 0:
            break
    else:
        return
    ux, uy = dx / seg_len, dy / seg_len          # unit vector along chosen direction
    px, py = -uy, ux                             # perpendicular

    from .arrow_settings import default_arrow_size
    size = arrow_size if arrow_size is not None else default_arrow_size(label_height)
    arrow_len = size["length"]
    arrow_wid = size["width"] / 2.0  # half of full base width

    bx, by = x2 - ux * arrow_len, y2 - uy * arrow_len   # base centre
    msp.add_lwpolyline(
        [(x2, y2),
         (bx + px * arrow_wid, by + py * arrow_wid),
         (bx - px * arrow_wid, by - py * arrow_wid)],
        close=True,
        dxfattribs={"layer": layer},
    )


def _add_pipe_label(msp, coords, text, layer, height):
    """Rotated label at pipe midpoint, offset to one side of the centreline."""
    mid = len(coords) // 2
    mx  = (coords[mid][0] + coords[mid - 1][0]) / 2
    my  = (coords[mid][1] + coords[mid - 1][1]) / 2

    dx = coords[mid][0] - coords[mid - 1][0]
    dy = coords[mid][1] - coords[mid - 1][1]
    angle = math.degrees(math.atan2(dy, dx))

    if angle > 90 or angle <= -90:
        angle += 180

    length = math.hypot(dx, dy)
    if length > 0:
        ox = -dy / length * height * 0.6
        oy =  dx / length * height * 0.6
    else:
        ox = oy = 0

    # LEFT alignment — insert point is used directly; no halign=CENTER
    # (halign=CENTER requires a separate align_point attribute in DXF, which
    # defaults to 0,0 when unset and causes all labels to pile up at the origin)
    msp.add_text(
        text,
        dxfattribs={
            "layer":    layer,
            "height":   height,
            "rotation": angle,
            "insert":   (mx + ox, my + oy),
        },
    )


def _draw_custom_shape(msp, x, y, shape: str, scale: float, layer: str, rotation: float = 0.0):
    """Draw rotated inline point geometry and return its source-asset entities."""
    s = scale
    d = {"layer": layer}
    angle = math.radians(rotation)
    cosine, sine = math.cos(angle), math.sin(angle)

    def point(dx, dy):
        return (x + s * (dx * cosine - dy * sine), y + s * (dx * sine + dy * cosine))

    if shape == "circle":
        return [msp.add_circle((x, y), radius=0.45 * s, dxfattribs=d)]
    if shape == "square":
        vertices = [(-0.4, -0.4), (0.4, -0.4), (0.4, 0.4), (-0.4, 0.4)]
    elif shape == "triangle":
        vertices = [(0, 0.45), (-0.42, -0.35), (0.42, -0.35)]
    elif shape == "diamond":
        vertices = [(0, 0.45), (0.4, 0), (0, -0.45), (-0.4, 0)]
    elif shape == "cross":
        return [msp.add_line(point(-0.4, -0.4), point(0.4, 0.4), dxfattribs=d),
                msp.add_line(point(-0.4, 0.4), point(0.4, -0.4), dxfattribs=d)]
    else:
        return []
    return [msp.add_lwpolyline([point(dx, dy) for dx, dy in vertices], close=True, dxfattribs=d)]


def _add_polygon(msp, geom, asset_def, is_abandoned: bool, on_entity=None):
    """Write polygon outlines (custom area assets) to the state layer."""
    base = asset_def.cad_layer
    poly_layer = f"{base}-ABN" if is_abandoned else base

    geom_type = QgsWkbTypes.geometryType(geom.wkbType())
    if geom_type != QgsWkbTypes.PolygonGeometry:
        return False, 0

    polys = (geom.asMultiPolygon() if QgsWkbTypes.isMultiType(geom.wkbType())
             else [geom.asPolygon()])
    written = False
    bad_parts = 0
    for poly in polys:
        if not poly:
            bad_parts += 1
            continue
        for index, ring in enumerate(poly):
            coords = [(pt.x(), pt.y()) for pt in ring]
            if (len(set(coords)) < 3
                    or not all(math.isfinite(x) and math.isfinite(y) for x, y in coords)):
                bad_parts += 1
                if index == 0:
                    break  # Never write holes without a valid exterior ring.
                continue
            entity = msp.add_lwpolyline(coords, close=True,
                                        dxfattribs={"layer": poly_layer})
            if on_entity:
                on_entity(entity)
            written = True
    return written, bad_parts


def _make_point_label(asset_def, fval) -> str:
    """Build the label string for a point asset, or '' if no template."""
    if not asset_def.label_template:
        return ""
    try:
        return asset_def.label_template.format(
            assetid=fval("assetid"),
            elevation=fval("elevation"),
        ).strip()
    except KeyError:
        return ""


def _add_point_asset(msp, geom, asset_def, is_abandoned: bool,
                     sym_scale: float, label_height: float, label_text: str,
                     include_abandoned: bool = False, rotation: float = 0.0,
                     on_entity=None):
    """Insert block reference and optional label for a point asset."""
    geom_type = QgsWkbTypes.geometryType(geom.wkbType())
    if geom_type != QgsWkbTypes.PointGeometry:
        return False, "incompatible point geometry"
    has_block = bool(asset_def.symbol_name)
    shape = getattr(asset_def, "symbol_shape", "")
    if has_block and asset_def.symbol_name not in msp.doc.blocks:
        return False, "missing or unsupported point symbol"
    if not has_block and shape not in ("circle", "square", "triangle", "diamond", "cross"):
        return False, "missing or unsupported point symbol"

    pt = geom.asPoint()
    x, y = pt.x(), pt.y()
    if not math.isfinite(x) or not math.isfinite(y):
        return False, "nonfinite point geometry"

    asset_layer = f"{asset_def.cad_layer}-ABN" if is_abandoned else asset_def.cad_layer

    if has_block:
        entities = [msp.add_blockref(
            asset_def.symbol_name,
            insert=(x, y),
            dxfattribs={
                "layer":    asset_layer,
                "xscale":   sym_scale,
                "yscale":   sym_scale,
                "rotation": rotation,
            },
        )]
    else:
        entities = _draw_custom_shape(msp, x, y, asset_def.symbol_shape, sym_scale,
                                      asset_layer, rotation)
    if on_entity:
        for entity in entities:
            on_entity(entity)

    # Point labels are placed to the right of the symbol, not rotated.
    if label_text and (include_abandoned or not is_abandoned):
        msp.add_text(
            label_text,
            dxfattribs={
                "layer":  f"{asset_def.cad_layer}-LBL",
                "height": label_height,
                "insert": (x + sym_scale * 0.65, y + sym_scale * 0.15),
            },
        )
    return True, None
