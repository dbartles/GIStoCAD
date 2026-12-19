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
from typing import Dict, Any, List, Callable, Optional

import ezdxf
from ezdxf import colors as dxf_colors

from qgis.core import QgsVectorLayer, QgsWkbTypes

# ACI 8 (dark grey) is the standard colour for abandoned infrastructure
# in most municipal CAD systems and the National CAD Standard (NCS).
ABANDONED_COLOR = 8


# ── Public entry point ─────────────────────────────────────────────────────────

def export_to_dxf(config: Dict[str, Any], progress_cb: Optional[Callable] = None) -> List[str]:
    """
    Run the full GIS → DXF conversion.

    config keys:
        gpkg_path     str   path to GeoPackage
        output_path   str   path for output .dxf
        label_height  float text height in coordinate units
        dxf_units     int   ezdxf INSUNITS value (1=in, 4=mm, 6=m)
        arrow_min_length float  min pipe length (coord units) for a flow
                              direction arrow; 0 or omitted = no arrows
        assets        dict  keyed by asset key → {
                              enabled           bool
                              layer_name        str
                              field_map         dict  logical_key → column_name
                              dashed_vals       list  LIFESTATUS → private
                              abandoned_vals    list  LIFESTATUS → abandoned
                              public_owner_vals list  OWNERSHIP  → public
                            }
        custom_assets list  optional — user-defined asset type dicts (see
                              asset_config.build_custom_asset_def); their keys
                              take precedence over the built-in registry
    """
    from .asset_config import migrate_water_main_config
    config, warnings = migrate_water_main_config(config)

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
    _setup_layers(doc, config, custom_defs)
    _define_blocks(doc)

    gpkg = config["gpkg_path"]
    assets = config.get("assets", {})
    enabled = [key for key, cfg in assets.items() if cfg.get("enabled")]

    total = len(enabled)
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
        fmap = asset_cfg.get("field_map", {})
        dashed_vals       = set(asset_cfg.get("dashed_vals", []))
        abandoned_vals    = set(asset_cfg.get("abandoned_vals", []))
        public_owner_vals = set(asset_cfg.get("public_owner_vals", []))

        from .asset_config import ASSET_REGISTRY
        asset_def = custom_defs.get(key) or next(
            (a for a in ASSET_REGISTRY if a.key == key), None)
        if asset_def is None:
            warnings.append(f"{key}: not found in ASSET_REGISTRY — skipped.")
            continue

        lbl_height = config.get("label_height", 1.0)
        arrow_min_length = float(config.get("arrow_min_length", 0) or 0)
        sym_scale  = lbl_height * 2.0  # symbols rendered at 2× text cap-height

        count = 0
        for feature in vlayer.getFeatures():
            geom = feature.geometry()
            if geom is None or geom.isNull() or geom.isEmpty():
                continue

            def fval(logical_key, _fmap=fmap, _available=available_cols, _feat=feature):
                col = _fmap.get(logical_key, "")
                if col and col in _available:
                    v = _feat[col]
                    return "" if v is None else str(v)
                return ""

            lifestatus = fval("lifestatus")
            ownership  = fval("ownership")

            # Determine rendering state — abandoned beats private
            is_abandoned = lifestatus in abandoned_vals
            is_private   = (not is_abandoned) and (
                lifestatus in dashed_vals
                or (ownership and public_owner_vals and ownership not in public_owner_vals)
            )

            if asset_def.geometry_type == "line":
                _add_pipe(msp, geom, asset_def, is_abandoned, is_private,
                          fval, lbl_height, arrow_min_length)
            elif asset_def.geometry_type == "polygon":
                _add_polygon(msp, geom, asset_def, is_abandoned)
            else:
                label_text = _make_point_label(asset_def, fval)
                _add_point_asset(msp, geom, asset_def, is_abandoned,
                                 sym_scale, lbl_height, label_text)

            count += 1

        progress(f"  → {count} features written", pct)

    progress("Saving DXF file…", 97)
    doc.saveas(config["output_path"])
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


