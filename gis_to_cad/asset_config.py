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


# ── Helpers ────────────────────────────────────────────────────────────────────

def get_systems():
    seen = []
    for a in ASSET_REGISTRY:
        if a.system not in seen:
            seen.append(a.system)
    return seen


def get_assets_for_system(system: str) -> List[AssetTypeDef]:
    return [a for a in ASSET_REGISTRY if a.system == system]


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
        key="water_transmission",
        display_name="Water Transmission Main",
        system="water", geometry_type="line",
        cad_layer="WM-TRAN", cad_color=4,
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
        key="water_forcemain",
        display_name="Water Forcemain",
        system="water", geometry_type="line",
        cad_layer="WM-FORCE", cad_color=5,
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
