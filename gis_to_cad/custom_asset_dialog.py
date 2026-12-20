"""
custom_asset_dialog.py — Custom Asset Type Creator
====================================================
Lets the user define a new asset type at runtime:

  • free-form name, system, geometry type (point / line / polygon)
  • GIS source layer + attribute (role → column) mappings
  • symbology: CAD layer name, ACI colour, point symbol shape,
    and (for lines) an optional geometry-direction arrow —
    drawn on the same layer as the line, so it inherits the chosen colour

The result is a plain JSON-serialisable dict that MainDialog stores,
adds to the tab as a normal AssetRow, and persists in .gis2cad.json
setup files under the top-level "custom_assets" key.
"""

import os
import re

from qgis.PyQt.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QGroupBox,
    QLabel, QLineEdit, QPushButton, QCheckBox, QComboBox,
    QWidget, QSpinBox, QTableWidget, QTableWidgetItem,
    QHeaderView, QMessageBox, QDialogButtonBox,
)

from .asset_config import make_asset_key

# Common ACI colours offered in the picker (value, label)
ACI_COLORS = [
    (1,  "Red"),        (2,  "Yellow"),     (3,  "Green"),
    (4,  "Cyan"),       (5,  "Blue"),       (6,  "Magenta"),
    (7,  "White/Black"),(8,  "Dark Grey"),  (30, "Orange"),
    (42, "Lt Green"),   (210, "Lt Blue"),   (253, "Pink"),
]

# Roles users can quick-add to the attribute table
COMMON_ROLES = ["assetid", "lifestatus", "ownership",
                "diameter", "material", "elevation", "notes"]

SYMBOL_SHAPES = ["circle", "square", "triangle", "diamond", "cross"]

