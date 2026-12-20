"""Regression tests for global and per-asset arrow size settings."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from support import MemorySettings, close_without_prompt

from gis_to_cad.arrow_settings import default_arrow_size, validate_arrow_size


class ArrowSizeValidationTests(unittest.TestCase):
    def test_validation_and_legacy_dimensions(self):
        self.assertEqual(default_arrow_size(2), {'length': 3.0, 'width': 2.4})
        self.assertEqual(validate_arrow_size(None), [])
        self.assertEqual(validate_arrow_size({'length': 4, 'width': 2}), [])
        for size in ({}, {'length': 0, 'width': 1}, {'length': 1, 'width': -1},
                     {'length': True, 'width': 1}, {'length': float('nan'), 'width': 1},
                     {'length': 10**500, 'width': 1}, 'invalid'):
            with self.subTest(size=str(size)[:30]):
                self.assertTrue(validate_arrow_size(size))


class ArrowSizeIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        try:
            from qgis.core import QgsApplication
            from osgeo import ogr
            import ezdxf
        except ImportError as exc:
            raise unittest.SkipTest(f'QGIS, GDAL and ezdxf required: {exc}')
        cls.ogr = ogr
        cls.ezdxf = ezdxf
        cls.app = QgsApplication.instance()
        if cls.app is None:
            cls.app = QgsApplication([], False)
            cls.app.initQgis()

    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.folder = Path(self.tempdir.name)
        self.gpkg = self.folder / 'source.gpkg'
        ds = self.ogr.GetDriverByName('GPKG').CreateDataSource(str(self.gpkg))
        layer = ds.CreateLayer('pipes', geom_type=self.ogr.wkbLineString)
        feature = self.ogr.Feature(layer.GetLayerDefn())
        geom = self.ogr.Geometry(self.ogr.wkbLineString)
        geom.AddPoint_2D(0, 0)
        geom.AddPoint_2D(20, 0)
        feature.SetGeometry(geom)
        layer.CreateFeature(feature)
        feature = geom = layer = ds = None
        self.asset = {'enabled': True, 'layer_name': 'pipes', 'field_map': {}}
        self.custom = {'key': 'custom_pipe', 'display_name': 'Custom Pipe',
                       'system': 'water', 'geometry_type': 'line', 'cad_layer': 'C-PIPE',
                       'cad_color': 4, 'fields': [], 'arrow_at_end': True,
                       'source_layer': 'pipes'}

    def export(self, assets, size=None, label_height=1.0, direction='forward', custom=None):
        from gis_to_cad.dxf_exporter import export_to_dxf
        output = self.folder / 'arrows.dxf'
        cfg = {'gpkg_path': str(self.gpkg), 'output_path': str(output), 'dxf_units': 6,
               'label_height': label_height, 'arrow_min_length': 1,
               'arrow_direction': direction, 'arrow_size': size,
               'assets': assets, 'custom_assets': custom or []}
        warnings = export_to_dxf(cfg)
        return self.ezdxf.readfile(output), warnings

    def assert_arrow_size(self, doc, layer, length, width, reverse=False):
        arrows = [e for e in doc.modelspace().query(f'LWPOLYLINE[layer=="{layer}"]') if e.closed]
        self.assertEqual(len(arrows), 1)
        tip, base_a, base_b = arrows[0].get_points('xy')
        self.assertAlmostEqual(tip[0], 0 if reverse else 20)
        self.assertAlmostEqual(base_a[0] - tip[0], length if reverse else -length)
        self.assertAlmostEqual(abs(base_a[1] - base_b[1]), width)

    def test_legacy_global_size_and_independent_custom_size(self):
        doc, warnings = self.export({'water_main': self.asset}, label_height=2)
        self.assertEqual(warnings, [])
        self.assert_arrow_size(doc, 'WM-PIPE-PUB', 3.0, 2.4)
        for label_height in (1.0, 4.0):
            doc, warnings = self.export({'water_main': self.asset},
                                        size={'length': 4, 'width': 2},
                                        label_height=label_height, direction='reverse')
            self.assertEqual(warnings, [])
            self.assert_arrow_size(doc, 'WM-PIPE-PUB', 4, 2, reverse=True)

    def test_per_asset_overrides_global_for_builtin_and_custom(self):
        assets = {'water_main': {**self.asset, 'arrow_size': {'length': 5, 'width': 3}},
                  'storm_main': self.asset,
                  'custom_pipe': {**self.asset, 'arrow_size': {'length': 2, 'width': 0.5}}}
        doc, warnings = self.export(assets, size={'length': 4, 'width': 2}, custom=[self.custom])
        self.assertEqual(warnings, [])
        self.assert_arrow_size(doc, 'WM-PIPE-PUB', 5, 3)
        self.assert_arrow_size(doc, 'SW-PIPE-PUB', 4, 2)
        self.assert_arrow_size(doc, 'C-PIPE-PUB', 2, 0.5)
        off, _ = self.export(assets, size={'length': 4, 'width': 2}, direction='off', custom=[self.custom])
        self.assertFalse(any(entity.closed for entity in off.modelspace().query('LWPOLYLINE')))
        not_opted_in = {**self.custom, 'arrow_at_end': False}
        doc, _ = self.export({'custom_pipe': assets['custom_pipe']},
                             size={'length': 4, 'width': 2}, custom=[not_opted_in])
        self.assertFalse(any(entity.closed for entity in doc.modelspace().query('LWPOLYLINE')))

    def test_invalid_sizes_warn_and_disable_only_affected_arrows(self):
        assets = {'water_main': self.asset,
                  'storm_main': {**self.asset, 'arrow_size': {'length': 5, 'width': 3}}}
        doc, warnings = self.export(assets, size={'length': 0, 'width': 1})
        self.assertIn('Global arrow size invalid', warnings[0])
        self.assertFalse(any(e.closed for e in doc.modelspace().query('LWPOLYLINE[layer=="WM-PIPE-PUB"]')))
        self.assert_arrow_size(doc, 'SW-PIPE-PUB', 5, 3)
        doc, warnings = self.export({'water_main': {**self.asset, 'arrow_size': {'length': -1, 'width': 2}}})
        self.assertIn('arrows disabled', warnings[0])
        self.assertFalse(any(e.closed for e in doc.modelspace().query('LWPOLYLINE')))

    def test_global_and_asset_sizes_save_load_and_enter_export_config(self):
        from gis_to_cad.main_dialog import MainDialog
        dialog = MainDialog(settings=MemorySettings())
        dialog._gpkg_edit.setText(str(self.gpkg))
        dialog._on_gpkg_changed()
        dialog._arrow_size_mode.setCurrentIndex(dialog._arrow_size_mode.findData('custom'))
        dialog._arrow_length.setValue(4)
        dialog._arrow_width.setValue(2)
        dialog._arrow_direction.setCurrentIndex(dialog._arrow_direction.findData('forward'))
        dialog._lbl_height.setValue(3)
        self.assertEqual(dialog._get_global_arrow_size(), {'length': 4, 'width': 2})
        dialog._asset_rows['water_main'].load_from_dict({**self.asset, 'arrow_size': {'length': 5, 'width': 3}})
        dialog._add_custom_asset(self.custom)
        dialog._asset_rows['custom_pipe'].load_from_dict({**self.asset, 'arrow_size': {'length': 2, 'width': 0.5}})
        path = self.folder / 'settings.json'
        with patch('gis_to_cad.main_dialog.QFileDialog.getSaveFileName', return_value=(str(path), '')):
            dialog._save_config()
        data = json.loads(path.read_text())
        self.assertEqual(data['arrow_size'], {'length': 4, 'width': 2})
        self.assertEqual(data['assets']['water_main']['arrow_size'], {'length': 5, 'width': 3})
        loaded = MainDialog(settings=MemorySettings())
        with patch('gis_to_cad.main_dialog.QFileDialog.getOpenFileName', return_value=(str(path), '')):
            loaded._load_config()
        self.assertEqual(loaded._get_global_arrow_size(), {'length': 4, 'width': 2})
        self.assertEqual(loaded._asset_rows['water_main'].get_arrow_size(), {'length': 5, 'width': 3})
        self.assertEqual(loaded._asset_rows['custom_pipe'].get_arrow_size(), {'length': 2, 'width': 0.5})
        loaded._out_edit.setText(str(self.folder / 'out.dxf'))
        with patch('gis_to_cad.main_dialog.ExportWorker') as worker:
            worker.return_value.isRunning.return_value = False
            loaded._start_export()
        cfg = worker.call_args.args[0]
        self.assertEqual(cfg['arrow_size'], {'length': 4, 'width': 2})
        self.assertEqual(cfg['assets']['custom_pipe']['arrow_size'], {'length': 2, 'width': 0.5})
        worker.return_value.start.assert_called_once()
        close_without_prompt(dialog)
        close_without_prompt(loaded)

    def test_old_profiles_use_legacy_size_and_invalid_profile_is_rejected(self):
        from gis_to_cad.main_dialog import MainDialog
        dialog = MainDialog(settings=MemorySettings())
        dialog._arrow_size_mode.setCurrentIndex(dialog._arrow_size_mode.findData('custom'))
        dialog._arrow_length.setValue(10)
        dialog._apply_config({'label_height': 2, 'arrow_direction': 'off', 'assets': {}})
        self.assertIsNone(dialog._get_global_arrow_size())
        self.assertAlmostEqual(dialog._arrow_length.value(), 3)
        self.assertAlmostEqual(dialog._arrow_width.value(), 2.4)
        dialog._mark_clean()
        path = self.folder / 'bad.json'
        path.write_text(json.dumps({'arrow_size': {'length': -1, 'width': 2},
                                    'output_path': 'not-applied.dxf', 'assets': {}}))
        with patch('gis_to_cad.main_dialog.QFileDialog.getOpenFileName', return_value=(str(path), '')), \
             patch('gis_to_cad.main_dialog.QMessageBox.warning') as warning:
            dialog._load_config()
        warning.assert_called_once()
        self.assertNotEqual(dialog._out_edit.text(), 'not-applied.dxf')
        close_without_prompt(dialog)

    def test_invalid_asset_size_is_blocked_before_gui_export(self):
        from gis_to_cad.main_dialog import MainDialog
        dialog = MainDialog(settings=MemorySettings())
        dialog._gpkg_edit.setText(str(self.gpkg))
        dialog._on_gpkg_changed()
        dialog._out_edit.setText(str(self.folder / 'out.dxf'))
        dialog._asset_rows['water_main'].load_from_dict(
            {**self.asset, 'arrow_size': {'length': 0, 'width': 1}})
        with patch('gis_to_cad.main_dialog.ExportWorker') as worker, \
             patch('gis_to_cad.main_dialog.QMessageBox.warning') as warning:
            dialog._start_export()
        worker.assert_not_called()
        self.assertIn('Arrow length', warning.call_args.args[2])
        close_without_prompt(dialog)

    def test_asset_button_passes_effective_global_size_to_editor(self):
        from gis_to_cad.main_dialog import MainDialog
        dialog = MainDialog(settings=MemorySettings())
        dialog._gpkg_edit.setText(str(self.gpkg))
        dialog._on_gpkg_changed()
        row = dialog._asset_rows['water_main']
        row.set_layer_name('pipes')
        self.assertTrue(row._arrow_size_btn.isEnabled())
        dialog._lbl_height.setValue(2)
        with patch('gis_to_cad.arrow_settings_dialog.ArrowSizeDialog') as editor:
            editor.Accepted = 1
            editor.return_value.exec_.return_value = 1
            editor.return_value.get_size.return_value = {'length': 5, 'width': 2}
            row._open_arrow_size_dialog()
        self.assertEqual(editor.call_args.args[1], {'length': 3.0, 'width': 2.4})
        self.assertEqual(row.get_arrow_size(), {'length': 5, 'width': 2})
        self.assertFalse(dialog._asset_rows['water_valve']._arrow_size_btn.isEnabled())
        close_without_prompt(dialog)

    def test_per_asset_dialog_inheritance_and_editing(self):
        from gis_to_cad.arrow_settings_dialog import ArrowSizeDialog
        from gis_to_cad.asset_config import ASSET_REGISTRY
        asset = next(a for a in ASSET_REGISTRY if a.key == 'water_main')
        dialog = ArrowSizeDialog(asset, {'length': 4, 'width': 2})
        self.assertIsNone(dialog.get_size())
        dialog._inherit.setChecked(False)
        dialog._length.setValue(6)
        dialog._width.setValue(3)
        self.assertEqual(dialog.get_size(), {'length': 6, 'width': 3})
        dialog._inherit.setChecked(True)
        self.assertIsNone(dialog.get_size())
        self.assertEqual(dialog._length.value(), 4)
        self.assertEqual(dialog._width.value(), 2)
        close_without_prompt(dialog)


if __name__ == '__main__':
    unittest.main()
