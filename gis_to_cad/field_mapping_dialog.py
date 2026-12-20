"""
field_mapping_dialog.py — Per-Asset Field Mapping Dialog
==========================================================
Opened when the user clicks "Map Fields…" for any asset row.
Lets the user map each logical field role to a GeoPackage column name,
and configure the symbolization rules (private, abandoned, ownership).
"""

from qgis.PyQt.QtWidgets import (
    QDialog, QVBoxLayout, QFormLayout, QGroupBox,
    QLabel, QComboBox, QLineEdit, QDialogButtonBox, QScrollArea, QWidget,
    QListWidget, QListWidgetItem, QMessageBox, QDoubleSpinBox,
)
from qgis.PyQt.QtCore import Qt

NOT_USED = "(not used)"


class FieldMappingDialog(QDialog):
    """
    Parameters
    ----------
    asset_def         : AssetTypeDef
    columns           : list[str]   column names in the selected layer
    current_map       : dict        { logical_key: column_name }
    dashed_vals       : list[str]   LIFESTATUS values → private / dashed
    abandoned_vals    : list[str]   LIFESTATUS values → abandoned / grey
    public_owner_vals : list[str]   OWNERSHIP values that mean public
    parent            : QWidget
    """

    def __init__(self, asset_def, columns, current_map,
                 dashed_vals, abandoned_vals, public_owner_vals, parent=None,
                 rotation_settings=None, attribute_settings=None):
        super().__init__(parent)
        self.asset_def = asset_def
        self.columns = columns
        self._combos: dict = {}

        self.setWindowTitle(f"Field Mapping — {asset_def.display_name}")
        self.setMinimumWidth(480)
        self._build_ui(current_map, dashed_vals, abandoned_vals, public_owner_vals,
                       rotation_settings, attribute_settings)

    # ── UI ─────────────────────────────────────────────────────────────────────

    def _build_ui(self, current_map, dashed_vals, abandoned_vals, public_owner_vals,
                  rotation_settings, attribute_settings):
        layout = QVBoxLayout(self)

        # ── Field mapping form ─────────────────────────────────────────────────
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        inner = QWidget()
        form = QFormLayout(inner)
        form.setRowWrapPolicy(QFormLayout.WrapLongRows)
        scroll.setWidget(inner)
        layout.addWidget(scroll)

        for field_def in self.asset_def.fields:
            combo = QComboBox()
            combo.addItem(NOT_USED)
            for col in self.columns:
                combo.addItem(col)

            mapped = current_map.get(field_def.key, field_def.default_col)
            idx = combo.findText(mapped)
            combo.setCurrentIndex(idx if idx >= 0 else 0)

            lbl_text = field_def.display_name + ("  *" if field_def.required else "")
            lbl = QLabel(lbl_text)
            lbl.setToolTip(field_def.description)
            form.addRow(lbl, combo)
            self._combos[field_def.key] = combo

        self._rotation_group = None
        if self.asset_def.geometry_type == "point":
            self._rotation_group = QGroupBox("Rotate point symbols from a GIS field")
            self._rotation_group.setCheckable(True)
            self._rotation_group.setChecked(rotation_settings is not None)
            rotation_form = QFormLayout(self._rotation_group)
            self._rotation_field = QComboBox()
            self._rotation_field.addItem("— select field —", "")
            for column in self.columns:
                self._rotation_field.addItem(column, column)
            old_field = (rotation_settings or {}).get("field", "")
            if old_field and old_field not in self.columns:
                self._rotation_field.addItem(f"{old_field} (missing)", old_field)
            index = self._rotation_field.findData(old_field)
            self._rotation_field.setCurrentIndex(index if index >= 0 else 0)
            rotation_form.addRow("Rotation field (degrees):", self._rotation_field)
            self._rotation_convention = QComboBox()
            for label, key in (("Counterclockwise from east (CAD)", "ccw_east"),
                               ("Clockwise from north (compass)", "cw_north"),
                               ("Clockwise from east", "cw_east"),
                               ("Counterclockwise from north", "ccw_north")):
                self._rotation_convention.addItem(label, key)
            old_convention = (rotation_settings or {}).get("convention", "ccw_east")
            index = self._rotation_convention.findData(old_convention)
            self._rotation_convention.setCurrentIndex(index if index >= 0 else 0)
            rotation_form.addRow("Angle convention:", self._rotation_convention)
            self._rotation_base_angle = QDoubleSpinBox()
            self._rotation_base_angle.setRange(-360.0, 360.0)
            self._rotation_base_angle.setDecimals(2)
            self._rotation_base_angle.setSuffix("°")
            self._rotation_base_angle.setValue((rotation_settings or {}).get("base_angle", 0.0))
            self._rotation_base_angle.setToolTip(
                "Direction of the unrotated CAD symbol, measured counterclockwise from east: "
                "east = 0°, north = 90°. The source angle targets this reference direction.")
            rotation_form.addRow("Unrotated symbol reference:", self._rotation_base_angle)
            help_text = QLabel("Set the symbol's unrotated reference (east 0°, north 90°). "
                               "Blank or invalid source values use 0° CAD rotation and are reported.")
            help_text.setWordWrap(True)
            rotation_form.addRow(help_text)
            form.addRow(self._rotation_group)

        self._attribute_group = QGroupBox("Embed GIS attributes in DXF (XDATA)")
        self._attribute_group.setCheckable(True)
        self._attribute_group.setChecked(attribute_settings is not None)
        attr_form = QFormLayout(self._attribute_group)
        attr_note = QLabel("Off by default. Embedded data may be sensitive and may not appear in a CAD Properties panel.")
        attr_note.setWordWrap(True)
        attr_form.addRow(attr_note)
        self._attribute_mode = QComboBox()
        self._attribute_mode.addItem("Selected fields", "selected")
        self._attribute_mode.addItem("All source fields", "all")
        mode = (attribute_settings or {}).get("mode", "selected")
        index = self._attribute_mode.findData(mode)
        self._attribute_mode.setCurrentIndex(index if index >= 0 else 0)
        attr_form.addRow("Fields to embed:", self._attribute_mode)
        self._attribute_fields = QListWidget()
        self._attribute_fields.setMinimumHeight(100)
        selected = (attribute_settings or {}).get("fields", [])
        names = list(self.columns) + [name for name in selected if name not in self.columns]
        for name in names:
            item = QListWidgetItem(name if name in self.columns else f"{name} (missing)")
            item.setData(Qt.UserRole, name)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if name in selected else Qt.Unchecked)
            self._attribute_fields.addItem(item)
        attr_form.addRow(self._attribute_fields)
        self._attribute_mode.currentIndexChanged.connect(self._update_attribute_fields)
        self._attribute_group.toggled.connect(self._update_attribute_fields)
        self._update_attribute_fields()
        form.addRow(self._attribute_group)

        # ── Symbolization rules ────────────────────────────────────────────────
        has_lifestatus = any(f.key == "lifestatus" for f in self.asset_def.fields)
        has_ownership  = any(f.key == "ownership"  for f in self.asset_def.fields)

        if has_lifestatus or has_ownership:
            grp = QGroupBox("Symbolization Rules")
            grp_form = QFormLayout(grp)

            if has_ownership:
                self._owner_edit = QLineEdit(", ".join(public_owner_vals))
                self._owner_edit.setToolTip(
                    "OWNERSHIP values that indicate a publicly-owned asset.\n"
                    "Assets with any other ownership value render as dashed (private)."
                )
                grp_form.addRow(QLabel("Public ownership values:"), self._owner_edit)
            else:
                self._owner_edit = None

            if has_lifestatus:
                self._dashed_edit = QLineEdit(", ".join(dashed_vals))
                self._dashed_edit.setToolTip(
                    "LIFESTATUS values that render the asset as a dashed line.\n"
                    "Typically: Private. Ownership field (above) also controls dashing."
                )
                grp_form.addRow(QLabel("Private / dashed status values:"), self._dashed_edit)

                self._abandoned_edit = QLineEdit(", ".join(abandoned_vals))
                self._abandoned_edit.setToolTip(
                    "LIFESTATUS values that render the asset as abandoned (grey, dashed).\n"
                    "Abandoned takes priority over the private/dashed rule above."
                )
                grp_form.addRow(QLabel("Abandoned status values:"), self._abandoned_edit)
            else:
                self._dashed_edit = None
                self._abandoned_edit = None

            layout.addWidget(grp)

        else:
            self._owner_edit = None
            self._dashed_edit = None
            self._abandoned_edit = None

        # ── OK / Cancel ────────────────────────────────────────────────────────
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _update_attribute_fields(self, *_args):
        self._attribute_fields.setEnabled(self._attribute_group.isChecked()
                                          and self._attribute_mode.currentData() == "selected")

    def get_rotation_settings(self):
        if self._rotation_group is None or not self._rotation_group.isChecked():
            return None
        return {"field": self._rotation_field.currentData() or "",
                "convention": self._rotation_convention.currentData(),
                "base_angle": self._rotation_base_angle.value()}

    def get_attribute_settings(self):
        if not self._attribute_group.isChecked():
            return None
        mode = self._attribute_mode.currentData()
        if mode == "all":
            return {"mode": "all"}
        fields = [self._attribute_fields.item(i).data(Qt.UserRole)
                  for i in range(self._attribute_fields.count())
                  if self._attribute_fields.item(i).checkState() == Qt.Checked]
        return {"mode": "selected", "fields": fields}

    def accept(self):
        from .interoperability import validate_attribute_settings, validate_rotation_settings
        errors = (validate_rotation_settings(self.get_rotation_settings(), self.columns) +
                  validate_attribute_settings(self.get_attribute_settings(), self.columns))
        if errors:
            QMessageBox.warning(self, "Invalid GIS Settings", "\n".join(errors))
            return
        super().accept()

    # ── Result accessors ───────────────────────────────────────────────────────

    def get_field_map(self) -> dict:
        return {
            key: ("" if combo.currentText() == NOT_USED else combo.currentText())
            for key, combo in self._combos.items()
        }

    def get_dashed_vals(self) -> list:
        if self._dashed_edit is None:
            return []
        return [v.strip() for v in self._dashed_edit.text().split(",") if v.strip()]

    def get_abandoned_vals(self) -> list:
        if self._abandoned_edit is None:
            return []
        return [v.strip() for v in self._abandoned_edit.text().split(",") if v.strip()]

    def get_public_owner_vals(self) -> list:
        if self._owner_edit is None:
            return []
        return [v.strip() for v in self._owner_edit.text().split(",") if v.strip()]
