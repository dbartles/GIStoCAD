"""
main_dialog.py — Main Export Dialog
=====================================
Provides the full export UI with save/load configuration support.
"""

import os
import json
import math
from copy import deepcopy

from qgis.PyQt.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QGroupBox,
    QLabel, QLineEdit, QPushButton, QCheckBox, QComboBox,
    QTabWidget, QWidget, QScrollArea, QDoubleSpinBox,
    QFileDialog, QProgressBar, QMessageBox,
    QSizePolicy, QFrame,
)
from qgis.PyQt.QtCore import Qt, QIODevice, QSaveFile, QThread, pyqtSignal
from qgis.core import QgsSettings
from qgis.PyQt.QtGui import QFont

from .asset_config import (
    ASSET_REGISTRY, get_systems, get_assets_for_system, migrate_water_main_config,
    DEFAULT_DASHED_VALUES, DEFAULT_ABANDONED_VALUES, DEFAULT_PUBLIC_OWNERSHIP_VALUES,
)


# ── Export worker thread ───────────────────────────────────────────────────────

def _log_worker_error(error):
    import traceback
    try:
        from qgis.core import Qgis, QgsMessageLog
        QgsMessageLog.logMessage(traceback.format_exc(), "GIS to CAD", Qgis.Critical)
    except Exception:
        pass
    return f"{type(error).__name__}: {error}"


class ExportWorker(QThread):
    progress = pyqtSignal(str, int)
    succeeded = pyqtSignal(list)
    failed = pyqtSignal(str)

    def __init__(self, config):
        super().__init__()
        self.config = config

    def run(self):
        try:
            from .dxf_exporter import export_to_dxf
            warnings = export_to_dxf(self.config, progress_cb=self.progress.emit)
        except Exception as e:
            self.failed.emit(_log_worker_error(e))
        else:
            self.succeeded.emit(warnings)


