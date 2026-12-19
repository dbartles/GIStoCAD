# GIS to CAD Exporter — QGIS Plugin

A QGIS plugin that converts municipal utility infrastructure from a **GeoPackage** into a structured **AutoCAD DXF** file, without requiring FME, ArcGIS, or any paid conversion tools.

Designed for GIS professionals at municipalities who need to produce utility drawings for construction contractors and engineering consultants.

> **Prompt-engineered by Devin Bartley** using [Claude](https://claude.ai) (Anthropic).
> Licensed under the [MIT License](LICENSE) — free to use, modify, and distribute.

---

## What It Does

The plugin reads GIS data from a GeoPackage and writes a DXF file with:

- **Separate named layers** per utility system and asset type, following common municipal CAD layer conventions (`WM-PIPE-PUB`, `SS-MNHL`, `SW-CBSN-ABN`, etc.)
- **Three rendering states** per asset:
  - Active public → solid line in system colour
  - Active private → dashed line in system colour
  - Abandoned / retired → dashed line in grey (ACI 8), following NCS/municipal CAD standards
- **Pipe labels** showing diameter and material, rotated along the pipe centreline and offset to one side
- **Flow-direction arrows** at the end of pipes longer than a configurable threshold (default 15 m)
- **Custom asset types** — create your own named asset (point, line or polygon), map its attributes, set its symbology, and save it with your setup file
- **Asset ID labels** for select point features (hydrants, manholes, oil & grit separators, drywells)
- **Point symbols** drawn as reusable DXF blocks (hydrants, valves, manholes, catch basins, etc.)
- **Per-asset field mapping** — map any GIS column to its logical role in the export
- **Save / load configuration** — store your full setup as a `.gis2cad.json` file and reload it for future exports without re-mapping every field

---

## Supported Asset Types

### Water System

| Asset | CAD Layer | Symbol |
|---|---|---|
| Water Main (including transmission mains) | `WM-PIPE` | Line |
| Water Service Connection | `WM-SERV` | Line |
| Fire Hydrant | `WM-HYDT` | Block + Asset ID label |
| Water Valve | `WM-VALV` | Block |
| Pressure Relief Valve (PRV) | `WM-PRV` | Block |
| Air Release / Vacuum Valve | `WM-ARV` | Block |
| Water Meter | `WM-METR` | Block |
| Water Pump / Booster Station | `WM-PUMP` | Block |
| Water Storage Tank / Reservoir | `WM-TANK` | Block |
| Backflow Preventer | `WM-BFP` | Block |
| Washout / Flush Connection | `WM-WASH` | Block |

### Sanitary Sewer System

| Asset | CAD Layer | Symbol |
|---|---|---|
| Sanitary Sewer Main | `SS-PIPE` | Line |
| Sanitary Service Lateral | `SS-SERV` | Line |
| Sanitary Forcemain | `SS-FORCE` | Line |
| Sewer Manhole | `SS-MNHL` | Block + Asset ID label |
| Sanitary Valve | `SS-VALV` | Block |
| Sewer Lift Station | `SS-LIFT` | Block |
| Sewer Cleanout | `SS-CLNT` | Block |

### Storm Sewer System

| Asset | CAD Layer | Symbol |
|---|---|---|
| Storm Sewer Main | `SW-PIPE` | Line |
| Storm Sewer Forcemain | `SW-FORCE` | Line |
| Storm Service Lateral | `SW-SERV` | Line |
| Culvert | `SW-CULV` | Line |
| Catch Basin | `SW-CBSN` | Block |
| Storm Manhole | `SW-MNHL` | Block + Asset ID label |
| Storm Inlet | `SW-INLT` | Block |
| Oil & Grit Separator | `SW-OGS` | Block + Asset ID label |
| Drywell / Soakaway | `SW-DRYW` | Block + Asset ID label |
| Underground Detention Basin / Storage Vault | `SW-BASIN` | Block + Asset ID label |
| Outfall | `SW-OUTF` | Block |
| Headwall | `SW-HDWL` | Block |

---

## Feature Status

| Feature | Status |
|---|---|
| GeoPackage layer reading | ✅ Complete |
| DXF export (R2010 format) | ✅ Complete |
| Per-utility layer naming | ✅ Complete |
| Public / private / abandoned rendering states | ✅ Complete |
| Ownership field driving dashed-line logic | ✅ Complete |
| Pipe labels (diameter + material, rotated) | ✅ Complete |
| Flow-direction arrows on long pipes (> threshold) | ✅ Complete |
| Point asset block symbols | ✅ Complete |
| Asset ID labels on select point types | ✅ Complete |
| Per-asset field mapping UI | ✅ Complete |
| Save / load configuration (.gis2cad.json) | ✅ Complete |
| Background thread export with progress bar | ✅ Complete |
| Expandable asset type registry | ✅ Complete |
| Symbol rotation field (valves, catch basins) | 🔧 In Progress |
| ArcGIS annotation feature class → DXF text | 🔧 In Progress |
| GIS attributes written to DXF entity XDATA | 🔧 In Progress |
| Custom CAD layer name overrides per asset | 📋 Planned |
| Polygon geometry support (ponds, basins) | 📋 Planned |
| Icon for QGIS toolbar | 📋 Planned |
| QGIS Plugin Manager distribution | 📋 Planned |

---

## Requirements

| Requirement | Version |
|---|---|
| QGIS | 3.16 or later |
| Python | 3.9 or later (bundled with QGIS) |
| ezdxf | 0.17 or later |
| Input format | GeoPackage (`.gpkg`) |

The plugin is tested on **Linux** (Debian/Ubuntu with system QGIS). It should work on Windows and macOS — report any platform-specific issues.

---

## Installation

### Step 1 — Install the `ezdxf` dependency

The plugin requires the `ezdxf` Python package. Install it **once** using the method that matches your platform.

**Linux (Debian / Ubuntu) — recommended:**
```bash
sudo apt install python3-ezdxf
```

**Linux / macOS — via pip into QGIS's Python:**
```bash
# Find the Python QGIS uses, then install into it
python3 -m pip install ezdxf
```

**Windows (OSGeo4W Shell):**
```bat
python -m pip install ezdxf
```

**Any platform — from inside QGIS Python Console** (Plugins → Python Console):
```python
import subprocess, sys
subprocess.run([sys.executable, "-m", "pip", "install", "ezdxf"], check=True)
```

> If `ezdxf` is missing when you click the plugin, an error dialog will appear with an **"Install Now"** button that runs the above command automatically.

---

### Step 2 — Copy the plugin folder

Copy the `gis_to_cad/` folder into your QGIS user plugins directory:

| Platform | Path |
|---|---|
| **Linux** | `~/.local/share/QGIS/QGIS3/profiles/default/python/plugins/` |
| **Windows** | `%APPDATA%\QGIS\QGIS3\profiles\default\python\plugins\` |
| **macOS** | `~/Library/Application Support/QGIS/QGIS3/profiles/default/python/plugins/` |

The result should look like:
```
plugins/
└── gis_to_cad/
    ├── __init__.py
    ├── metadata.txt
    ├── gis_to_cad_plugin.py
    ├── main_dialog.py
    ├── field_mapping_dialog.py
    ├── asset_config.py
    └── dxf_exporter.py
```

---

### Step 3 — Enable the plugin in QGIS

1. Start QGIS
2. Go to **Plugins → Manage and Install Plugins…**
3. Click the **Installed** tab
4. Find **GIS to CAD Exporter** and tick the checkbox to enable it

A new menu item **GIS to CAD → Export Utilities to CAD…** will appear, along with a toolbar button.

---

## Usage

### Basic workflow

1. **Prepare your GeoPackage** — export your utility layers from ArcGIS, PostGIS, or any GIS system to a `.gpkg` file. Each asset type should be a separate layer.

2. **Open the plugin** — click **GIS to CAD → Export Utilities to CAD…**

3. **Select your GeoPackage** — use the Browse button. The layer dropdowns populate automatically.

4. **Enable and configure each asset type:**
   - Check the box to include an asset type in the export
   - Choose the GeoPackage layer for that asset from the dropdown
   - Click **Map Fields…** to map GIS column names to their roles (diameter, material, life status, ownership, asset ID, etc.)
   - In the field mapping dialog, set the symbolization rules:
     - Which LIFESTATUS values → private / dashed line
     - Which LIFESTATUS values → abandoned / grey
     - Which OWNERSHIP values → public (everything else → dashed)

5. **Set export options:**
   - Output DXF path
   - Coordinate units (metres, feet, mm) — must match your GeoPackage CRS
   - Label height in coordinate units (e.g. `2.0` metres for a 1:1000 map gives 2 mm labels at plot scale)
   - Flow arrow minimum pipe length (default `15.0`; pipes longer than this get a direction arrow at their end — set to `0` to disable)

### Custom asset types

Every system tab has a **"+ Add Custom Asset…"** button at the top. It opens a dialog where you can:

- Name the asset anything (e.g. *Gas Service Valve*, *Trench Marker*) and choose which system tab it lives on
- Pick its geometry type: **point**, **line**, or **polygon**
- Point it at the GIS source layer and map attribute roles (e.g. `assetid`, `lifestatus`, `ownership` — or your own role names) to that layer's columns
- Set the symbology:
  - CAD layer name (auto-suggested from the asset name, editable)
  - ACI colour (named picker or any value 1–255)
  - **Points:** symbol shape — circle, square, triangle, diamond or cross
  - **Lines:** optional flow-direction arrow at the end of each line, drawn on the same CAD layer as the line so it inherits the chosen colour

Custom assets behave exactly like built-in ones afterwards: enable them, check their mapping with *Map Fields…*, and export. They are stored in your `.gis2cad.json` setup file (top-level `custom_assets` key), so a saved setup recreates them when loaded — including on another machine.

6. **Save your setup** — click **Save Setup…** to write a `.gis2cad.json` config file. Next time, use **Load Setup…** to restore everything without re-mapping fields.

   Older setups with one enabled Water Transmission Main or Water Forcemain are loaded as Water Main, and use `WM-PIPE` CAD layers. If multiple water main types were enabled, the setup cannot be loaded automatically because Water Main selects one source layer. Make copies of the setup JSON and set `enabled` to `false` for all but one water main type in each copy, then load and export each separately. Alternatively, combine the source layers in the GeoPackage and select the combined layer.

7. **Click Export to DXF** — a progress bar shows status. A success dialog appears when done.

### Opening the DXF

The output `.dxf` file can be opened directly in:
- **AutoCAD** (any version from 2010+)
- **AutoCAD LT**
- **BricsCAD**
- **LibreCAD** (free, open source)
- **AutoCAD Web** (free, browser-based, at autodesk.com)
- **DWG TrueView** (free Autodesk viewer)

### Layer naming convention

```
{SYSTEM}-{TYPE}-{STATE}

WM-PIPE-PUB    Water main, active public,  solid cyan
WM-PIPE-PRV    Water main, active private, dashed cyan
WM-PIPE-ABN    Water main, abandoned,      dashed grey
WM-PIPE-LBL    Water main labels

SS-MNHL        Sewer manhole (active)
SS-MNHL-ABN    Sewer manhole (abandoned)
SS-MNHL-LBL    Sewer manhole asset ID labels
```

---

## Adding a New Asset Type

Edit only `gis_to_cad/asset_config.py` — append a new `AssetTypeDef` entry to `ASSET_REGISTRY` at the bottom of the appropriate system section. No other files need to be changed; the UI and exporter discover all types automatically from the registry.

```python
AssetTypeDef(
    key="my_new_asset",
    display_name="My New Asset",
    system="water",           # "water" | "sanitary" | "storm"
    geometry_type="point",    # "line" | "point"
    cad_layer="WM-NEWT",
    cad_color=4,              # AutoCAD Color Index (ACI)
    symbol_name="MY_BLOCK",   # Must be defined in _define_blocks() in dxf_exporter.py
    fields=_COMMON_FIELDS,
    label_template="{assetid}",
    dashed_status_values=DEFAULT_DASHED_VALUES,
    abandoned_status_values=DEFAULT_ABANDONED_VALUES,
),
```

---

## Known Limitations

- **Input format is GeoPackage only.** If your data is in a File Geodatabase (`.gdb`), Shapefile, or PostGIS, export it to GeoPackage first using QGIS's built-in export tools.
- **2D only.** Z coordinates are read but stripped; the DXF output is flat 2D.
- **One label per pipe segment.** Multi-part geometries are labelled on the first part only.
- **Annotation feature classes** (ArcGIS text layers) are not yet converted — this feature is in progress.
- **Symbol rotation** (e.g. valve orientation from a GIS rotation field) is not yet implemented — in progress.
- **No polygon support.** Assets with polygon geometry (detention ponds, reservoir footprints) are skipped.

---

## Project Background

This tool was developed to address a common gap in municipal GIS workflows: the need to produce AutoCAD-compatible utility drawings for contractors and consultants without access to FME or other expensive conversion tools.

The plugin was **prompt-engineered by Devin Bartley** — a GIS professional — using **Claude** (Anthropic's AI assistant) as the primary development tool. The architecture, feature design, and domain requirements were specified by Devin; Claude authored the code through an iterative, conversational development process.

This project demonstrates that complex, domain-specific GIS tooling can be produced through effective human-AI collaboration without requiring traditional software development resources.

---

## Contributing

Contributions are welcome. The most useful areas for contribution are:

- Symbol rotation field support
- Annotation feature class → DXF text conversion
- XDATA / entity properties for GIS attribute passthrough
- Additional asset type definitions in `asset_config.py`
- Windows and macOS testing and documentation
- An `icon.png` for the QGIS toolbar button

Please open an issue before submitting a pull request for significant features.

---

## License

MIT License — see [LICENSE](LICENSE) for full text.

Copyright (c) 2026 Devin Bartley