_ROLE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class CustomAssetDialog(QDialog):

    def __init__(self, gpkg_path: str, gpkg_layers: list,
                 system: str = "other", taken_keys: set = None,
                 parent=None):
        """
        gpkg_path   str   path to the loaded GeoPackage ("" if none)
        gpkg_layers list  [{name, geom_label}, …] from _read_gpkg_layers
        system      str   pre-selected system tab
        taken_keys  set   asset keys already in use (built-in + custom)
        """
        super().__init__(parent)
        self._gpkg_path = gpkg_path
        self._gpkg_layers = gpkg_layers or []
        self._taken_keys = set(taken_keys or set())
        self._default_system = system
        self._layer_columns = {}     # layer name → [column, …]
        self._cad_layer_edited = False  # stop auto-suggesting once user edits
        self._updating = False              # guard for programmatic setText

        self.setWindowTitle("New Custom Asset Type")
        self.setMinimumWidth(560)
        self._build_ui()

    # ── UI construction ────────────────────────────────────────────────────────

    def _build_ui(self):
        main = QVBoxLayout(self)

        # ── General ────────────────────────────────────────────────────────────
        gen_grp = QGroupBox("General")
        form = QFormLayout(gen_grp)

        self._name_edit = QLineEdit()
        self._name_edit.setPlaceholderText("e.g. Gas Service Valve")
        self._name_edit.textChanged.connect(self._on_name_changed)
        form.addRow("Name:", self._name_edit)

        self._system_combo = QComboBox()
        for key, label in [("water", "Water"), ("sanitary", "Sanitary Sewer"),
                           ("storm", "Storm Sewer"), ("other", "Other / Custom")]:
            self._system_combo.addItem(label, key)
        idx = self._system_combo.findData(self._default_system)
        if idx >= 0:
            self._system_combo.setCurrentIndex(idx)
        form.addRow("System tab:", self._system_combo)

        self._geom_combo = QComboBox()
        for label, key in [("Point", "point"), ("Line", "line"), ("Polygon", "polygon")]:
            self._geom_combo.addItem(label, key)
        self._geom_combo.currentIndexChanged.connect(self._on_geom_changed)
        form.addRow("Geometry type:", self._geom_combo)

        self._layer_combo = QComboBox()
        self._layer_combo.addItem("— select layer —", "")
        for lyr in self._gpkg_layers:
            gtype = lyr.get("geom_label", "")
            display = f"{lyr['name']}  [{gtype}]" if gtype else lyr["name"]
            self._layer_combo.addItem(display, lyr["name"])
        self._layer_combo.currentIndexChanged.connect(self._on_layer_changed)
        form.addRow("GIS source layer:", self._layer_combo)

        main.addWidget(gen_grp)

        # ── Symbology ──────────────────────────────────────────────────────────
        sym_grp = QGroupBox("Symbology")
        sym_form = QFormLayout(sym_grp)

        self._cad_layer_edit = QLineEdit()
        self._cad_layer_edit.setPlaceholderText("e.g. GS-VALVE (auto-suggested from name)")
        self._cad_layer_edit.textChanged.connect(self._on_cad_layer_changed)
        sym_form.addRow("CAD layer name:", self._cad_layer_edit)

        color_row = QHBoxLayout()
        self._color_combo = QComboBox()
        for value, label in ACI_COLORS:
            self._color_combo.addItem(label, value)
        self._color_combo.setCurrentIndex(3)   # Cyan default
        self._color_combo.currentIndexChanged.connect(self._on_color_combo_changed)
        color_row.addWidget(self._color_combo)
        self._color_spin = QSpinBox()
        self._color_spin.setRange(1, 255)
        self._color_spin.setValue(4)
        self._color_spin.setToolTip("AutoCAD Color Index (ACI) value, 1–255")
        color_row.addWidget(self._color_spin)
        sym_form.addRow("Line / symbol colour:", color_row)

        # Point options
        self._point_opts = QGroupBox("")
        po_form = QFormLayout(self._point_opts)
        self._shape_combo = QComboBox()
        for s in SYMBOL_SHAPES:
            self._shape_combo.addItem(s.title(), s)
        po_form.addRow("Symbol shape:", self._shape_combo)
        sym_form.addRow(self._point_opts)

        # Line options
        self._line_opts = QGroupBox("")
        lo_form = QVBoxLayout(self._line_opts)
        self._arrow_chk = QCheckBox(
            "Draw an arrow on each line when global direction arrows are enabled.\n"
            "Arrows follow digitized geometry, not verified flow, and use "
            "the same CAD layer and colour as the line."
        )
        lo_form.addWidget(self._arrow_chk)
        sym_form.addRow(self._line_opts)

        self._on_geom_changed(self._geom_combo.currentIndex())
        main.addWidget(sym_grp)

        # ── Attributes ─────────────────────────────────────────────────────────
        attr_grp = QGroupBox("Attributes (role → GIS column)")
        attr_layout = QVBoxLayout(attr_grp)

        self._table = QTableWidget(0, 2)
        self._table.setHorizontalHeaderLabels(["Role name", "GIS column"])
        self._table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self._table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self._table.setMinimumHeight(120)
        attr_layout.addWidget(self._table)

        add_row = QHBoxLayout()
        add_lbl = QLabel("Quick-add role:")
        add_row.addWidget(add_lbl)
        self._role_combo = QComboBox()
        self._role_combo.addItems(COMMON_ROLES)
        add_row.addWidget(self._role_combo)
        add_btn = QPushButton("Add")
        add_btn.setFixedWidth(60)
        add_btn.clicked.connect(lambda: self._add_role(self._role_combo.currentText()))
        add_row.addWidget(add_btn)
        rm_btn = QPushButton("Remove selected")
        rm_btn.setFixedWidth(120)
        rm_btn.clicked.connect(self._remove_selected_role)
        add_row.addWidget(rm_btn)
        add_row.addStretch()
        attr_layout.addLayout(add_row)

        tip = QLabel("Role names become the logical field keys (letters, digits, underscore — "
                     "must start with a letter). Map each role to a column in your source layer; "
                     "leave blank if the layer has no such attribute.")
        tip.setWordWrap(True)
        attr_layout.addWidget(tip)

        main.addWidget(attr_grp)

        # ── Buttons ────────────────────────────────────────────────────────────
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Create Asset")
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        main.addWidget(buttons)

    # ── Slots ──────────────────────────────────────────────────────────────────

    def _on_name_changed(self, text: str):
        if self._cad_layer_edited or self._updating:
            return
        self._updating = True
        self._cad_layer_edit.setText(self._suggest_cad_layer(text))
        self._updating = False

    def _on_cad_layer_changed(self, _text: str):
        if not self._updating:
            self._cad_layer_edited = True

    @staticmethod
    def _suggest_cad_layer(name: str) -> str:
        slug = re.sub(r"[^A-Za-z0-9]+", "-", name.upper()).strip("-")
        return slug[:24]

    def _on_geom_changed(self, _idx):
        geom = self._geom_combo.currentData()
        self._point_opts.setVisible(geom == "point")
        self._line_opts.setVisible(geom == "line")

    def _on_layer_changed(self, _idx):
        name = self._layer_combo.currentData()
        if name:
            self._layer_columns[name] = self._read_columns(name)

    def _read_columns(self, layer_name: str) -> list:
        if not self._gpkg_path or not os.path.isfile(self._gpkg_path):
            return []
        from qgis.core import QgsVectorLayer
        vlayer = QgsVectorLayer(
            f"{self._gpkg_path}|layername={layer_name}", layer_name, "ogr")
        return [f.name() for f in vlayer.fields()] if vlayer.isValid() else []

    def _add_role(self, role: str):
        role = (role or "").strip().lower()
        if not role:
            return
        existing = {self._table.item(r, 0).text()
                    for r in range(self._table.rowCount())}
        if role in existing:
            QMessageBox.information(
                self, "Duplicate Role", f"Role '{role}' is already in the list.")
            return
        r = self._table.rowCount()
        self._table.insertRow(r)
        self._table.setItem(r, 0, QTableWidgetItem(role))
        self._table.setItem(r, 1, QTableWidgetItem(""))

    def _remove_selected_role(self):
        rows = sorted({i.row() for i in self._table.selectedItems()}, reverse=True)
        for r in rows:
            self._table.removeRow(r)

    def _on_color_combo_changed(self, _idx):
        value = self._color_combo.currentData()
        if value is not None and value != self._color_spin.value():
            self._color_spin.setValue(int(value))

    # ── Accept / validation ────────────────────────────────────────────────────

    def _on_accept(self):
        name = self._name_edit.text().strip()
        if not name:
            QMessageBox.warning(self, "Missing Name",
                                "Please give the asset type a name.")
            return

        cad_layer = re.sub(r"\s+", "-", self._cad_layer_edit.text().strip()).upper()
        if not cad_layer:
            QMessageBox.warning(self, "Missing CAD Layer",
                                "Please enter a CAD layer name (e.g. GS-VALVE).")
            return

        roles = []
        for r in range(self._table.rowCount()):
            role_item = self._table.item(r, 0)
            col_item = self._table.item(r, 1)
            if not role_item or not role_item.text().strip():
                continue
            role = role_item.text().strip()
            if not _ROLE_RE.match(role):
                QMessageBox.warning(
                    self, "Invalid Role Name",
                    f"'{role}' is not a valid role name.\nUse letters, digits and "
                    "underscores, starting with a letter.")
                return
            roles.append((role, col_item.text().strip() if col_item else ""))
        if len(roles) != len({r for r, _ in roles}):
            QMessageBox.warning(self, "Duplicate Roles",
                                "Role names must be unique.")
            return

        # Column sanity check against the selected layer (warn only)
        layer_name = self._layer_combo.currentData() or ""
        if layer_name:
            columns = set(self._layer_columns.get(layer_name, []))
            bad = [f"{r} → {c}" for r, c in roles if c and c not in columns]
            if bad:
                QMessageBox.warning(
                    self, "Columns Not Found",
                    "The following GIS columns were not found in the selected layer:\n\n"
                    + "\n".join(bad) +
                    "\n\nYou can still create the asset — unmapped fields will be blank.")

        geom = self._geom_combo.currentData()
        key = make_asset_key(name, self._taken_keys)
        self._result = {
            "key":           key,
            "display_name":  name,
            "system":        self._system_combo.currentData(),
            "geometry_type": geom,
            "cad_layer":     cad_layer,
            "cad_color":     int(self._color_spin.value()),
            "symbol_shape":  (self._shape_combo.currentData()
                              if geom == "point" else ""),
            "arrow_at_end":  bool(self._arrow_chk.isChecked()) if geom == "line" else False,
            "source_layer":  layer_name,
            "fields":        [r for r, _ in roles],
            "field_map":     {r: c for r, c in roles},
        }
        self.accept()

    def get_definition(self) -> dict:
        return getattr(self, "_result", None) or {}
