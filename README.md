# GIS to CAD Exporter — QGIS Plugin

A QGIS plugin that converts municipal utility infrastructure from a **GeoPackage** into a structured **AutoCAD DXF** file, without requiring FME, ArcGIS, or any paid conversion tools.

Designed for GIS professionals at municipalities who need to produce utility drawings for construction contractors and engineering consultants.

> **Prompt-engineered by Devin Bartley** using pi coding agent with various OpenRouter Paretocode models as well as [Claude](https://claude.ai) (Anthropic).
> Licensed under the [MIT License](LICENSE) — free to use, modify, and distribute.

---

## What It Does

The plugin reads GIS data from a GeoPackage and writes a DXF file with:

- **Separate named layers** per utility system and asset type, following common municipal CAD layer conventions (`WM-PIPE-PUB`, `SS-MNHL`, `SW-CBSN-ABN`, etc.)
- **Configurable CAD lineweights** globally or per asset, saved with the setup file
- **Three rendering states** per asset:
  - Active public → solid line in system colour
  - Active private → dashed line in system colour
  - Abandoned / retired → dashed line in grey (ACI 8), following NCS/municipal CAD standards
- **Configurable labels** for line and point assets: choose source fields, content and text height, with settings saved in your setup file
- **Optional line-direction arrows** with configurable global and per-asset size; off by default because geometry direction does not establish flow
- **Custom asset types** — create your own named asset (point, line or polygon), map its attributes, set its symbology, and save it with your setup file
- **Asset ID labels** for select point features (hydrants, manholes, oil & grit separators, drywells)
- **Built-in point symbols** drawn as reusable DXF blocks, with optional GIS-field rotation; their current shapes are generic, not verified against a regional CAD standard
- **Opt-in GIS attribute passthrough** as DXF XDATA, plus optional CSV extraction
- **Per-asset field mapping** — map any GIS column to its logical role in the export
- **Save / load configuration** — store your full setup as a `.gis2cad.json` file, remember the last used setup, and protect unsaved changes when closing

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
| Configurable CAD layer lineweights | ✅ Complete |
| Public / private / abandoned rendering states | ✅ Complete |
| Ownership field driving dashed-line logic | ✅ Complete |
| Configurable line and point labels | ✅ Complete |
| Optional assumed line-direction arrows | ✅ Complete |
| Point asset block symbols | ✅ Complete |
| Asset ID labels on select point types | ✅ Complete |
| Per-asset field mapping UI | ✅ Complete |
| Save / load configuration (.gis2cad.json) | ✅ Complete |
| Background thread export with progress bar | ✅ Complete |
| Expandable asset type registry | ✅ Complete |
| Point-symbol rotation from GIS fields | ✅ Complete |
| ArcGIS annotation feature class → DXF text | 📋 Not implemented |
| Opt-in GIS attributes in DXF XDATA; optional CSV extraction | ✅ Complete |
| Custom CAD layer name overrides per asset | 📋 Planned |
| Custom polygon outlines | ✅ Complete; polygon labels and fills unsupported |
| Configurable built-in symbols / regional symbol libraries | 📋 Planned |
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
    ├── custom_asset_dialog.py
    ├── label_settings_dialog.py
    ├── label_settings.py
    ├── arrow_settings_dialog.py
    ├── arrow_settings.py
    ├── lineweight_dialog.py
    ├── lineweight_settings.py
    ├── interoperability.py
    ├── attribute_csv.py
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
   - Click **Map Fields…** to map GIS column names to their roles (diameter, material, life status, ownership, asset ID, etc.). For points, this also offers optional symbol rotation. For any asset, it offers opt-in GIS attribute embedding.
   - For line and point assets, click **Labels…** to use the defaults, disable labels, or customize their fields and size.
   - In the field mapping dialog, set the symbolization rules:
     - Which LIFESTATUS values → private / dashed line
     - Which LIFESTATUS values → abandoned / grey
     - Which OWNERSHIP values → public (everything else → dashed)

5. **Set export options:**
   - Output DXF path
   - Coordinate units (metres, feet, mm) — must match your GeoPackage CRS. This sets DXF unit metadata only; it does **not** reproject or rescale the coordinates.
   - Label height in coordinate units (e.g. `2.0` metres for a 1:1000 map gives 2 mm labels at plot scale)
   - Line direction arrows are **off by default**. You may choose start → end or end → start for all enabled line layers after verifying their digitized directions. These arrows do **not** establish actual flow direction.
   - Built-in arrow minimum length (default `15.0` coordinate units): when a direction is enabled, built-in line parts longer than this receive arrows. Set to `0` to disable arrows on built-in assets. Custom line assets use their own arrow checkbox instead, but also require the global direction setting.
   - **Global Arrow Size** defaults to the legacy proportions based on global label height. Choose **Custom dimensions** to set independent tip-to-base length and full base width in drawing coordinate units. For example, an arrow 2 mm long on paper at 1:1000 needs a length of 2 metres in a metre-based drawing. Use **Arrow Size…** beside a line asset to override or inherit the global size. The setting controls arrow geometry, not plotted lineweight, and is saved with your setup.
   - **Configure Lineweights…** sets global CAD layer lineweights and per-asset overrides, saved in your setup. CAD defaults are preserved unless you choose different values. The optional suggested starting point is 0.25 mm for active/private features and 0.18 mm for abandoned features and labels; it is an example, not a prescribed municipal standard.

### CAD lineweights

Lineweights specify plotted thickness in **millimetres**, regardless of the drawing's coordinate units. They are written to DXF layers; entities use BYLAYER, so pipe geometry and arrow dimensions do not change. In **Configure Lineweights…**, choose values for active public, private, abandoned and label layers. Per-asset overrides can use the global setting, a specific value or the CAD default. Private lineweights apply to line assets; active and abandoned values also apply to point symbols and polygon outlines.

CAD viewer settings and plot styles can affect the visible or printed result. In LibreCAD, turn off **Draft Mode** if lineweights are not visible, and check **File → Print Preview** at your intended scale. If enabled assets share a CAD layer but have conflicting settings, the export warns that the first lineweight was used. Set compatible values or use distinct CAD layer names.

Older setups without lineweight settings keep the previous CAD defaults. A custom lineweight changes CAD display/plot metadata; it does not embed GIS attributes or change the actual pipe width.

### Customizing labels

Choose a source layer, then click **Labels…** for a line or point asset. Select **Customize labels** to add and reorder any columns from that layer, set a separator, prefix or suffix, and preview the result from the first feature. Choose a per-asset text height in coordinate units or inherit the global height; the override does not change point symbol or arrow sizes. You can also include abandoned features or select **No labels**.

Empty field values are omitted; if all selected fields are empty, no label is written. Missing selected fields must be corrected before export. Label settings are stored per asset in the `.gis2cad.json` setup; older setups retain their original label behavior. Custom point and line assets support the same settings. Polygon labels are not yet supported.

Labels are CAD text; they do not themselves preserve GIS attributes. Use the separate opt-in XDATA setting below when attributes are needed.

### Point-symbol defaults and regional standards

The built-in hydrant, valve and other point symbols are generic shapes defined in `dxf_exporter.py`; they have **not** been verified against Alberta-wide, municipal or consultant-specific drafting standards. The custom-asset dialog offers basic shapes for newly created assets, but it does not currently replace the symbol of a built-in asset. Configurable symbol libraries and per-asset replacements are tracked in [ROADMAP.md](ROADMAP.md).

Municipal CAD standards can specify their own symbol sets. Examples to review against the authority responsible for your project:

- [City of Calgary CAD standard and downloads](https://www.calgary.ca/development/cad-standards.html), including a [standard symbols archive](https://www.calgary.ca/content/dam/www/cs/iis/documents/cad/standard-symbols.zip). The archive contains PDF symbol catalogues; its **Civil Blocks.pdf** includes hydrant and valve entries. These PDFs are visual references, not ready-to-import DXF blocks.
- [City of Red Deer Design Guidelines](https://www.reddeer.ca/media/reddeerca/city-services/engineering/publications/Design-Guidelines.pdf), which refer to Appendix A digital drawing standards for construction-drawing symbols.

These are jurisdiction-specific references, not evidence of one universal Alberta symbol set. Calgary's page notes third-party copyright in parts of its standard; verify terms and permissions before distributing any derived symbol library.

### Point-symbol rotation

For a point asset, open **Map Fields…**, check **Rotate point symbols from a GIS field**, and choose a source column containing degrees. Select the source convention: counterclockwise or clockwise, measured from east or north. Set **Unrotated symbol reference** to the direction the unrotated CAD symbol itself points, measured counterclockwise from east: east = 0°, north = 90°. For example, a north-facing symbol driven by compass bearings should use **clockwise from north** and a **90°** symbol reference. Verify the actual symbol and source convention before relying on the drawing.

Rotation applies to built-in blocks and custom point shapes. A circle or symmetric shape may look unchanged. Missing or invalid source angles leave the symbol at 0° CAD rotation and are reported in the export warnings. Labels are not rotated with point symbols. Rotation is off for older setups unless explicitly enabled.

### GIS attribute passthrough and CSV

For each asset, open **Map Fields…**, check **Embed GIS attributes in DXF (XDATA)**, and select specific source fields or **All source fields**. This is **off by default**. Chosen values, field types, source layer, feature ID and asset type are written to the source geometry's DXF entities under the `GIS_TO_CAD` application ID—not to label or arrow entities. Multipart features and polygon rings can produce multiple CAD entities with the same source identity. Source feature IDs can change when GIS datasets are rebuilt; include a stable asset ID field if needed.

XDATA is hidden application data: it does **not** automatically appear in ordinary AutoCAD or LibreCAD Properties panels. CAD applications may ignore or discard it when saving; LibreCAD XDATA round-trip preservation has not been verified. Keep the original exported DXF and extract the CSV before editing it in another application.

To inspect the data, click **Extract GIS Attributes to CSV…**, choose the original DXF, and choose a CSV output path. The extractor writes one row per field per DXF entity, including CAD handle, layer, source identity, field name and field type. `value_json` contains a JSON value; binary data is represented as base64. Spreadsheet-formula-like text in identifying columns is prefixed with an apostrophe. CAD handles may change after a drawing is edited.

For developers, XDATA under `GIS_TO_CAD` consists of group-1000 strings: the first is `GIS_TO_CAD_V1`; concatenate the remaining strings and parse them as JSON. The JSON contains `version`, `asset_type`, `source_layer`, `feature_id` and an `attributes` list of `{name, type, value}` records. Dates and times are ISO strings; binary and nonfinite floating-point values use an object with `encoding` and `value` keys.

XDATA has a limited size per entity. The exporter uses a conservative compatibility budget and fails without replacing the output if selected attributes are too large; choose fewer or shorter fields. Neither the DXF nor CSV encrypts the data—select fields carefully, especially for sensitive infrastructure. Both rotation and attribute choices are saved in `.gis2cad.json` profiles.

### Custom asset types

Every system tab has a **"+ Add Custom Asset…"** button at the top. It opens a dialog where you can:

- Name the asset anything (e.g. *Gas Service Valve*, *Trench Marker*) and choose which system tab it lives on
- Pick its geometry type: **point**, **line**, or **polygon**
- Point it at the GIS source layer and map attribute roles (e.g. `assetid`, `lifestatus`, `ownership` — or your own role names) to that layer's columns
- Set the symbology:
  - CAD layer name (auto-suggested from the asset name, editable)
  - ACI colour (named picker or any value 1–255)
  - **Points:** symbol shape — circle, square, triangle, diamond or cross
  - **Lines:** optional arrow on each line, drawn on the same CAD layer so it inherits the chosen colour. Arrows appear only if a global line-direction setting is enabled; they follow geometry and do not verify flow.

Custom assets behave exactly like built-in ones afterwards: enable them, check their mapping with *Map Fields…*, and export. They are stored in your `.gis2cad.json` setup file (top-level `custom_assets` key), so a saved setup recreates them when loaded — including on another machine.

6. **Save your setup** — click **Save Setup…** to write a `.gis2cad.json` config file. Use **Load Setup…** to choose another setup. The plugin remembers the path of the last setup successfully saved or loaded and attempts to restore it automatically the next time the export dialog is created in the same QGIS profile. On first use, save or load a setup once to enable this.

   If you close the export dialog with unsaved changes, choose **Save**, **Discard** or **Cancel**. Save opens the file picker; if saving fails or you cancel the picker, the dialog stays open. Discard restores the last saved or loaded state, or the initial defaults if no setup has been saved or loaded. Loading another setup also prompts before replacing unsaved changes.

   Only the setup file path is stored in QGIS settings; the configuration remains in the JSON file. If the remembered file is missing, the plugin starts with defaults and shows a status message. If its GeoPackage or layers are unavailable, the plugin warns and retains the saved layer names rather than deleting them.

   **QGIS shutdown and plugin disabling:** save your setup before exiting QGIS or disabling the plugin. The export dialog's prompt cannot guarantee that QGIS will cancel a host shutdown or plugin unload.

   Older setups with one enabled Water Transmission Main or Water Forcemain are loaded as Water Main, and use `WM-PIPE` CAD layers. If multiple water main types were enabled, the setup cannot be loaded automatically because Water Main selects one source layer. Make copies of the setup JSON and set `enabled` to `false` for all but one water main type in each copy, then load and export each separately. Alternatively, combine the source layers in the GeoPackage and select the combined layer.

   Older setups without an arrow direction load with arrows **off**, even if they previously drew arrows. Re-enable them only after checking the direction of every source layer. Older setups without arrow sizes retain the original proportions based on global label height. If a setup contains unit code `3`, the plugin asks whether to load it as US Survey Feet: previous versions used `3` for survey feet, but DXF defines `3` as miles. Decline to cancel if survey feet was not intended.

7. **Click Export to DXF** — a progress bar shows status. If the target DXF already exists, confirm before replacing it. The input GeoPackage cannot be used as the output, and the output filename must end in `.dxf`.

   A successful export reports any missing mapped columns, skipped features or geometry issues. Some valid features can still be exported when others are skipped; check the warnings before using the drawing. If no features can be exported, no DXF is saved. If a write fails, the existing output is retained and the error is shown; details are also logged under **GIS to CAD** in QGIS's message log. Wait for an active export to finish before closing the dialog.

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

Append a new `AssetTypeDef` entry to `ASSET_REGISTRY` in `gis_to_cad/asset_config.py`. The UI and exporter discover registered types automatically. A point asset must use a block already defined in `_define_blocks()` in `dxf_exporter.py`; a new block shape also requires a change there.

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
- **Unsupported geometry.** Curved geometries and multipart points are skipped with a warning. Null, empty, incompatible, degenerate and nonfinite geometries are also reported; other geometry validity issues may still need source-data checks. Invalid polygon topology is reported, but its outline is exported when possible.
- **One label per pipe segment.** Multi-part geometries are labelled on the first usable part only.
- **Annotation feature classes** (ArcGIS text layers) are not yet converted.
- **Rotation applies to point symbols only.** Verify the source angle convention and each symbol's unrotated reference before export.
- **Polygon limitations.** Custom polygon assets export boundary outlines and interior rings, but do not support fills, labels or a separate private rendering state. Built-in assets such as the storage vault are point symbols, not polygon types.
- **Built-in symbol customization is not yet available.** Current hydrant and valve shapes are generic; verify them against the project's applicable CAD standard.

---

## Project Background

This tool was developed to address a common gap in municipal GIS workflows: the need to produce AutoCAD-compatible utility drawings for contractors and consultants without access to FME or other expensive conversion tools.

The plugin was **prompt-engineered by Devin Bartley** — a GIS professional — using **Claude** (Anthropic's AI assistant) as the primary development tool. The architecture, feature design, and domain requirements were specified by Devin; Claude authored the code through an iterative, conversational development process.

This project demonstrates that complex, domain-specific GIS tooling can be produced through effective human-AI collaboration without requiring traditional software development resources.

---

## Contributing

Contributions are welcome. The most useful areas for contribution are:

- Configurable built-in symbol libraries and tests against permitted regional CAD examples
- Additional tests of symbol-rotation conventions and CAD interoperability
- Annotation feature class → DXF text conversion
- Additional CAD viewers and GIS XDATA inspection workflows
- Additional asset type definitions in `asset_config.py`
- Windows and macOS testing and documentation
- An `icon.png` for the QGIS toolbar button

Please open an issue before submitting a pull request for significant features.

---

## License

MIT License — see [LICENSE](LICENSE) for full text.

Copyright (c) 2026 Devin Bartley
