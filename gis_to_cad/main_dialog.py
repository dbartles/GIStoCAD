"""
main_dialog.py — Main Export Dialog
=====================================
Provides the full export UI with save/load configuration support.
"""

import os
import json

from qgis.PyQt.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QGroupBox,
    QLabel, QLineEdit, QPushButton, QCheckBox, QComboBox,
    QTabWidget, QWidget, QScrollArea, QDoubleSpinBox,
    QFileDialog, QProgressBar, QMessageBox,
    QSizePolicy, QFrame,
)
from qgis.PyQt.QtCore import Qt, QThread, pyqtSignal
from qgis.PyQt.QtGui import QFont

from .asset_config import (
    ASSET_REGISTRY, get_systems, get_assets_for_system, migrate_water_main_config,
    DEFAULT_DASHED_VALUES, DEFAULT_ABANDONED_VALUES, DEFAULT_PUBLIC_OWNERSHIP_VALUES,
)


# ── Export worker thread ───────────────────────────────────────────────────────

class ExportWorker(QThread):
    progress = pyqtSignal(str, int)
    finished = pyqtSignal(list)

    def __init__(self, config):
        super().__init__()
        self.config = config

    def run(self):
        from .dxf_exporter import export_to_dxf
        warnings = export_to_dxf(self.config, progress_cb=self.progress.emit)
        self.finished.emit(warnings)


# ── Per-asset row widget ───────────────────────────────────────────────────────

