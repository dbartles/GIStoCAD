"""
asset_config.py — Expandable Asset Type Registry
=================================================
To add a new asset type, append a new AssetTypeDef to ASSET_REGISTRY.
No other files need to be changed — the UI and exporter discover all types
from this registry automatically.

Geometry types:  "line"  or  "point"
Systems:         "water" | "sanitary" | "storm"
DXF colors use the AutoCAD Color Index (ACI):
    1=Red  2=Yellow  3=Green  4=Cyan  5=Blue  6=Magenta  7=White  8=DarkGrey  30=Orange
"""

import re
from dataclasses import dataclass, field
from typing import List, Optional


# ── Field definition ───────────────────────────────────────────────────────────

@dataclass
class FieldDef:
    """Describes one logical field that an asset type uses."""
    key: str               # Internal key, e.g. "diameter"
    display_name: str      # Shown in the UI, e.g. "Diameter"
    required: bool = False
    default_col: str = ""  # Suggested column name in the GIS data
    description: str = ""  # Tooltip / help text


# ── Asset type definition ──────────────────────────────────────────────────────

@dataclass
class AssetTypeDef:
    """
    Defines one utility asset type (e.g. Water Main, Fire Hydrant).
    Add entries to ASSET_REGISTRY to register new types.
    """
    key: str                              # Unique identifier, e.g. "water_main"
    display_name: str                     # Shown in UI, e.g. "Water Main"
    system: str                           # "water" | "sanitary" | "storm"
    geometry_type: str                    # "line" | "point"
    cad_layer: str                        # Base DXF layer name, e.g. "WM-PIPE"
    cad_color: int                        # ACI color for active public layer
    symbol_name: Optional[str]            # DXF block name for points; None for lines
    fields: List[FieldDef]                # Field definitions for field-mapping UI
    label_template: Optional[str]         # Python .format() template, e.g. "{diameter} {material}"
    dashed_status_values: List[str]       # LIFESTATUS values → private/dashed rendering
    abandoned_status_values: List[str]    # LIFESTATUS values → abandoned/grey rendering
    # ── Custom-asset options (defaults preserve built-in behaviour) ─────────
    symbol_shape: str = ""                # point: "circle"|"square"|"triangle"|"diamond"|"cross"
                                          #        empty → use symbol_name block instead
    arrow_at_end: bool = False            # line: draw flow arrow at end regardless of length


# ── Helpers ────────────────────────────────────────────────────────────────────

def get_systems():
    seen = []
    for a in ASSET_REGISTRY:
        if a.system not in seen:
            seen.append(a.system)
    return seen


def get_assets_for_system(system: str) -> List[AssetTypeDef]:
    return [a for a in ASSET_REGISTRY if a.system == system]


def migrate_water_main_config(config: dict):
    """Consolidate legacy built-in water mains without losing enabled layers."""
    assets = dict(config.get("assets", {}))
    custom_assets = list(config.get("custom_assets", []))
    custom_keys = {d.get("key") for d in custom_assets}
    notices = []
    # Existing setups may already use this name for a custom asset.
    if "storm_forcemain" in custom_keys:
        taken = {a.key for a in ASSET_REGISTRY} | custom_keys | set(assets)
        new_key = make_asset_key("storm_forcemain", taken)
        custom_assets = [{**d, "key": new_key} if d.get("key") == "storm_forcemain"
                         else d for d in custom_assets]
        if "storm_forcemain" in assets:
            assets[new_key] = assets.pop("storm_forcemain")
        custom_keys.remove("storm_forcemain")
        custom_keys.add(new_key)
        notices.append(f"Existing custom storm_forcemain was retained as {new_key}.")

    legacy_keys = [key for key in ("water_transmission", "water_forcemain")
                   if key in assets and key not in custom_keys]
    enabled = [key for key in ["water_main"] + legacy_keys
               if assets.get(key, {}).get("enabled")]
    if len(enabled) > 1 and any(key in enabled for key in legacy_keys):
        raise ValueError(
            "This setup enables multiple water main types ({}). The consolidated "
            "Water Main can select only one layer. Make a copy of the setup JSON "
            "and set enabled to false for all but one of these types, then load "
            "the copy. Repeat for separate exports, or combine the source layers "
            "in the GeoPackage and select the combined layer."
            .format(", ".join(enabled))
        )

    if enabled and enabled[0] in legacy_keys:
        old_key = enabled[0]
        assets["water_main"] = assets[old_key]
        notices.append(
            f"{old_key} was loaded as Water Main; its DXF layer is now WM-PIPE."
        )
    for key in legacy_keys:
        del assets[key]
    return {**config, "assets": assets, "custom_assets": custom_assets}, notices