def _setup_layers(doc, config: dict, custom_defs: dict = None):
    """Create all DXF layers needed for enabled assets.

    Layer naming follows a common municipal CAD convention:
      {BASE}-PUB   active public asset   — system colour, CONTINUOUS
      {BASE}-PRV   active private asset  — system colour, DASHED
      {BASE}-ABN   abandoned asset       — ACI 8 (grey),  DASHED
      {BASE}-LBL   labels                — ACI 7 (white/black)
    """
    from .asset_config import ASSET_REGISTRY

    assets = config.get("assets", {})
    created = set()

    def add_layer(name, color, linetype="CONTINUOUS"):
        if name not in created:
            doc.layers.add(name, color=color, linetype=linetype)
            created.add(name)

    defs = list(ASSET_REGISTRY)
    if custom_defs:
        defs.extend(custom_defs.values())
    for asset_def in defs:
        if not assets.get(asset_def.key, {}).get("enabled"):
            continue

        c    = asset_def.cad_color
        base = asset_def.cad_layer

        if asset_def.geometry_type == "line":
            add_layer(f"{base}-PUB", c,               "CONTINUOUS")
            add_layer(f"{base}-PRV", c,               "DASHED")
            add_layer(f"{base}-ABN", ABANDONED_COLOR, "DASHED")
            add_layer(f"{base}-LBL", 7)
        else:
            add_layer(base,          c,               "CONTINUOUS")
            add_layer(f"{base}-ABN", ABANDONED_COLOR, "CONTINUOUS")
            if asset_def.label_template:
                add_layer(f"{base}-LBL", 7)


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
              fval, label_height: float, arrow_min_length: float = 0.0):
    """Write pipe geometry and label.  Layer determined by rendering state.

    Flow-direction arrows are drawn at a part's end point, on the same
    layer as the pipe line (so they inherit its colour), when either:
      • the asset has ``arrow_at_end`` set (custom assets — always), or
      • the part is longer than ``arrow_min_length`` (built-in pipes).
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
        return

    parts = geom.asMultiPolyline() if QgsWkbTypes.isMultiType(geom.wkbType()) else [geom.asPolyline()]

    for part in parts:
        if len(part) < 2:
            continue
        coords = [(pt.x(), pt.y()) for pt in part]
        msp.add_lwpolyline(coords, dxfattribs={"layer": line_layer})

        # Flow-direction arrow at the pipe's end point
        if asset_def.arrow_at_end or (
                arrow_min_length > 0 and _polyline_length(coords) > arrow_min_length):
            _add_flow_arrow(msp, coords, line_layer, label_height)

    # Label on first part at midpoint — skip for abandoned (less visual noise)
    if asset_def.label_template and parts and not is_abandoned:
        diameter   = fval("diameter")
        material   = fval("material")
        label_text = asset_def.label_template.format(
            diameter=diameter, material=material
        ).strip()
        if label_text:
            coords = [(pt.x(), pt.y()) for pt in parts[0]]
            _add_pipe_label(msp, coords, label_text, f"{base}-LBL", label_height)


def _polyline_length(coords) -> float:
    """Total length of a 2D polyline in coordinate units."""
    return sum(math.hypot(b[0] - a[0], b[1] - a[1])
               for a, b in zip(coords, coords[1:]))


def _add_flow_arrow(msp, coords, layer, label_height: float):
    """Draw a small solid arrowhead at the END of the pipe, pointing along
    the flow direction (last segment).  Sized relative to label height so
    it scales with the map the same way labels and symbols do."""
    (x1, y1), (x2, y2) = coords[-2], coords[-1]
    dx, dy = x2 - x1, y2 - y1
    seg_len = math.hypot(dx, dy)
    if seg_len == 0:
        return
    ux, uy = dx / seg_len, dy / seg_len          # unit vector along flow
    px, py = -uy, ux                             # perpendicular

    arrow_len = label_height * 1.5               # tip-to-base length
    arrow_wid = label_height * 0.6               # base half-width ×2 total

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


def _draw_custom_shape(msp, x, y, shape: str, scale: float, layer: str):
    """Draw a simple point symbol inline for custom assets.
    Base geometry is ~1 unit across; ``scale`` matches the block-insert
    scale used for built-in symbols (2× label height)."""
    s = scale
    d = {"layer": layer}
    if shape == "circle":
        msp.add_circle((x, y), radius=0.45 * s, dxfattribs=d)
    elif shape == "square":
        msp.add_lwpolyline(
            [(x - 0.4 * s, y - 0.4 * s), (x + 0.4 * s, y - 0.4 * s),
             (x + 0.4 * s, y + 0.4 * s), (x - 0.4 * s, y + 0.4 * s)],
            close=True, dxfattribs=d)
    elif shape == "triangle":
        msp.add_lwpolyline(
            [(x, y + 0.45 * s), (x - 0.42 * s, y - 0.35 * s),
             (x + 0.42 * s, y - 0.35 * s)],
            close=True, dxfattribs=d)
    elif shape == "diamond":
        msp.add_lwpolyline(
            [(x, y + 0.45 * s), (x + 0.4 * s, y),
             (x, y - 0.45 * s), (x - 0.4 * s, y)],
            close=True, dxfattribs=d)
    elif shape == "cross":
        msp.add_line((x - 0.4 * s, y - 0.4 * s), (x + 0.4 * s, y + 0.4 * s), dxfattribs=d)
        msp.add_line((x - 0.4 * s, y + 0.4 * s), (x + 0.4 * s, y - 0.4 * s), dxfattribs=d)


def _add_polygon(msp, geom, asset_def, is_abandoned: bool):
    """Write polygon outlines (custom area assets) to the state layer."""
    base = asset_def.cad_layer
    poly_layer = f"{base}-ABN" if is_abandoned else base

    geom_type = QgsWkbTypes.geometryType(geom.wkbType())
    if geom_type != QgsWkbTypes.PolygonGeometry:
        return

    polys = (geom.asMultiPolygon() if QgsWkbTypes.isMultiType(geom.wkbType())
             else [geom.asPolygon()])
    for poly in polys:
        for ring in poly:
            coords = [(pt.x(), pt.y()) for pt in ring]
            if len(coords) >= 3:
                msp.add_lwpolyline(coords, close=True,
                                   dxfattribs={"layer": poly_layer})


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
                     sym_scale: float, label_height: float, label_text: str):
    """Insert block reference and optional label for a point asset."""
    geom_type = QgsWkbTypes.geometryType(geom.wkbType())
    if geom_type != QgsWkbTypes.PointGeometry:
        return
    has_block = bool(asset_def.symbol_name)
    has_shape = bool(getattr(asset_def, "symbol_shape", ""))
    if not has_block and not has_shape:
        return

    pt = geom.asPoint()
    x, y = pt.x(), pt.y()

    asset_layer = f"{asset_def.cad_layer}-ABN" if is_abandoned else asset_def.cad_layer

    if has_block:
        msp.add_blockref(
            asset_def.symbol_name,
            insert=(x, y),
            dxfattribs={
                "layer":  asset_layer,
                "xscale": sym_scale,
                "yscale": sym_scale,
            },
        )
    else:
        _draw_custom_shape(msp, x, y, asset_def.symbol_shape, sym_scale, asset_layer)

    # Asset ID label — placed to the right of the symbol, not rotated
    if label_text and asset_def.label_template and not is_abandoned:
        msp.add_text(
            label_text,
            dxfattribs={
                "layer":  f"{asset_def.cad_layer}-LBL",
                "height": label_height,
                "insert": (x + sym_scale * 0.65, y + sym_scale * 0.15),
            },
        )