class AssetRow(QWidget):
    """One row in the asset configuration tab."""

    def __init__(self, asset_def, gpkg_layers, parent=None):
        super().__init__(parent)
        self.asset_def = asset_def

        # Per-asset state
        self._field_map        = {f.key: f.default_col for f in asset_def.fields}
        self._dashed_vals      = list(asset_def.dashed_status_values)
        self._abandoned_vals   = list(asset_def.abandoned_status_values)
        self._public_owner_vals = list(DEFAULT_PUBLIC_OWNERSHIP_VALUES)
        self._layer_columns    = []

        self._build_ui(gpkg_layers)

    def _build_ui(self, gpkg_layers):
        row = QHBoxLayout(self)
        row.setContentsMargins(4, 2, 4, 2)

        self._chk = QCheckBox()
        self._chk.setToolTip(f"Include {self.asset_def.display_name} in export")
        row.addWidget(self._chk)

        lbl = QLabel(self.asset_def.display_name)
        lbl.setFixedWidth(230)
        lbl.setToolTip(f"CAD layer base: {self.asset_def.cad_layer}")
        row.addWidget(lbl)

        self._layer_combo = QComboBox()
        self._layer_combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._layer_combo.addItem("— select layer —", "")
        for lyr in gpkg_layers:
            gtype = lyr.get("geom_label", "")
            display = f"{lyr['name']}  [{gtype}]" if gtype else lyr["name"]
            self._layer_combo.addItem(display, lyr["name"])
        self._layer_combo.currentIndexChanged.connect(self._on_layer_changed)
        row.addWidget(self._layer_combo)

        self._fields_btn = QPushButton("Map Fields…")
        self._fields_btn.setFixedWidth(100)
        self._fields_btn.setEnabled(False)
        self._fields_btn.clicked.connect(self._open_field_dialog)
        row.addWidget(self._fields_btn)

    # ── Slots ──────────────────────────────────────────────────────────────────

    def _on_layer_changed(self, _idx):
        name = self._layer_combo.currentData()
        self._fields_btn.setEnabled(bool(name))
        self._layer_columns = self._read_columns(name) if name else []

    def _read_columns(self, layer_name: str) -> list:
        from qgis.core import QgsVectorLayer
        # Walk up to MainDialog to get the gpkg path
        parent = self.parent()
        while parent and not hasattr(parent, "_gpkg_edit"):
            parent = parent.parent()
        if parent is None:
            return []
        gpkg = parent._gpkg_edit.text()
        if not gpkg or not os.path.isfile(gpkg):
            return []
        vlayer = QgsVectorLayer(f"{gpkg}|layername={layer_name}", layer_name, "ogr")
        return [f.name() for f in vlayer.fields()] if vlayer.isValid() else []

    def _open_field_dialog(self):
        from .field_mapping_dialog import FieldMappingDialog
        # Ensure columns are loaded
        if not self._layer_columns:
            self._layer_columns = self._read_columns(self.get_layer_name())

        dlg = FieldMappingDialog(
            asset_def=self.asset_def,
            columns=self._layer_columns,
            current_map=self._field_map,
            dashed_vals=self._dashed_vals,
            abandoned_vals=self._abandoned_vals,
            public_owner_vals=self._public_owner_vals,
            parent=self,
        )
        if dlg.exec_() == FieldMappingDialog.Accepted:
            self._field_map         = dlg.get_field_map()
            self._dashed_vals       = dlg.get_dashed_vals()
            self._abandoned_vals    = dlg.get_abandoned_vals()
            self._public_owner_vals = dlg.get_public_owner_vals()

    # ── Data accessors ─────────────────────────────────────────────────────────

    def is_enabled(self) -> bool:
        return self._chk.isChecked()

    def get_layer_name(self) -> str:
        return self._layer_combo.currentData() or ""

    def get_field_map(self) -> dict:
        return dict(self._field_map)

    def get_dashed_vals(self) -> list:
        return list(self._dashed_vals)

    def get_abandoned_vals(self) -> list:
        return list(self._abandoned_vals)

    def get_public_owner_vals(self) -> list:
        return list(self._public_owner_vals)

    def populate_layers(self, gpkg_layers):
        """Refresh layer dropdown (called when a GeoPackage is loaded)."""
        current = self._layer_combo.currentData()
        self._layer_combo.blockSignals(True)
        self._layer_combo.clear()
        self._layer_combo.addItem("— select layer —", "")
        for lyr in gpkg_layers:
            gtype = lyr.get("geom_label", "")
            display = f"{lyr['name']}  [{gtype}]" if gtype else lyr["name"]
            self._layer_combo.addItem(display, lyr["name"])
        # Restore previous selection if it still exists
        for i in range(self._layer_combo.count()):
            if self._layer_combo.itemData(i) == current:
                self._layer_combo.setCurrentIndex(i)
                break
        self._layer_combo.blockSignals(False)
        self._layer_columns = []  # invalidate cached columns

    def set_layer_name(self, name: str):
        """Select a specific layer by name (used during config load)."""
        for i in range(self._layer_combo.count()):
            if self._layer_combo.itemData(i) == name:
                self._layer_combo.setCurrentIndex(i)
                return

    def load_from_dict(self, d: dict):
        """Restore all state from a saved config dict for this asset."""
        self._chk.setChecked(d.get("enabled", False))
        self.set_layer_name(d.get("layer_name", ""))
        if "field_map" in d:
            self._field_map = d["field_map"]
        if "dashed_vals" in d:
            self._dashed_vals = d["dashed_vals"]
        if "abandoned_vals" in d:
            self._abandoned_vals = d["abandoned_vals"]
        if "public_owner_vals" in d:
            self._public_owner_vals = d["public_owner_vals"]

    def to_dict(self) -> dict:
        """Serialise all state to a dict for saving."""
        return {
            "enabled":          self.is_enabled(),
            "layer_name":       self.get_layer_name(),
            "field_map":        self.get_field_map(),
            "dashed_vals":      self.get_dashed_vals(),
            "abandoned_vals":   self.get_abandoned_vals(),
            "public_owner_vals": self.get_public_owner_vals(),
        }


# ── Main dialog ────────────────────────────────────────────────────────────────