class AttributeCsvWorker(QThread):
    progress = pyqtSignal(str, int)
    succeeded = pyqtSignal(list)
    failed = pyqtSignal(str)

    def __init__(self, dxf_path, csv_path):
        super().__init__()
        self.dxf_path = dxf_path
        self.csv_path = csv_path

    def run(self):
        try:
            from .attribute_csv import export_xdata_csv
            export_xdata_csv(self.dxf_path, self.csv_path, self.progress.emit)
        except Exception as e:
            self.failed.emit(_log_worker_error(e))
        else:
            self.succeeded.emit([])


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
        self._label_settings   = None  # None preserves existing default labels
        self._arrow_size       = None  # None inherits the global arrow size
        self._lineweights      = None  # None inherits global CAD lineweights
        self._rotation_settings = None  # Explicit opt-in; old setups remain unrotated
        self._attribute_settings = None  # Explicit opt-in to GIS XDATA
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

        self._label_btn = QPushButton("Labels…")
        self._label_btn.setFixedWidth(80)
        self._label_btn.setEnabled(False)
        self._label_btn.setToolTip(
            "Configure labels for this asset type" if self.asset_def.geometry_type in ("line", "point")
            else "Polygon labels are not supported yet."
        )
        self._label_btn.clicked.connect(self._open_label_dialog)
        row.addWidget(self._label_btn)

        self._arrow_size_btn = QPushButton("Arrow Size…")
        self._arrow_size_btn.setFixedWidth(95)
        self._arrow_size_btn.setEnabled(False)
        self._arrow_size_btn.setToolTip(
            "Configure arrow size for this line asset" if self.asset_def.geometry_type == "line"
            else "Arrow sizing applies only to line assets."
        )
        self._arrow_size_btn.clicked.connect(self._open_arrow_size_dialog)
        row.addWidget(self._arrow_size_btn)

    # ── Slots ──────────────────────────────────────────────────────────────────

    def _on_layer_changed(self, _idx):
        name = self._layer_combo.currentData()
        self._fields_btn.setEnabled(bool(name))
        self._label_btn.setEnabled(bool(name) and self.asset_def.geometry_type in ("line", "point"))
        self._arrow_size_btn.setEnabled(bool(name) and self.asset_def.geometry_type == "line")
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
            rotation_settings=self._rotation_settings,
            attribute_settings=self._attribute_settings,
        )
        if dlg.exec_() == FieldMappingDialog.Accepted:
            self._field_map         = dlg.get_field_map()
            self._dashed_vals       = dlg.get_dashed_vals()
            self._abandoned_vals    = dlg.get_abandoned_vals()
            self._public_owner_vals = dlg.get_public_owner_vals()
            self._rotation_settings = dlg.get_rotation_settings()
            self._attribute_settings = dlg.get_attribute_settings()

    def _open_label_dialog(self):
        from qgis.core import QgsFeatureRequest, QgsVectorLayer
        from .label_settings_dialog import LabelSettingsDialog

        parent = self.parent()
        while parent and not hasattr(parent, "_gpkg_edit"):
            parent = parent.parent()
        if parent is None:
            return
        name = self.get_layer_name()
        gpkg = parent._gpkg_edit.text()
        layer = QgsVectorLayer(f"{gpkg}|layername={name}", name, "ogr")
        if not layer.isValid():
            QMessageBox.warning(self, "Layer Unavailable", f"Could not open layer '{name}'.")
            return
        columns = [field.name() for field in layer.fields()]
        feature = next(layer.getFeatures(QgsFeatureRequest().setLimit(1)), None)
        sample = {column: feature[column] for column in columns} if feature is not None else None
        dlg = LabelSettingsDialog(self.asset_def, columns, sample, self._label_settings, parent=self)
        if dlg.exec_() == LabelSettingsDialog.Accepted:
            self._label_settings = dlg.get_settings()

    def _open_arrow_size_dialog(self):
        from .arrow_settings import default_arrow_size
        from .arrow_settings_dialog import ArrowSizeDialog

        parent = self.parent()
        while parent and not hasattr(parent, "_get_global_arrow_size"):
            parent = parent.parent()
        if parent is None:
            return
        global_size = parent._get_global_arrow_size() or default_arrow_size(parent._lbl_height.value())
        dlg = ArrowSizeDialog(self.asset_def, global_size, self._arrow_size, parent=self)
        if dlg.exec_() == ArrowSizeDialog.Accepted:
            self._arrow_size = dlg.get_size()

    # ── Data accessors ─────────────────────────────────────────────────────────

    def is_enabled(self) -> bool:
        return self._chk.isChecked()

    def get_layer_name(self) -> str:
        return self._layer_combo.currentData() or ""

    def get_field_map(self) -> dict:
        return dict(self._field_map)

    def get_label_settings(self):
        return deepcopy(self._label_settings)

    def get_arrow_size(self):
        return deepcopy(self._arrow_size)

    def get_lineweights(self):
        return deepcopy(self._lineweights)

    def get_rotation_settings(self):
        return deepcopy(self._rotation_settings)

    def get_attribute_settings(self):
        return deepcopy(self._attribute_settings)

    def set_lineweights(self, settings):
        self._lineweights = deepcopy(settings)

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
        # Preserve missing layer names so a later save cannot silently erase them.
        if current:
            index = self._layer_combo.findData(current)
            if index < 0:
                self._layer_combo.addItem(f"{current}  [unavailable]", current)
                index = self._layer_combo.count() - 1
            self._layer_combo.setCurrentIndex(index)
        self._layer_combo.blockSignals(False)
        self._on_layer_changed(self._layer_combo.currentIndex())

    def set_layer_name(self, name: str):
        """Select a saved layer, preserving its name if currently unavailable."""
        index = self._layer_combo.findData(name)
        if index < 0 and name:
            self._layer_combo.addItem(f"{name}  [unavailable]", name)
            index = self._layer_combo.count() - 1
        if index >= 0:
            self._layer_combo.setCurrentIndex(index)

    def reset_to_defaults(self):
        """Clear prior setup state before applying a different profile."""
        self._chk.setChecked(False)
        self.set_layer_name("")
        self._field_map = {f.key: f.default_col for f in self.asset_def.fields}
        self._dashed_vals = list(self.asset_def.dashed_status_values)
        self._abandoned_vals = list(self.asset_def.abandoned_status_values)
        self._public_owner_vals = list(DEFAULT_PUBLIC_OWNERSHIP_VALUES)
        self._label_settings = None
        self._arrow_size = None
        self._lineweights = None
        self._rotation_settings = None
        self._attribute_settings = None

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
        self._label_settings = deepcopy(d.get("label_settings"))
        self._arrow_size = deepcopy(d.get("arrow_size"))
        self._lineweights = deepcopy(d.get("lineweights"))
        self._rotation_settings = deepcopy(d.get("rotation_settings"))
        self._attribute_settings = deepcopy(d.get("attribute_settings"))

    def to_dict(self) -> dict:
        """Serialise all state to a dict for saving."""
        return {
            "enabled":          self.is_enabled(),
            "layer_name":       self.get_layer_name(),
            "field_map":        self.get_field_map(),
            "label_settings":   self.get_label_settings(),
            "arrow_size":       self.get_arrow_size(),
            "lineweights":      self.get_lineweights(),
            "rotation_settings": self.get_rotation_settings(),
            "attribute_settings": self.get_attribute_settings(),
            "dashed_vals":      self.get_dashed_vals(),
            "abandoned_vals":   self.get_abandoned_vals(),
            "public_owner_vals": self.get_public_owner_vals(),
        }