# ── Custom asset helpers ────────────────────────────────────────────────

def make_asset_key(name: str, taken: set) -> str:
    """Slugify a display name into a unique asset key that never collides
    with built-in registry keys or existing custom keys."""
    slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "custom"
    if slug[0].isdigit():
        slug = "c_" + slug
    key, n = slug, 2
    while key in taken:
        key = f"{slug}_{n}"
        n += 1
    return key


def build_custom_asset_def(d: dict) -> AssetTypeDef:
    """Rebuild an AssetTypeDef from a serialisable custom-asset dict
    (as stored in .gis2cad.json setup files)."""
    fields = d.get("fields", [])
    geom = d.get("geometry_type", "point")
    label_template = None
    if "assetid" in fields and geom == "point":
        label_template = "{assetid}"
    return AssetTypeDef(
        key=d["key"],
        display_name=d.get("display_name") or d["key"].replace("_", " ").title(),
        system=d.get("system", "other"),
        geometry_type=geom,
        cad_layer=d.get("cad_layer", ""),
        cad_color=int(d.get("cad_color", 7)),
        symbol_name=None,
        fields=[FieldDef(k, k.replace("_", " ").title()) for k in fields],
        label_template=label_template,
        dashed_status_values=list(d.get("dashed_vals", DEFAULT_DASHED_VALUES)),
        abandoned_status_values=list(d.get("abandoned_vals", DEFAULT_ABANDONED_VALUES)),
        symbol_shape=d.get("symbol_shape", "") if geom == "point" else "",
        arrow_at_end=bool(d.get("arrow_at_end", False)) if geom == "line" else False,
    )


# ── Default status/ownership value lists ──────────────────────────────────────

# LIFESTATUS values that render as dashed (private, but still active)
DEFAULT_DASHED_VALUES = ["Private", "PRIVATE"]

# LIFESTATUS values that render abandoned (grey, dashed) — takes priority over dashed
DEFAULT_ABANDONED_VALUES = ["Abandoned", "ABANDONED", "Retired", "RETIRED", "Decommissioned", "DECOMMISSIONED"]

# OWNERSHIP values that mean the asset is publicly owned
DEFAULT_PUBLIC_OWNERSHIP_VALUES = ["Public", "PUBLIC", "City", "CITY", "Municipal", "MUNICIPAL"]


# ── Shared field lists ─────────────────────────────────────────────────────────

_COMMON_FIELDS = [
    FieldDef("lifestatus", "Life Status",  default_col="LIFESTATUS",
             description="Active/Private/Abandoned — controls line style and colour"),
    FieldDef("ownership",  "Ownership",    default_col="OWNERSHIP",
             description="Non-public values render as dashed line (overrides Life Status private rule)"),
    FieldDef("assetid",    "Asset ID",     default_col="ASSETID"),
    FieldDef("elevation",  "Elevation",    default_col="ELEVATION"),
]

_PIPE_FIELDS = [
    FieldDef("diameter", "Diameter", required=True, default_col="DIAMETER",
             description="Pipe diameter — used in pipe label"),
    FieldDef("material", "Material", required=True, default_col="MATERIAL",
             description="Pipe material (PVC, DI, CONC…) — used in pipe label"),
] + _COMMON_FIELDS

_MANHOLE_FIELDS = _COMMON_FIELDS + [
    FieldDef("rim_elev", "Rim Elevation", default_col="RIM_ELEV"),
    FieldDef("depth",    "Depth",         default_col="DEPTH"),
]


# ── Asset Registry ─────────────────────────────────────────────────────────────