class MainDialog(QDialog):

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("GIS to CAD Exporter")
        self.setMinimumWidth(720)
        self.setMinimumHeight(620)

        self._asset_rows: dict = {}
        self._custom_payloads: dict = {}   # key → serialisable custom-asset dict
        self._gpkg_layers: list = []
        self._worker = None

        self._build_ui()

    # ── UI construction ────────────────────────────────────────────────────────

    def _build_ui(self):
        main = QVBoxLayout(self)

        # ── Save / Load config bar ─────────────────────────────────────────────
        cfg_row = QHBoxLayout()
        cfg_row.addWidget(QLabel("Configuration:"))
        save_btn = QPushButton("Save Setup…")
        save_btn.setToolTip("Save current field mappings and settings to a JSON file")
        save_btn.clicked.connect(self._save_config)
        cfg_row.addWidget(save_btn)
        load_btn = QPushButton("Load Setup…")
        load_btn.setToolTip("Restore settings from a previously saved JSON file")
        load_btn.clicked.connect(self._load_config)
        cfg_row.addWidget(load_btn)
        cfg_row.addStretch()
        main.addLayout(cfg_row)

        # ── GeoPackage selector ────────────────────────────────────────────────
        gpkg_grp = QGroupBox("Input GeoPackage")
        gpkg_form = QHBoxLayout(gpkg_grp)
        self._gpkg_edit = QLineEdit()
        self._gpkg_edit.setPlaceholderText("Path to .gpkg file…")
        self._gpkg_edit.editingFinished.connect(self._on_gpkg_changed)
        gpkg_form.addWidget(self._gpkg_edit)
        browse_btn = QPushButton("Browse…")
        browse_btn.setFixedWidth(90)
        browse_btn.clicked.connect(self._browse_gpkg)
        gpkg_form.addWidget(browse_btn)
        main.addWidget(gpkg_grp)

        # ── Asset configuration tabs ───────────────────────────────────────────
        self._tabs = QTabWidget()
        system_labels = {
            "water":    "Water",
            "sanitary": "Sanitary Sewer",
            "storm":    "Storm Sewer",
        }

        self._tab_scroll_layouts: dict = {}

        systems = list(get_systems())
        if "other" not in systems:
            systems.append("other")
        system_labels["other"] = "Other / Custom"

        for system in systems:
            tab = QWidget()
            tab_layout = QVBoxLayout(tab)

            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QScrollArea.NoFrame)
            scroll_widget = QWidget()
            scroll_layout = QVBoxLayout(scroll_widget)
            scroll_layout.setSpacing(2)

            # Custom-asset button at the top of every tab
            add_custom_btn = QPushButton("+ Add Custom Asset…")
            add_custom_btn.setToolTip(
                "Create a new asset type for this system: name it, pick its "
                "geometry (point / line / polygon), source layer, attributes "
                "and symbology. Saved with your setup file.")
            add_custom_btn.clicked.connect(
                lambda _checked=False, s=system: self._open_custom_asset_dialog(s))
            scroll_layout.addWidget(add_custom_btn)

            # Column headers
            hdr = QWidget()
            hdr_row = QHBoxLayout(hdr)
            hdr_row.setContentsMargins(4, 0, 4, 0)
            hdr_row.addWidget(QLabel(""))
            lbl_type = QLabel("Asset Type")
            lbl_type.setFixedWidth(230)
            lbl_type.setFont(QFont("", -1, QFont.Bold))
            hdr_row.addWidget(lbl_type)
            lbl_layer = QLabel("GeoPackage Layer")
            lbl_layer.setFont(QFont("", -1, QFont.Bold))
            hdr_row.addWidget(lbl_layer)
            hdr_row.addWidget(QLabel(""))
            scroll_layout.addWidget(hdr)

            sep = QFrame()
            sep.setFrameShape(QFrame.HLine)
            sep.setFrameShadow(QFrame.Sunken)
            scroll_layout.addWidget(sep)

            for asset_def in get_assets_for_system(system):
                row = AssetRow(asset_def, gpkg_layers=[], parent=scroll_widget)
                scroll_layout.addWidget(row)
                self._asset_rows[asset_def.key] = row

            scroll_layout.addStretch()
            scroll.setWidget(scroll_widget)
            tab_layout.addWidget(scroll)
            self._tab_scroll_layouts[system] = scroll_layout
            self._tabs.addTab(tab, system_labels.get(system, system.title()))

        main.addWidget(self._tabs)

        # ── Export settings ────────────────────────────────────────────────────
        settings_grp = QGroupBox("Export Settings")
        settings_form = QFormLayout(settings_grp)

        out_row = QHBoxLayout()
        self._out_edit = QLineEdit()
        self._out_edit.setPlaceholderText("Path for output .dxf file…")
        out_row.addWidget(self._out_edit)
        out_browse = QPushButton("Browse…")
        out_browse.setFixedWidth(90)
        out_browse.clicked.connect(self._browse_output)
        out_row.addWidget(out_browse)
        settings_form.addRow("Output DXF:", out_row)

        self._units_combo = QComboBox()
        self._units_combo.addItem("Metres (most projected CRS)",  6)
        self._units_combo.addItem("International Feet",           2)
        self._units_combo.addItem("US Survey Feet",               3)
        self._units_combo.addItem("Millimetres",                  4)
        settings_form.addRow("Coordinate Units:", self._units_combo)

        self._lbl_height = QDoubleSpinBox()
        self._lbl_height.setRange(0.001, 10000.0)
        self._lbl_height.setValue(1.0)
        self._lbl_height.setSingleStep(0.5)
        self._lbl_height.setDecimals(3)
        self._lbl_height.setToolTip(
            "Height of pipe labels in coordinate units.\n"
            "Point symbols are sized at 2× this value automatically.\n\n"
            "Formula: desired text height at plot ÷ map scale denominator\n"
            "  Example: 2 mm text at 1:1000  →  enter 2.0 (metres)"
        )
        settings_form.addRow("Label Height (coord units):", self._lbl_height)

        self._arrow_min = QDoubleSpinBox()
        self._arrow_min.setRange(0.0, 100000.0)
        self._arrow_min.setValue(15.0)
        self._arrow_min.setSingleStep(1.0)
        self._arrow_min.setDecimals(2)
        self._arrow_min.setToolTip(
            "Pipes longer than this length (in coordinate units) get a "
            "flow-direction arrow at their end point.\n"
            "Set to 0 to disable arrows entirely.\n\n"
            "Default: 15 (metres, for metre-based projected CRS)."
        )
        settings_form.addRow("Flow Arrow Min Pipe Length:", self._arrow_min)

        main.addWidget(settings_grp)

        # ── Progress ───────────────────────────────────────────────────────────
        self._progress_bar = QProgressBar()
        self._progress_bar.setRange(0, 100)
        self._progress_bar.setValue(0)
        self._progress_bar.setVisible(False)
        main.addWidget(self._progress_bar)

        self._status_lbl = QLabel("")
        self._status_lbl.setAlignment(Qt.AlignCenter)
        main.addWidget(self._status_lbl)

        # ── Action buttons ─────────────────────────────────────────────────────
        btn_row = QHBoxLayout()
        self._export_btn = QPushButton("Export to DXF")
        self._export_btn.setDefault(True)
        self._export_btn.clicked.connect(self._start_export)
        btn_row.addStretch()
        btn_row.addWidget(self._export_btn)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.close)
        btn_row.addWidget(close_btn)
        main.addLayout(btn_row)

    # ── File browser slots ─────────────────────────────────────────────────────

    def _browse_gpkg(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Select GeoPackage", "", "GeoPackage (*.gpkg);;All files (*)"
        )
        if path:
            self._gpkg_edit.setText(path)
            self._on_gpkg_changed()

    def _browse_output(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Save DXF As", "", "AutoCAD DXF (*.dxf)"
        )
        if path:
            if not path.lower().endswith(".dxf"):
                path += ".dxf"
            self._out_edit.setText(path)

    def _on_gpkg_changed(self):
        gpkg_path = self._gpkg_edit.text().strip()
        if not gpkg_path or not os.path.isfile(gpkg_path):
            self._status_lbl.setText("GeoPackage file not found." if gpkg_path else "")
            return

        layers = _read_gpkg_layers(gpkg_path)
        if not layers:
            self._status_lbl.setText("No vector layers found in GeoPackage.")
            return

        self._gpkg_layers = layers
        for row in self._asset_rows.values():
            row.populate_layers(layers)

        self._status_lbl.setText(f"Loaded {len(layers)} layer(s) from GeoPackage.")

        if not self._out_edit.text():
            stem = os.path.splitext(gpkg_path)[0]
            self._out_edit.setText(stem + "_utilities.dxf")

    # ── Save / Load config ─────────────────────────────────────────────────────

    # ── Custom assets ────────────────────────────────────────────────────────

    def _open_custom_asset_dialog(self, system: str):
        from .custom_asset_dialog import CustomAssetDialog
        from .asset_config import ASSET_REGISTRY

        taken = {a.key for a in ASSET_REGISTRY} | set(self._custom_payloads)
        dlg = CustomAssetDialog(
            gpkg_path=self._gpkg_edit.text().strip(),
            gpkg_layers=self._gpkg_layers,
            system=system,
            taken_keys=taken,
            parent=self,
        )
        if dlg.exec_() != CustomAssetDialog.Accepted:
            return
        d = dlg.get_definition()
        if d:
            self._add_custom_asset(d)
            self._status_lbl.setText(
                f"Custom asset '{d['display_name']}' added — "
                f"select its layer and enable it to include in export.")

    def _add_custom_asset(self, d: dict):
        """Register a custom-asset dict and add its row to the right tab."""
        from .asset_config import build_custom_asset_def

        key = d["key"]
        if key in self._custom_payloads:
            return

        asset_def = build_custom_asset_def(d)
        system = d.get("system", "other")
        layout = self._tab_scroll_layouts.get(system)
        if layout is None:
            return

        row = AssetRow(asset_def, gpkg_layers=self._gpkg_layers,
                       parent=layout.parent())  # the scroll widget
        # Insert above the trailing stretch so it stays in list order
        layout.insertWidget(layout.count() - 1, row)

        row.load_from_dict({
            "enabled":    False,
            "layer_name": d.get("source_layer", ""),
            "field_map":  {f.key: d.get("field_map", {}).get(f.key, "")
                           for f in asset_def.fields},
        })

        self._asset_rows[key] = row
        self._custom_payloads[key] = d

    def _save_config(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Save Setup", "",
            "GIS to CAD Setup (*.gis2cad.json);;JSON files (*.json);;All files (*)"
        )
        if not path:
            return
        if not path.endswith(".json"):
            path += ".gis2cad.json"

        cfg = {
            "version":      1,
            "gpkg_path":    self._gpkg_edit.text(),
            "output_path":  self._out_edit.text(),
            "label_height": self._lbl_height.value(),
            "arrow_min_length": self._arrow_min.value(),
            "dxf_units":    self._units_combo.currentData(),
            "custom_assets": list(self._custom_payloads.values()),
            "assets": {
                key: row.to_dict()
                for key, row in self._asset_rows.items()
            },
        }
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(cfg, f, indent=2)
            self._status_lbl.setText(f"Setup saved to {os.path.basename(path)}")
        except OSError as e:
            QMessageBox.critical(self, "Save Failed", str(e))

    def _load_config(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Load Setup", "",
            "GIS to CAD Setup (*.gis2cad.json *.json);;All files (*)"
        )
        if not path:
            return

        try:
            with open(path, "r", encoding="utf-8") as f:
                cfg = json.load(f)
        except (OSError, json.JSONDecodeError) as e:
            QMessageBox.critical(self, "Load Failed", f"Could not read config file:\n{e}")
            return

        try:
            cfg, notices = migrate_water_main_config(cfg)
        except ValueError as e:
            QMessageBox.warning(self, "Incompatible Water Main Setup", str(e))
            return

        self._apply_config(cfg)
        self._status_lbl.setText(f"Setup loaded from {os.path.basename(path)}")
        if notices:
            QMessageBox.information(self, "Setup Updated", "\n".join(notices))

    def _apply_config(self, cfg: dict):
        """Populate all widgets from a config dict."""
        # GeoPackage path first — this triggers layer loading in all rows
        gpkg = cfg.get("gpkg_path", "")
        if gpkg:
            self._gpkg_edit.setText(gpkg)
            self._on_gpkg_changed()   # populates layer dropdowns

        out = cfg.get("output_path", "")
        if out:
            self._out_edit.setText(out)

        lh = cfg.get("label_height")
        if lh is not None:
            self._lbl_height.setValue(float(lh))

        am = cfg.get("arrow_min_length", 15.0)
        if am is not None:
            self._arrow_min.setValue(float(am))

        units = cfg.get("dxf_units")
        if units is not None:
            idx = self._units_combo.findData(units)
            if idx >= 0:
                self._units_combo.setCurrentIndex(idx)

        # Custom assets first — their rows must exist before state is applied
        for d in cfg.get("custom_assets", []):
            key = d.get("key")
            if key and key not in self._custom_payloads:
                self._add_custom_asset(d)

        for key, asset_cfg in cfg.get("assets", {}).items():
            row = self._asset_rows.get(key)
            if row:
                row.load_from_dict(asset_cfg)

    # ── Export ─────────────────────────────────────────────────────────────────

    def _start_export(self):
        gpkg = self._gpkg_edit.text().strip()
        if not gpkg or not os.path.isfile(gpkg):
            QMessageBox.warning(self, "Missing Input", "Please select a valid GeoPackage file.")
            return

        out = self._out_edit.text().strip()
        if not out:
            QMessageBox.warning(self, "Missing Output", "Please specify an output DXF path.")
            return

        enabled_assets = {
            key: row for key, row in self._asset_rows.items()
            if row.is_enabled() and row.get_layer_name()
        }
        if not enabled_assets:
            QMessageBox.warning(
                self, "No Assets Selected",
                "Please enable at least one asset type and select its GeoPackage layer."
            )
            return

        config = {
            "gpkg_path":    gpkg,
            "output_path":  out,
            "label_height": self._lbl_height.value(),
            "arrow_min_length": self._arrow_min.value(),
            "dxf_units":    self._units_combo.currentData(),
            "custom_assets": list(self._custom_payloads.values()),
            "assets": {
                key: {
                    "enabled":          True,
                    "layer_name":       row.get_layer_name(),
                    "field_map":        row.get_field_map(),
                    "dashed_vals":      row.get_dashed_vals(),
                    "abandoned_vals":   row.get_abandoned_vals(),
                    "public_owner_vals": row.get_public_owner_vals(),
                }
                for key, row in enabled_assets.items()
            },
        }

        self._export_btn.setEnabled(False)
        self._progress_bar.setVisible(True)
        self._progress_bar.setValue(0)

        self._worker = ExportWorker(config)
        self._worker.progress.connect(self._on_progress)
        self._worker.finished.connect(self._on_finished)
        self._worker.start()

    def _on_progress(self, message: str, percent: int):
        self._status_lbl.setText(message)
        if percent is not None:
            self._progress_bar.setValue(int(percent))

    def _on_finished(self, warnings: list):
        self._export_btn.setEnabled(True)
        self._progress_bar.setValue(100)
        out = self._out_edit.text().strip()

        if warnings:
            QMessageBox.warning(
                self, "Export Complete (with warnings)",
                f"DXF saved to:\n{out}\n\nWarnings:\n" +
                "\n".join(f"• {w}" for w in warnings)
            )
        else:
            QMessageBox.information(self, "Export Complete",
                                    f"DXF successfully saved to:\n{out}")

        self._status_lbl.setText("Export complete.")
        self._worker = None