# ── Main dialog ────────────────────────────────────────────────────────────────

class MainDialog(QDialog):
    LAST_SETUP_KEY = "plugins/gis_to_cad/last_setup_path"

    def __init__(self, parent=None, settings=None):
        super().__init__(parent)
        self._settings = settings if settings is not None else QgsSettings()
        self.setWindowTitle("GIS to CAD Exporter")
        self.setMinimumWidth(820)
        self.setMinimumHeight(620)

        self._asset_rows: dict = {}
        self._custom_payloads: dict = {}   # key → serialisable custom-asset dict
        self._lineweights = None           # None preserves CAD layer defaults
        self._gpkg_layers: list = []
        self._worker = None
        self._export_result = None
        self._export_output = ""
        self._operation_label = "DXF"

        self._build_ui()
        self._mark_clean()
        self._restore_last_setup()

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
        self._units_combo.addItem("US Survey Feet",              21)
        self._units_combo.addItem("Millimetres",                  4)
        self._units_combo.setToolTip(
            "Sets DXF unit metadata only; it does not reproject or rescale "
            "source coordinates. Choose units matching the GeoPackage CRS."
        )
        settings_form.addRow("Coordinate Units:", self._units_combo)

        self._lbl_height = QDoubleSpinBox()
        self._lbl_height.setRange(0.001, 10000.0)
        self._lbl_height.setValue(1.0)
        self._lbl_height.setSingleStep(0.5)
        self._lbl_height.setDecimals(3)
        self._lbl_height.setToolTip(
            "Height of pipe labels in coordinate units.\n"
            "Point symbols are sized at 2× this value automatically.\n\n"
            "Formula: desired text height at plot × scale denominator, "
            "converted to coordinate units.\n"
            "  Example: 2 mm text at 1:1000 → enter 2.0 (metres)"
        )
        settings_form.addRow("Label Height (coord units):", self._lbl_height)

        self._arrow_direction = QComboBox()
        self._arrow_direction.addItem("Off (default)", "off")
        self._arrow_direction.addItem("Start → end (assumed)", "forward")
        self._arrow_direction.addItem("End → start (assumed)", "reverse")
        self._arrow_direction.setToolTip(
            "Applies to all exported line layers. Geometry direction does not "
            "establish flow direction; verify each source layer before enabling."
        )
        settings_form.addRow("Line Direction Arrows:", self._arrow_direction)
        arrow_warning = QLabel(
            "Arrows follow digitized line direction, not verified flow. "
            "Check every source layer before enabling."
        )
        arrow_warning.setWordWrap(True)
        settings_form.addRow("", arrow_warning)

        self._arrow_min = QDoubleSpinBox()
        self._arrow_min.setRange(0.0, 100000.0)
        self._arrow_min.setValue(15.0)
        self._arrow_min.setSingleStep(1.0)
        self._arrow_min.setDecimals(2)
        self._arrow_min.setToolTip(
            "For built-in line assets, draw arrows only on parts longer than "
            "this value in coordinate units. Set to 0 to disable built-in "
            "arrows. Custom lines use their own arrow checkbox, but the global "
            "direction must also be enabled."
        )
        settings_form.addRow("Built-in Arrow Minimum Length:", self._arrow_min)

        from .arrow_settings import MAX_ARROW_SIZE, MIN_ARROW_SIZE
        self._arrow_size_mode = QComboBox()
        self._arrow_size_mode.addItem("Match global label height (legacy)", "legacy")
        self._arrow_size_mode.addItem("Custom dimensions", "custom")
        self._arrow_size_mode.setToolTip(
            "Legacy size tracks the global label height. Custom dimensions use "
            "drawing coordinate units and do not change with label size."
        )
        settings_form.addRow("Global Arrow Size:", self._arrow_size_mode)
        size_row = QHBoxLayout()
        self._arrow_length = QDoubleSpinBox()
        self._arrow_width = QDoubleSpinBox()
        for spin in (self._arrow_length, self._arrow_width):
            spin.setDecimals(4)
            spin.setRange(MIN_ARROW_SIZE, MAX_ARROW_SIZE)
            spin.setSuffix(" coord units")
        self._arrow_length.setToolTip("Arrow length from tip to base, in coordinate units.")
        self._arrow_width.setToolTip("Full arrowhead base width, in coordinate units.")
        size_row.addWidget(QLabel("Length:"))
        size_row.addWidget(self._arrow_length)
        size_row.addWidget(QLabel("Full width:"))
        size_row.addWidget(self._arrow_width)
        settings_form.addRow("", size_row)
        self._arrow_size_mode.currentIndexChanged.connect(self._sync_arrow_size_controls)
        self._lbl_height.valueChanged.connect(self._sync_arrow_size_controls)
        self._sync_arrow_size_controls()

        lineweights_btn = QPushButton("Configure Lineweights…")
        lineweights_btn.setToolTip(
            "Set global and per-asset CAD layer lineweights in millimetres. "
            "Plot styles and viewer settings can override their appearance."
        )
        lineweights_btn.clicked.connect(self._open_lineweight_dialog)
        settings_form.addRow("CAD Lineweights:", lineweights_btn)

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
        self._csv_btn = QPushButton("Extract GIS Attributes to CSV…")
        self._csv_btn.setToolTip("Extract embedded GIS XDATA from an existing DXF into a separate CSV.")
        self._csv_btn.clicked.connect(self._start_csv_export)
        btn_row.addWidget(self._csv_btn)
        self._export_btn = QPushButton("Export to DXF")
        self._export_btn.setDefault(True)
        self._export_btn.clicked.connect(self._start_export)
        btn_row.addStretch()
        btn_row.addWidget(self._export_btn)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.close)
        btn_row.addWidget(close_btn)
        main.addLayout(btn_row)

    def _sync_arrow_size_controls(self, *_args):
        from .arrow_settings import default_arrow_size
        custom = self._arrow_size_mode.currentData() == "custom"
        self._arrow_length.setEnabled(custom)
        self._arrow_width.setEnabled(custom)
        if not custom:
            size = default_arrow_size(self._lbl_height.value())
            self._arrow_length.setValue(size["length"])
            self._arrow_width.setValue(size["width"])

    def _get_global_arrow_size(self):
        if self._arrow_size_mode.currentData() != "custom":
            return None
        return {"length": self._arrow_length.value(), "width": self._arrow_width.value()}

    def _open_lineweight_dialog(self):
        from .lineweight_dialog import LineweightDialog
        assets = [(key, row.asset_def.display_name, row.asset_def.system,
                   row.asset_def.geometry_type) for key, row in self._asset_rows.items()]
        overrides = {key: row.get_lineweights() for key, row in self._asset_rows.items()}
        dlg = LineweightDialog(assets, self._lineweights, overrides, parent=self)
        if dlg.exec_() == LineweightDialog.Accepted:
            self._lineweights, overrides = dlg.get_settings()
            for key, settings in overrides.items():
                if key in self._asset_rows:
                    self._asset_rows[key].set_lineweights(settings)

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
            self._gpkg_layers = []
            for row in self._asset_rows.values():
                row.populate_layers([])
            self._status_lbl.setText("GeoPackage file not found." if gpkg_path else "")
            return

        layers = _read_gpkg_layers(gpkg_path)
        if not layers:
            self._gpkg_layers = []
            for row in self._asset_rows.values():
                row.populate_layers([])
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

    def _collect_config(self):
        """Capture all serialised UI state for save and change detection."""
        return {
            "version":      1,
            "gpkg_path":    self._gpkg_edit.text(),
            "output_path":  self._out_edit.text(),
            "label_height": self._lbl_height.value(),
            "arrow_min_length": self._arrow_min.value(),
            "arrow_direction": self._arrow_direction.currentData(),
            "arrow_size": self._get_global_arrow_size(),
            "lineweights": deepcopy(self._lineweights),
            "dxf_units":    self._units_combo.currentData(),
            "custom_assets": deepcopy(list(self._custom_payloads.values())),
            "assets": {
                key: row.to_dict()
                for key, row in self._asset_rows.items()
            },
        }

    def _mark_clean(self):
        self._clean_config = deepcopy(self._collect_config())

    def _has_unsaved_changes(self):
        return self._collect_config() != self._clean_config

    def _remember_setup(self, path):
        try:
            self._settings.setValue(self.LAST_SETUP_KEY, os.path.abspath(path))
            return True
        except Exception:
            return False

    def _restore_last_setup(self):
        try:
            path = self._settings.value(self.LAST_SETUP_KEY, "", type=str)
        except Exception:
            self._status_lbl.setText("Could not read the previous setup location.")
            return
        if not path:
            return
        if not os.path.isfile(path):
            self._status_lbl.setText(f"Previous setup not found: {path}")
            return
        self._load_config_file(path)

    def _save_config(self):
        try:
            previous = self._settings.value(self.LAST_SETUP_KEY, "", type=str)
        except Exception:
            previous = ""
        path, _ = QFileDialog.getSaveFileName(
            self, "Save Setup", previous,
            "GIS to CAD Setup (*.gis2cad.json);;JSON files (*.json);;All files (*)"
        )
        if not path:
            return False
        if not path.lower().endswith(".json"):
            path += ".gis2cad.json"

        save_file = None
        try:
            data = json.dumps(self._collect_config(), indent=2).encode("utf-8")
            save_file = QSaveFile(path)
            if not save_file.open(QIODevice.WriteOnly):
                raise OSError(save_file.errorString())
            if save_file.write(data) != len(data):
                raise OSError(save_file.errorString())
            if not save_file.commit():
                raise OSError(save_file.errorString())
        except (OSError, TypeError, ValueError, RuntimeError) as e:
            if save_file is not None and save_file.isOpen():
                save_file.cancelWriting()
            QMessageBox.critical(self, "Save Failed", str(e))
            return False

        self._mark_clean()
        if self._remember_setup(path):
            self._status_lbl.setText(f"Setup saved to {os.path.basename(path)}")
        else:
            self._status_lbl.setText("Setup saved, but its location could not be remembered.")
        return True

    def _confirm_unsaved(self, action):
        if not self._has_unsaved_changes():
            return "unchanged"
        choice = QMessageBox.question(
            self, "Unsaved Setup Changes",
            f"Save your setup changes before {action}?",
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
            QMessageBox.Cancel,
        )
        if choice == QMessageBox.Save:
            return "saved" if self._save_config() else "cancel"
        if choice == QMessageBox.Discard:
            return "discard"
        return "cancel"

    def closeEvent(self, event):
        if self._worker is not None and self._worker.isRunning():
            QMessageBox.warning(self, "Export In Progress", "Please wait for the export to finish before closing.")
            event.ignore()
            return
        choice = self._confirm_unsaved("closing")
        if choice == "cancel":
            event.ignore()
            return
        if choice == "discard":
            self._apply_config(deepcopy(self._clean_config))
            self._mark_clean()
        event.accept()

    def reject(self):
        # Escape normally bypasses closeEvent on QDialog; route it through the prompt.
        self.close()

    def _load_config(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Load Setup", "",
            "GIS to CAD Setup (*.gis2cad.json *.json);;All files (*)"
        )
        if not path:
            return False
        if self._confirm_unsaved("loading another setup") == "cancel":
            return False
        return self._load_config_file(path)

    def _load_config_file(self, path):
        """Load a selected or remembered profile without discarding it on failure."""
        try:
            with open(path, "r", encoding="utf-8") as f:
                cfg = json.load(f)
        except (OSError, json.JSONDecodeError, UnicodeError) as e:
            QMessageBox.critical(self, "Load Failed", f"Could not read config file:\n{e}")
            return False
        if (not isinstance(cfg, dict) or not isinstance(cfg.get("assets", {}), dict)
                or any(not isinstance(key, str) or not isinstance(asset, dict)
                       or (asset.get("layer_name") is not None and not isinstance(asset.get("layer_name"), str))
                       or not isinstance(asset.get("field_map", {}), dict)
                       for key, asset in cfg.get("assets", {}).items())
                or not isinstance(cfg.get("custom_assets", []), list)
                or any(not isinstance(asset, dict) for asset in cfg.get("custom_assets", []))):
            QMessageBox.critical(self, "Load Failed", "The setup file has an invalid structure.")
            return False
        try:
            for key in ("gpkg_path", "output_path"):
                if cfg.get(key) is not None and not isinstance(cfg.get(key), str):
                    raise ValueError(f"{key} must be a path string.")
            for key, default, minimum, maximum in (
                    ("label_height", 1.0, 0.001, 10000.0),
                    ("arrow_min_length", 15.0, 0.0, 100000.0)):
                raw = cfg.get(key, default)
                if raw is not None:
                    if isinstance(raw, bool):
                        raise ValueError(f"{key} must be a valid number.")
                    value = float(raw)
                    if not math.isfinite(value) or not minimum <= value <= maximum:
                        raise ValueError(f"{key} is outside its supported range.")
            units = cfg.get("dxf_units")
            if units is not None and (isinstance(units, bool) or units not in (2, 3, 4, 6, 21)):
                raise ValueError("Unsupported DXF unit code in setup.")
        except (TypeError, ValueError, OverflowError) as e:
            QMessageBox.critical(self, "Load Failed", f"Invalid setup: {e}")
            return False

        try:
            cfg, notices = migrate_water_main_config(cfg)
        except ValueError as e:
            QMessageBox.warning(self, "Incompatible Water Main Setup", str(e))
            return

        from .arrow_settings import validate_arrow_size
        size_errors = validate_arrow_size(cfg.get("arrow_size"))
        for key, asset_cfg in cfg.get("assets", {}).items():
            size_errors.extend(f"{key}: {error}" for error in
                               validate_arrow_size(asset_cfg.get("arrow_size")))
        if size_errors:
            QMessageBox.warning(self, "Invalid Arrow Size", "\n".join(size_errors))
            return

        from .lineweight_settings import validate_lineweights
        weight_errors = validate_lineweights(cfg.get("lineweights"))
        for key, asset_cfg in cfg.get("assets", {}).items():
            weight_errors.extend(f"{key}: {error}" for error in
                                 validate_lineweights(asset_cfg.get("lineweights"), override=True))
        if weight_errors:
            QMessageBox.warning(self, "Invalid Lineweights", "\n".join(weight_errors))
            return

        from .interoperability import validate_attribute_settings, validate_rotation_settings
        interop_errors = []
        for key, asset_cfg in cfg.get("assets", {}).items():
            rotation = asset_cfg.get("rotation_settings")
            rotation_field = rotation.get("field") if isinstance(rotation, dict) else None
            attrs = asset_cfg.get("attribute_settings")
            fields = attrs.get("fields", []) if isinstance(attrs, dict) else []
            interop_errors.extend(f"{key}: {error}" for error in
                                  validate_rotation_settings(rotation, [rotation_field]))
            interop_errors.extend(f"{key}: {error}" for error in
                                  validate_attribute_settings(attrs, fields if isinstance(fields, list) else []))
        if interop_errors:
            QMessageBox.warning(self, "Invalid GIS Settings", "\n".join(interop_errors))
            return False

        if cfg.get("dxf_units") == 3:
            choice = QMessageBox.question(
                self, "Confirm Legacy DXF Units",
                "This setup contains DXF unit code 3. Earlier versions of this "
                "plugin used 3 for US Survey Feet, but DXF defines it as miles.\n\n"
                "Load this setup as US Survey Feet (code 21)? Choose No to "
                "cancel loading if that is not what you intended.",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
            )
            if choice != QMessageBox.Yes:
                return
            cfg = {**cfg, "dxf_units": 21}
            notices.append("Legacy unit code 3 was changed to US Survey Feet (21).")

        if "arrow_direction" not in cfg:
            notices.append(
                "Direction arrows are off for this older setup. Enable them only "
                "after checking the digitized direction of every line layer."
            )
        elif cfg["arrow_direction"] not in ("off", "forward", "reverse"):
            notices.append("Unrecognized arrow direction; direction arrows are off.")
        # A malformed custom asset must not destroy the setup already on screen.
        previous = deepcopy(self._collect_config())
        try:
            self._apply_config(cfg)
        except Exception as e:
            try:
                self._apply_config(previous)
            except Exception as restore_error:
                QMessageBox.critical(
                    self, "Load Failed", f"Could not apply setup: {e}\n\n"
                    f"Could not fully restore the previous setup: {restore_error}",
                )
                return False
            QMessageBox.critical(self, "Load Failed", f"Could not apply setup: {e}")
            return False
        source_path = cfg.get("gpkg_path", "")
        if source_path and not os.path.isfile(source_path):
            notices.append(f"GeoPackage not found: {source_path}. Saved layer selections were retained.")
        elif source_path:
            available = {layer["name"] for layer in self._gpkg_layers}
            missing = sorted({asset.get("layer_name") for asset in cfg.get("assets", {}).values()
                              if asset.get("layer_name") and asset.get("layer_name") not in available})
            if missing:
                notices.append("Unavailable layers retained in setup: " + ", ".join(missing))
        self._mark_clean()
        if self._remember_setup(path):
            self._status_lbl.setText(f"Setup loaded from {os.path.basename(path)}")
        else:
            self._status_lbl.setText("Setup loaded, but its location could not be remembered.")
        if notices:
            QMessageBox.information(self, "Setup Updated", "\n".join(notices))
        return True

    def _apply_config(self, cfg: dict):
        """Replace current UI state with one complete setup."""
        # Remove old custom rows first, so loading/discarding cannot retain extras.
        for key, definition in list(self._custom_payloads.items()):
            row = self._asset_rows.pop(key, None)
            if row is not None:
                layout = self._tab_scroll_layouts.get(definition.get("system", "other"))
                if layout is not None:
                    layout.removeWidget(row)
                row.hide()
                row.setParent(None)
                row.deleteLater()
        self._custom_payloads.clear()
        for row in self._asset_rows.values():
            row.reset_to_defaults()

        # Clear old layer lists and preserve saved unavailable layer names below.
        self._gpkg_layers = []
        self._gpkg_edit.setText(cfg.get("gpkg_path") or "")
        self._on_gpkg_changed()
        self._out_edit.setText(cfg.get("output_path") or "")

        lh = cfg.get("label_height", 1.0)
        self._lbl_height.setValue(float(lh) if lh is not None else 1.0)

        am = cfg.get("arrow_min_length", 15.0)
        if am is not None:
            self._arrow_min.setValue(float(am))

        direction = cfg.get("arrow_direction", "off")
        direction_idx = self._arrow_direction.findData(direction)
        self._arrow_direction.setCurrentIndex(direction_idx if direction_idx >= 0 else 0)

        arrow_size = cfg.get("arrow_size")
        if arrow_size is None:
            self._arrow_size_mode.setCurrentIndex(self._arrow_size_mode.findData("legacy"))
            self._sync_arrow_size_controls()
        else:
            self._arrow_size_mode.setCurrentIndex(self._arrow_size_mode.findData("custom"))
            self._arrow_length.setValue(arrow_size["length"])
            self._arrow_width.setValue(arrow_size["width"])

        units = cfg.get("dxf_units", 6)
        idx = self._units_combo.findData(units)
        self._units_combo.setCurrentIndex(idx if idx >= 0 else self._units_combo.findData(6))

        self._lineweights = deepcopy(cfg.get("lineweights"))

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
        if self._worker is not None and self._worker.isRunning():
            QMessageBox.warning(self, "Export In Progress", "Please wait for the current export to finish.")
            return
        gpkg = self._gpkg_edit.text().strip()
        if not gpkg or not os.path.isfile(gpkg):
            QMessageBox.warning(self, "Missing Input", "Please select a valid GeoPackage file.")
            return

        out = self._out_edit.text().strip()
        if not out:
            QMessageBox.warning(self, "Missing Output", "Please specify an output DXF path.")
            return
        from .dxf_exporter import validate_export_paths
        try:
            validate_export_paths(gpkg, out)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "Invalid Export Paths", str(e))
            return

        enabled_assets = {key: row for key, row in self._asset_rows.items() if row.is_enabled()}
        if not enabled_assets:
            QMessageBox.warning(
                self, "No Assets Selected", "Please enable at least one asset type."
            )
            return
        missing_layers = [row.asset_def.display_name for row in enabled_assets.values()
                          if not row.get_layer_name()]
        if missing_layers:
            QMessageBox.warning(
                self, "Missing Asset Layers",
                "Select a GeoPackage layer or disable each of these assets:\n\n" +
                "\n".join(f"• {name}" for name in missing_layers),
            )
            return

        from .arrow_settings import validate_arrow_size
        size_errors = validate_arrow_size(self._get_global_arrow_size())
        for row in enabled_assets.values():
            size_errors.extend(f"{row.asset_def.display_name}: {error}" for error in
                               validate_arrow_size(row.get_arrow_size()))
        if size_errors:
            QMessageBox.warning(self, "Invalid Arrow Size", "\n".join(size_errors))
            return

        from .lineweight_settings import validate_lineweights
        weight_errors = validate_lineweights(self._lineweights)
        for row in enabled_assets.values():
            weight_errors.extend(f"{row.asset_def.display_name}: {error}" for error in
                                 validate_lineweights(row.get_lineweights(), override=True))
        if weight_errors:
            QMessageBox.warning(self, "Invalid Lineweights", "\n".join(weight_errors))
            return

        from .label_settings import validate_label_settings
        label_errors = []
        for row in enabled_assets.values():
            settings = row.get_label_settings()
            columns = row._read_columns(row.get_layer_name()) if settings else []
            errors = validate_label_settings(settings, columns)
            if errors:
                label_errors.append(f"{row.asset_def.display_name}: " + "; ".join(errors))
        if label_errors:
            QMessageBox.warning(self, "Invalid Label Settings", "\n".join(label_errors))
            return

        from .interoperability import validate_attribute_settings, validate_rotation_settings
        interop_errors = []
        for row in enabled_assets.values():
            rotation = row.get_rotation_settings()
            attrs = row.get_attribute_settings()
            columns = row._read_columns(row.get_layer_name()) if rotation or attrs else []
            errors = (validate_rotation_settings(rotation, columns) +
                      validate_attribute_settings(attrs, columns))
            if rotation is not None and row.asset_def.geometry_type != "point":
                errors.append("Symbol rotation is supported only for point assets.")
            if errors:
                interop_errors.append(f"{row.asset_def.display_name}: " + "; ".join(errors))
        if interop_errors:
            QMessageBox.warning(self, "Invalid GIS Settings", "\n".join(interop_errors))
            return
        if os.path.lexists(out):
            choice = QMessageBox.question(
                self, "Replace Existing DXF?",
                f"The output already exists:\n\n{out}\n\nReplace it after a successful export?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
            )
            if choice != QMessageBox.Yes:
                return

        config = {
            "gpkg_path":    gpkg,
            "output_path":  out,
            "label_height": self._lbl_height.value(),
            "arrow_min_length": self._arrow_min.value(),
            "arrow_direction": self._arrow_direction.currentData(),
            "arrow_size": self._get_global_arrow_size(),
            "lineweights": deepcopy(self._lineweights),
            "dxf_units":    self._units_combo.currentData(),
            "custom_assets": list(self._custom_payloads.values()),
            "assets": {
                key: {
                    "enabled":          True,
                    "layer_name":       row.get_layer_name(),
                    "field_map":        row.get_field_map(),
                    "label_settings":   row.get_label_settings(),
                    "arrow_size":       row.get_arrow_size(),
                    "lineweights":      row.get_lineweights(),
                    "rotation_settings": row.get_rotation_settings(),
                    "attribute_settings": row.get_attribute_settings(),
                    "dashed_vals":      row.get_dashed_vals(),
                    "abandoned_vals":   row.get_abandoned_vals(),
                    "public_owner_vals": row.get_public_owner_vals(),
                }
                for key, row in enabled_assets.items()
            },
        }

        self._launch_worker(ExportWorker(config), out, "DXF")

    def _start_csv_export(self):
        if self._worker is not None and self._worker.isRunning():
            QMessageBox.warning(self, "Export In Progress", "Please wait for the current export to finish.")
            return
        dxf_path, _ = QFileDialog.getOpenFileName(
            self, "Select DXF with GIS Attributes", self._out_edit.text().strip(),
            "AutoCAD DXF (*.dxf);;All files (*)")
        if not dxf_path:
            return
        suggested = os.path.splitext(dxf_path)[0] + ".attributes.csv"
        csv_path, _ = QFileDialog.getSaveFileName(
            self, "Save GIS Attributes CSV", suggested, "CSV files (*.csv);;All files (*)")
        if not csv_path:
            return
        if not csv_path.lower().endswith(".csv"):
            csv_path += ".csv"
        from .attribute_csv import validate_csv_paths
        try:
            validate_csv_paths(dxf_path, csv_path)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "Invalid CSV Paths", str(e))
            return
        if os.path.lexists(csv_path):
            choice = QMessageBox.question(
                self, "Replace Existing CSV?",
                f"The output already exists:\n\n{csv_path}\n\nReplace it after successful extraction?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if choice != QMessageBox.Yes:
                return
        self._launch_worker(AttributeCsvWorker(dxf_path, csv_path), csv_path, "CSV")

    def _launch_worker(self, worker, output_path, label):
        self._export_btn.setEnabled(False)
        self._csv_btn.setEnabled(False)
        self._progress_bar.setVisible(True)
        self._progress_bar.setValue(0)
        self._export_result = None
        self._export_output = output_path
        self._operation_label = label
        self._worker = worker
        self._worker.progress.connect(self._on_progress)
        self._worker.succeeded.connect(self._on_export_succeeded)
        self._worker.failed.connect(self._on_export_failed)
        self._worker.finished.connect(self._on_worker_finished)
        self._worker.start()

    def _on_progress(self, message: str, percent: int):
        self._status_lbl.setText(message)
        if percent is not None:
            self._progress_bar.setValue(int(percent))

    def _on_export_succeeded(self, warnings: list):
        self._export_result = ("success", warnings)

    def _on_export_failed(self, error: str):
        self._export_result = ("error", error)

    def _on_worker_finished(self):
        # QThread has stopped; only now release it and allow another export.
        result = self._export_result
        self._worker = None
        self._export_btn.setEnabled(True)
        self._csv_btn.setEnabled(True)
        if result is None or result[0] == "error":
            error = result[1] if result else "The export worker stopped without a result."
            self._progress_bar.setVisible(False)
            self._status_lbl.setText("Export failed.")
            QMessageBox.critical(self, "Export Failed", f"{self._operation_label} export did not complete:\n\n{error}")
            return

        self._progress_bar.setValue(100)
        warnings = result[1]
        if warnings:
            QMessageBox.warning(
                self, "Export Complete (with warnings)",
                f"{self._operation_label} saved to:\n{self._export_output}\n\nWarnings:\n" +
                "\n".join(f"• {w}" for w in warnings)
            )
            self._status_lbl.setText("Export complete with warnings.")
        else:
            QMessageBox.information(self, "Export Complete",
                                    f"{self._operation_label} successfully saved to:\n{self._export_output}")
            self._status_lbl.setText("Export complete.")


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