ASSET_REGISTRY: List[AssetTypeDef] = [

    # ═══════════════════════════════════════════════════════════════════════════
    # WATER SYSTEM
    # ═══════════════════════════════════════════════════════════════════════════

    AssetTypeDef(
        key="water_main",
        display_name="Water Main",
        system="water", geometry_type="line",
        cad_layer="WM-PIPE", cad_color=4,
        symbol_name=None, fields=_PIPE_FIELDS,
        label_template="{diameter} {material}",
        dashed_status_values=DEFAULT_DASHED_VALUES,
        abandoned_status_values=DEFAULT_ABANDONED_VALUES,
    ),
    AssetTypeDef(
        key="water_service",
        display_name="Water Service Connection",
        system="water", geometry_type="line",
        cad_layer="WM-SERV", cad_color=4,
        symbol_name=None, fields=_PIPE_FIELDS,
        label_template="{diameter} {material}",
        dashed_status_values=DEFAULT_DASHED_VALUES,
        abandoned_status_values=DEFAULT_ABANDONED_VALUES,
    ),
    AssetTypeDef(
        key="hydrant",
        display_name="Fire Hydrant",
        system="water", geometry_type="point",
        cad_layer="WM-HYDT", cad_color=1,
        symbol_name="HYDRANT", fields=_COMMON_FIELDS,
        label_template="{assetid}",
        dashed_status_values=[],
        abandoned_status_values=DEFAULT_ABANDONED_VALUES,
    ),
    AssetTypeDef(
        key="water_valve",
        display_name="Water Valve",
        system="water", geometry_type="point",
        cad_layer="WM-VALV", cad_color=4,
        symbol_name="WATER_VALVE", fields=_COMMON_FIELDS,
        label_template=None,
        dashed_status_values=[],
        abandoned_status_values=DEFAULT_ABANDONED_VALUES,
    ),
    AssetTypeDef(
        key="pressure_relief_valve",
        display_name="Pressure Relief Valve (PRV)",
        system="water", geometry_type="point",
        cad_layer="WM-PRV", cad_color=6,
        symbol_name="PRV", fields=_COMMON_FIELDS,
        label_template=None,
        dashed_status_values=[],
        abandoned_status_values=DEFAULT_ABANDONED_VALUES,
    ),
    AssetTypeDef(
        key="air_release_valve",
        display_name="Air Release / Vacuum Valve",
        system="water", geometry_type="point",
        cad_layer="WM-ARV", cad_color=4,
        symbol_name="AIR_VALVE", fields=_COMMON_FIELDS,
        label_template=None,
        dashed_status_values=[],
        abandoned_status_values=DEFAULT_ABANDONED_VALUES,
    ),
    AssetTypeDef(
        key="water_meter",
        display_name="Water Meter",
        system="water", geometry_type="point",
        cad_layer="WM-METR", cad_color=4,
        symbol_name="WATER_METER", fields=_COMMON_FIELDS,
        label_template=None,
        dashed_status_values=[],
        abandoned_status_values=DEFAULT_ABANDONED_VALUES,
    ),
    AssetTypeDef(
        key="water_pump_station",
        display_name="Water Pump / Booster Station",
        system="water", geometry_type="point",
        cad_layer="WM-PUMP", cad_color=4,
        symbol_name="PUMP_STATION", fields=_COMMON_FIELDS,
        label_template=None,
        dashed_status_values=[],
        abandoned_status_values=DEFAULT_ABANDONED_VALUES,
    ),
    AssetTypeDef(
        key="backflow_preventer",
        display_name="Backflow Preventer",
        system="water", geometry_type="point",
        cad_layer="WM-BFP", cad_color=4,
        symbol_name="BACKFLOW_PREVENTER", fields=_COMMON_FIELDS,
        label_template=None,
        dashed_status_values=[],
        abandoned_status_values=DEFAULT_ABANDONED_VALUES,
    ),
    AssetTypeDef(
        key="washout",
        display_name="Washout / Flush Connection",
        system="water", geometry_type="point",
        cad_layer="WM-WASH", cad_color=4,
        symbol_name="WASHOUT", fields=_COMMON_FIELDS,
        label_template=None,
        dashed_status_values=[],
        abandoned_status_values=DEFAULT_ABANDONED_VALUES,
    ),
    AssetTypeDef(
        key="water_storage",
        display_name="Water Storage Tank / Reservoir",
        system="water", geometry_type="point",
        cad_layer="WM-TANK", cad_color=4,
        symbol_name="STORAGE_TANK", fields=_COMMON_FIELDS,
        label_template=None,
        dashed_status_values=[],
        abandoned_status_values=DEFAULT_ABANDONED_VALUES,
    ),

    # ═══════════════════════════════════════════════════════════════════════════
    # SANITARY SEWER SYSTEM
    # ═══════════════════════════════════════════════════════════════════════════

    AssetTypeDef(
        key="sanitary_main",
        display_name="Sanitary Sewer Main",
        system="sanitary", geometry_type="line",
        cad_layer="SS-PIPE", cad_color=2,
        symbol_name=None, fields=_PIPE_FIELDS,
        label_template="{diameter} {material}",
        dashed_status_values=DEFAULT_DASHED_VALUES,
        abandoned_status_values=DEFAULT_ABANDONED_VALUES,
    ),
    AssetTypeDef(
        key="sanitary_service",
        display_name="Sanitary Service Lateral",
        system="sanitary", geometry_type="line",
        cad_layer="SS-SERV", cad_color=2,
        symbol_name=None, fields=_PIPE_FIELDS,
        label_template="{diameter} {material}",
        dashed_status_values=DEFAULT_DASHED_VALUES,
        abandoned_status_values=DEFAULT_ABANDONED_VALUES,
    ),
    AssetTypeDef(
        key="sanitary_forcemain",
        display_name="Sanitary Forcemain",
        system="sanitary", geometry_type="line",
        cad_layer="SS-FORCE", cad_color=30,
        symbol_name=None, fields=_PIPE_FIELDS,
        label_template="{diameter} {material}",
        dashed_status_values=DEFAULT_DASHED_VALUES,
        abandoned_status_values=DEFAULT_ABANDONED_VALUES,
    ),
    AssetTypeDef(
        key="sewer_manhole",
        display_name="Sewer Manhole",
        system="sanitary", geometry_type="point",
        cad_layer="SS-MNHL", cad_color=2,
        symbol_name="MANHOLE", fields=_MANHOLE_FIELDS,
        label_template="{assetid}",
        dashed_status_values=[],
        abandoned_status_values=DEFAULT_ABANDONED_VALUES,
    ),
    AssetTypeDef(
        key="sanitary_valve",
        display_name="Sanitary Valve",
        system="sanitary", geometry_type="point",
        cad_layer="SS-VALV", cad_color=2,
        symbol_name="SEWER_VALVE", fields=_COMMON_FIELDS,
        label_template=None,
        dashed_status_values=[],
        abandoned_status_values=DEFAULT_ABANDONED_VALUES,
    ),
    AssetTypeDef(
        key="lift_station",
        display_name="Sewer Lift Station",
        system="sanitary", geometry_type="point",
        cad_layer="SS-LIFT", cad_color=2,
        symbol_name="LIFT_STATION", fields=_COMMON_FIELDS,
        label_template=None,
        dashed_status_values=[],
        abandoned_status_values=DEFAULT_ABANDONED_VALUES,
    ),
    AssetTypeDef(
        key="cleanout",
        display_name="Sewer Cleanout",
        system="sanitary", geometry_type="point",
        cad_layer="SS-CLNT", cad_color=2,
        symbol_name="CLEANOUT", fields=_COMMON_FIELDS,
        label_template=None,
        dashed_status_values=[],
        abandoned_status_values=DEFAULT_ABANDONED_VALUES,
    ),

    # ═══════════════════════════════════════════════════════════════════════════
    # STORM SEWER SYSTEM
    # ═══════════════════════════════════════════════════════════════════════════

    AssetTypeDef(
        key="storm_main",
        display_name="Storm Sewer Main",
        system="storm", geometry_type="line",
        cad_layer="SW-PIPE", cad_color=3,
        symbol_name=None, fields=_PIPE_FIELDS,
        label_template="{diameter} {material}",
        dashed_status_values=DEFAULT_DASHED_VALUES,
        abandoned_status_values=DEFAULT_ABANDONED_VALUES,
    ),
    AssetTypeDef(
        key="storm_forcemain",
        display_name="Storm Sewer Forcemain",
        system="storm", geometry_type="line",
        cad_layer="SW-FORCE", cad_color=3,
        symbol_name=None, fields=_PIPE_FIELDS,
        label_template="{diameter} {material}",
        dashed_status_values=DEFAULT_DASHED_VALUES,
        abandoned_status_values=DEFAULT_ABANDONED_VALUES,
    ),
    AssetTypeDef(
        key="storm_service",
        display_name="Storm Service Lateral",
        system="storm", geometry_type="line",
        cad_layer="SW-SERV", cad_color=3,
        symbol_name=None, fields=_PIPE_FIELDS,
        label_template="{diameter} {material}",
        dashed_status_values=DEFAULT_DASHED_VALUES,
        abandoned_status_values=DEFAULT_ABANDONED_VALUES,
    ),
    AssetTypeDef(
        key="culvert",
        display_name="Culvert",
        system="storm", geometry_type="line",
        cad_layer="SW-CULV", cad_color=3,
        symbol_name=None, fields=_PIPE_FIELDS,
        label_template="{diameter} {material}",
        dashed_status_values=[],
        abandoned_status_values=DEFAULT_ABANDONED_VALUES,
    ),
    AssetTypeDef(
        key="catch_basin",
        display_name="Catch Basin",
        system="storm", geometry_type="point",
        cad_layer="SW-CBSN", cad_color=3,
        symbol_name="CATCH_BASIN", fields=_COMMON_FIELDS,
        label_template=None,
        dashed_status_values=[],
        abandoned_status_values=DEFAULT_ABANDONED_VALUES,
    ),
    AssetTypeDef(
        key="storm_manhole",
        display_name="Storm Manhole",
        system="storm", geometry_type="point",
        cad_layer="SW-MNHL", cad_color=3,
        symbol_name="STORM_MANHOLE", fields=_MANHOLE_FIELDS,
        label_template="{assetid}",
        dashed_status_values=[],
        abandoned_status_values=DEFAULT_ABANDONED_VALUES,
    ),
    AssetTypeDef(
        key="storm_inlet",
        display_name="Storm Inlet",
        system="storm", geometry_type="point",
        cad_layer="SW-INLT", cad_color=3,
        symbol_name="STORM_INLET", fields=_COMMON_FIELDS,
        label_template=None,
        dashed_status_values=[],
        abandoned_status_values=DEFAULT_ABANDONED_VALUES,
    ),
    AssetTypeDef(
        key="oil_grit_separator",
        display_name="Oil & Grit Separator",
        system="storm", geometry_type="point",
        cad_layer="SW-OGS", cad_color=3,
        symbol_name="OIL_GRIT_SEP", fields=_COMMON_FIELDS,
        label_template="{assetid}",
        dashed_status_values=[],
        abandoned_status_values=DEFAULT_ABANDONED_VALUES,
    ),
    AssetTypeDef(
        key="drywell",
        display_name="Drywell / Soakaway",
        system="storm", geometry_type="point",
        cad_layer="SW-DRYW", cad_color=3,
        symbol_name="DRYWELL", fields=_COMMON_FIELDS,
        label_template="{assetid}",
        dashed_status_values=[],
        abandoned_status_values=DEFAULT_ABANDONED_VALUES,
    ),
    AssetTypeDef(
        key="detention_basin",
        display_name="Underground Detention Basin / Storage Vault",
        system="storm", geometry_type="point",
        cad_layer="SW-BASIN", cad_color=3,
        symbol_name="DETENTION_BASIN", fields=_MANHOLE_FIELDS,
        label_template="{assetid}",
        dashed_status_values=[],
        abandoned_status_values=DEFAULT_ABANDONED_VALUES,
    ),
    AssetTypeDef(
        key="outfall",
        display_name="Outfall",
        system="storm", geometry_type="point",
        cad_layer="SW-OUTF", cad_color=3,
        symbol_name="OUTFALL", fields=_COMMON_FIELDS,
        label_template=None,
        dashed_status_values=[],
        abandoned_status_values=DEFAULT_ABANDONED_VALUES,
    ),
    AssetTypeDef(
        key="headwall",
        display_name="Headwall",
        system="storm", geometry_type="point",
        cad_layer="SW-HDWL", cad_color=3,
        symbol_name="HEADWALL", fields=_COMMON_FIELDS,
        label_template=None,
        dashed_status_values=[],
        abandoned_status_values=DEFAULT_ABANDONED_VALUES,
    ),
]