# ── GeoPackage introspection ───────────────────────────────────────────────────

def _read_gpkg_layers(gpkg_path: str) -> list:
    try:
        from osgeo import ogr
    except ImportError:
        return _read_gpkg_layers_qgis(gpkg_path)

    ds = ogr.Open(gpkg_path)
    if not ds:
        return []

    _GEOM_LABELS = {
        1: "Point", 2: "Line", 3: "Polygon",
        4: "MultiPoint", 5: "MultiLine", 6: "MultiPolygon",
    }

    layers = []
    for i in range(ds.GetLayerCount()):
        lyr = ds.GetLayer(i)
        raw_type = lyr.GetGeomType() & ~0x80000000
        layers.append({
            "name":       lyr.GetName(),
            "geom_type":  raw_type,
            "geom_label": _GEOM_LABELS.get(raw_type, ""),
            "fields":     [
                lyr.GetLayerDefn().GetFieldDefn(j).GetName()
                for j in range(lyr.GetLayerDefn().GetFieldCount())
            ],
        })
    ds = None
    return layers


def _read_gpkg_layers_qgis(gpkg_path: str) -> list:
    from qgis.core import QgsVectorLayer, QgsWkbTypes
    import sqlite3

    try:
        conn = sqlite3.connect(gpkg_path)
        rows = conn.execute(
            "SELECT table_name FROM gpkg_contents WHERE data_type='features'"
        ).fetchall()
        conn.close()
        layer_names = [r[0] for r in rows]
    except Exception:
        return []

    _LABELS = {
        "Point": "Point", "LineString": "Line", "Polygon": "Polygon",
        "MultiPoint": "MultiPoint", "MultiLineString": "MultiLine",
        "MultiPolygon": "MultiPolygon",
    }

    layers = []
    for name in layer_names:
        vlayer = QgsVectorLayer(f"{gpkg_path}|layername={name}", name, "ogr")
        if vlayer.isValid():
            wkb = vlayer.wkbType()
            gt  = QgsWkbTypes.geometryDisplayString(QgsWkbTypes.geometryType(wkb))
            layers.append({
                "name":       name,
                "geom_type":  wkb,
                "geom_label": _LABELS.get(gt, gt),
                "fields":     [f.name() for f in vlayer.fields()],
            })
    return layers
