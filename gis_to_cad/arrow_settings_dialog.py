"""Per-asset arrow-size override dialog."""
from qgis.PyQt.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
    QLabel, QVBoxLayout,
)

from .arrow_settings import MAX_ARROW_SIZE, MIN_ARROW_SIZE


class ArrowSizeDialog(QDialog):
    def __init__(self, asset_def, global_size, size=None, parent=None):
        super().__init__(parent)
        self._global_size = dict(global_size)
        self.setWindowTitle(f"Arrow Size — {asset_def.display_name}")
        layout = QVBoxLayout(self)
        note = QLabel(
            "Dimensions are in drawing coordinate units. Width is the full "
            "arrowhead base width. This controls size only; arrows must also "
            "be enabled using the global direction setting."
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        self._inherit = QCheckBox("Use global arrow size")
        self._inherit.setChecked(size is None)
        layout.addWidget(self._inherit)
        form = QFormLayout()
        self._length = self._size_spin()
        self._width = self._size_spin()
        effective = size if size is not None else global_size
        self._length.setValue(effective['length'])
        self._width.setValue(effective['width'])
        form.addRow("Length (tip to base):", self._length)
        form.addRow("Width (full base):", self._width)
        layout.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._inherit.toggled.connect(self._update_enabled)
        self._update_enabled()

    @staticmethod
    def _size_spin():
        spin = QDoubleSpinBox()
        spin.setDecimals(4)
        spin.setRange(MIN_ARROW_SIZE, MAX_ARROW_SIZE)
        spin.setSuffix(" coordinate units")
        return spin

    def _update_enabled(self):
        custom = not self._inherit.isChecked()
        self._length.setEnabled(custom)
        self._width.setEnabled(custom)
        if not custom:
            self._length.setValue(self._global_size['length'])
            self._width.setValue(self._global_size['width'])

    def get_size(self):
        if self._inherit.isChecked():
            return None
        return {'length': self._length.value(), 'width': self._width.value()}
