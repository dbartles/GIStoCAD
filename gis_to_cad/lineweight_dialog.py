"""Global and per-asset CAD layer lineweight settings."""
from copy import deepcopy

from qgis.PyQt.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QGroupBox,
    QLabel, QPushButton, QVBoxLayout,
)

from .lineweight_settings import CAD_DEFAULT, LINEWEIGHT_CATEGORIES, VALID_LINEWEIGHTS


_LABELS = {
    'active': 'Active public lines / symbols:',
    'private': 'Private lines:',
    'abandoned': 'Abandoned lines / symbols:',
    'labels': 'Label layers:',
}


class LineweightDialog(QDialog):
    def __init__(self, assets, global_settings=None, overrides=None, parent=None):
        """assets is a list of (key, display name, system, geometry type)."""
        super().__init__(parent)
        self.setWindowTitle('CAD Lineweights')
        self.setMinimumWidth(540)
        self._assets = {key: geometry for key, _, _, geometry in assets}
        self._overrides = deepcopy(overrides or {})
        self._last_key = None
        layout = QVBoxLayout(self)
        note = QLabel('Lineweights are plotted thicknesses in millimetres, not pipe widths. '
                      'CAD plot styles and viewer settings can override their appearance.')
        note.setWordWrap(True)
        layout.addWidget(note)

        group = QGroupBox('Global defaults')
        form = QFormLayout(group)
        self._global = {}
        for category in LINEWEIGHT_CATEGORIES:
            combo = self._make_combo(override=False)
            form.addRow(_LABELS[category], combo)
            self._global[category] = combo
        self._set_combos(self._global, global_settings)
        preset = QPushButton('Use suggested starting point (0.25 / 0.18 mm)')
        preset.setToolTip('Example only; not a prescribed municipal CAD standard.')
        preset.clicked.connect(self._apply_suggested)
        form.addRow('', preset)
        layout.addWidget(group)

        group = QGroupBox('Per-asset overrides')
        form = QFormLayout(group)
        self._asset_combo = QComboBox()
        for key, name, system, _geometry in assets:
            self._asset_combo.addItem(f'{system.title()} — {name}', key)
        form.addRow('Asset type:', self._asset_combo)
        self._override = {}
        for category in LINEWEIGHT_CATEGORIES:
            combo = self._make_combo(override=True)
            form.addRow(_LABELS[category], combo)
            self._override[category] = combo
        layout.addWidget(group)
        self._asset_combo.currentIndexChanged.connect(self._on_asset_changed)
        self._on_asset_changed()

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    @staticmethod
    def _make_combo(override):
        combo = QComboBox()
        combo.addItem('Use global setting' if override else 'CAD default', None)
        if override:
            combo.addItem('CAD default', CAD_DEFAULT)
        for value in VALID_LINEWEIGHTS:
            combo.addItem(f'{value / 100:.2f} mm' + (' (hairline)' if value == 0 else ''), value)
        return combo

    @staticmethod
    def _set_combos(combos, settings):
        for category, combo in combos.items():
            value = (settings or {}).get(category)
            idx = combo.findData(value)
            combo.setCurrentIndex(idx if idx >= 0 else 0)

    @staticmethod
    def _collect(combos):
        settings = {category: combo.currentData() for category, combo in combos.items()
                    if combo.currentData() is not None}
        return settings or None

    def _apply_suggested(self):
        # A convenient example only; individual municipalities may differ.
        self._set_combos(self._global, {'active': 25, 'private': 25,
                                       'abandoned': 18, 'labels': 18})

    def _store_current(self):
        if self._last_key is not None:
            self._overrides[self._last_key] = self._collect(self._override)

    def _on_asset_changed(self, *_args):
        self._store_current()
        key = self._asset_combo.currentData()
        self._last_key = key
        self._set_combos(self._override, self._overrides.get(key))
        self._override['private'].setEnabled(self._assets.get(key) == 'line')

    def get_settings(self):
        self._store_current()
        return self._collect(self._global), deepcopy(self._overrides)
