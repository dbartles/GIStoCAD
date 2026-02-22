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
)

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
                 dashed_vals, abandoned_vals, public_owner_vals, parent=None):
        super().__init__(parent)
        self.asset_def = asset_def
        self.columns = columns
        self._combos: dict = {}

        self.setWindowTitle(f"Field Mapping — {asset_def.display_name}")
        self.setMinimumWidth(480)
        self._build_ui(current_map, dashed_vals, abandoned_vals, public_owner_vals)

    # ── UI ─────────────────────────────────────────────────────────────────────

    def _build_ui(self, current_map, dashed_vals, abandoned_vals, public_owner_vals):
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
