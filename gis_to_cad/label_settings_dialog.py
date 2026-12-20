"""Per-asset label settings using source GeoPackage fields."""
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
    QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMessageBox, QPushButton, QVBoxLayout,
)

from .label_settings import format_custom_label, validate_label_settings


class LabelSettingsDialog(QDialog):
    def __init__(self, asset_def, columns, sample, settings=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Label Settings — {asset_def.display_name}")
        self.setMinimumWidth(520)
        self._columns = list(columns)
        self._sample = sample
        self._build_ui(settings)
        self._update_preview()

    def _build_ui(self, settings):
        layout = QVBoxLayout(self)
        self._mode = QComboBox()
        self._mode.addItem("Use existing default labels", "default")
        self._mode.addItem("Customize labels", "custom")
        self._mode.addItem("No labels", "disabled")
        layout.addWidget(self._mode)

        self._options = QGroupBox("Custom label")
        options_layout = QVBoxLayout(self._options)
        field_row = QHBoxLayout()
        self._available_fields = QComboBox()
        self._available_fields.addItems(self._columns)
        field_row.addWidget(self._available_fields)
        add_btn = QPushButton("Add field")
        add_btn.clicked.connect(self._add_field)
        field_row.addWidget(add_btn)
        options_layout.addLayout(field_row)
        self._selected_fields = QListWidget()
        self._selected_fields.setMinimumHeight(100)
        options_layout.addWidget(self._selected_fields)
        buttons_row = QHBoxLayout()
        for title, handler in (("Move up", self._move_up), ("Move down", self._move_down),
                               ("Remove", self._remove_field)):
            button = QPushButton(title)
            button.clicked.connect(handler)
            buttons_row.addWidget(button)
        options_layout.addLayout(buttons_row)

        form = QFormLayout()
        self._separator = QLineEdit(" ")
        self._prefix = QLineEdit()
        self._suffix = QLineEdit()
        form.addRow("Separator:", self._separator)
        form.addRow("Prefix:", self._prefix)
        form.addRow("Suffix:", self._suffix)
        self._use_default_height = QCheckBox("Use global label height")
        self._use_default_height.setChecked(True)
        form.addRow("Text height:", self._use_default_height)
        self._height = QDoubleSpinBox()
        self._height.setRange(0.001, 10000.0)
        self._height.setDecimals(3)
        self._height.setValue(1.0)
        self._height.setSuffix(" coordinate units")
        form.addRow("Override height:", self._height)
        self._include_abandoned = QCheckBox("Include abandoned features")
        form.addRow("", self._include_abandoned)
        options_layout.addLayout(form)
        layout.addWidget(self._options)

        self._preview = QLabel()
        self._preview.setTextFormat(Qt.PlainText)
        self._preview.setWordWrap(True)
        self._preview.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self._preview)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        for name in (settings or {}).get("fields", []):
            self._insert_field(name)
        if settings and settings.get("mode") == "custom":
            self._separator.setText(settings.get("separator", " "))
            self._prefix.setText(settings.get("prefix", ""))
            self._suffix.setText(settings.get("suffix", ""))
            height = settings.get("height")
            self._use_default_height.setChecked(height is None)
            if height is not None and isinstance(height, (int, float)) and height > 0:
                self._height.setValue(height)
            self._include_abandoned.setChecked(settings.get("include_abandoned", False))
        mode = (settings or {}).get("mode", "default")
        idx = self._mode.findData(mode)
        self._mode.setCurrentIndex(idx if idx >= 0 else 0)
        self._mode.currentIndexChanged.connect(self._update_preview)
        self._use_default_height.toggled.connect(self._update_preview)
        self._include_abandoned.toggled.connect(self._update_preview)
        self._height.valueChanged.connect(self._update_preview)
        for edit in (self._separator, self._prefix, self._suffix):
            edit.textChanged.connect(self._update_preview)
        self._selected_fields.model().rowsInserted.connect(self._update_preview)
        self._selected_fields.model().rowsRemoved.connect(self._update_preview)

    def _insert_field(self, name):
        item = QListWidgetItem(name if name in self._columns else f"{name} (missing)")
        item.setData(Qt.UserRole, name)
        self._selected_fields.addItem(item)

    def _add_field(self):
        name = self._available_fields.currentText()
        if name:
            self._insert_field(name)

    def _remove_field(self):
        row = self._selected_fields.currentRow()
        if row >= 0:
            self._selected_fields.takeItem(row)

    def _move_up(self):
        self._move_field(-1)

    def _move_down(self):
        self._move_field(1)

    def _move_field(self, step):
        row = self._selected_fields.currentRow()
        target = row + step
        if row >= 0 and 0 <= target < self._selected_fields.count():
            item = self._selected_fields.takeItem(row)
            self._selected_fields.insertItem(target, item)
            self._selected_fields.setCurrentRow(target)

    def get_settings(self):
        mode = self._mode.currentData()
        if mode == "default":
            return None
        if mode == "disabled":
            return {"mode": "disabled"}
        return {
            "mode": "custom",
            "fields": [self._selected_fields.item(i).data(Qt.UserRole)
                       for i in range(self._selected_fields.count())],
            "separator": self._separator.text(),
            "prefix": self._prefix.text(),
            "suffix": self._suffix.text(),
            "height": None if self._use_default_height.isChecked() else self._height.value(),
            "include_abandoned": self._include_abandoned.isChecked(),
        }

    def _update_preview(self, *_args):
        custom = self._mode.currentData() == "custom"
        self._options.setEnabled(custom)
        self._height.setEnabled(custom and not self._use_default_height.isChecked())
        if not custom:
            self._preview.setText("Using existing default labels." if self._mode.currentData() == "default"
                                  else "Labels are disabled for this asset.")
            return
        settings = self.get_settings()
        errors = validate_label_settings(settings, self._columns)
        if errors:
            self._preview.setText("Check settings: " + " ".join(errors))
        elif self._sample is None:
            self._preview.setText("Preview unavailable: the layer has no sample feature.")
        else:
            text = format_custom_label(settings, lambda name: self._sample.get(name))
            self._preview.setText("Example: " + (text if text else "(empty label)"))

    def accept(self):
        errors = validate_label_settings(self.get_settings(), self._columns)
        if errors:
            QMessageBox.warning(self, "Invalid Label Settings", "\n".join(errors))
            return
        super().accept()
