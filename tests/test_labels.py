"""Label customization, saved profiles and DXF regression tests."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from support import MemorySettings, close_without_prompt

from gis_to_cad.label_settings import format_custom_label, validate_label_settings


class LabelFormattingTests(unittest.TestCase):
    def test_null_empty_zero_and_separators(self):
        from qgis.PyQt.QtCore import QVariant
        settings = {'mode': 'custom', 'fields': ['a', 'b', 'c'],
                    'separator': ' / ', 'prefix': 'Pipe ', 'suffix': ' mm'}
        values = {'a': QVariant(), 'b': 0, 'c': ' PVC '}
        self.assertEqual(format_custom_label(settings, values.get), 'Pipe 0 / PVC mm')
        self.assertEqual(format_custom_label(settings, lambda name: None), '')
        self.assertEqual(format_custom_label(settings, lambda name: 'NULL'),
                         'Pipe NULL / NULL / NULL mm')
        self.assertEqual(format_custom_label({'fields': [], 'prefix': 'FIXED'}, lambda _: None),
                         'FIXED')

    def test_validation_reports_missing_and_invalid_settings(self):
        self.assertEqual(validate_label_settings(None, []), [])
        self.assertEqual(validate_label_settings({'mode': 'disabled'}, []), [])
        for settings in ({'mode': 'custom', 'fields': ['missing']},
                         {'mode': 'custom', 'fields': [], 'height': 0},
                         {'mode': 'custom', 'fields': ['ok'], 'height': float('nan')},
                         {'mode': 'custom', 'fields': ['ok'], 'prefix': 123},
                         {'mode': 'invalid'}):
            with self.subTest(settings=settings):
                self.assertTrue(validate_label_settings(settings, ['ok']))


class LabelIntegrationTests(unittest.TestCase):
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
        for name, geom_type in (('pipes', self.ogr.wkbLineString),
                                ('points', self.ogr.wkbPoint)):
            layer = ds.CreateLayer(name, geom_type=geom_type)
            for field in ('SIZE', 'MAT', 'STATUS', 'NAME'):
                layer.CreateField(self.ogr.FieldDefn(field, self.ogr.OFTString))
            records = [('300', 'PVC', 'Active', 'A'), ('400', 'DI', 'Abandoned', 'B'),
                       (None, 'CI', 'Active', 'C'), (None, None, 'Active', 'D')]
            for i, values in enumerate(records):
                feature = self.ogr.Feature(layer.GetLayerDefn())
                for field, value in zip(('SIZE', 'MAT', 'STATUS', 'NAME'), values):
                    if value is not None:
                        feature.SetField(field, value)
                geom = self.ogr.Geometry(geom_type)
                if name == 'pipes':
                    geom.AddPoint_2D(0, i * 10)
                    geom.AddPoint_2D(20, i * 10)
                else:
                    geom.AddPoint_2D(30, i * 10)
                feature.SetGeometry(geom)
                layer.CreateFeature(feature)
            feature = geom = layer = None
        ds = None
        self.pipe = {'enabled': True, 'layer_name': 'pipes',
                     'field_map': {'diameter': 'SIZE', 'material': 'MAT', 'lifestatus': 'STATUS'},
                     'abandoned_vals': ['Abandoned']}
        self.point = {'enabled': True, 'layer_name': 'points',
                      'field_map': {'lifestatus': 'STATUS', 'assetid': 'NAME'},
                      'abandoned_vals': ['Abandoned']}
        self.custom_label = {'mode': 'custom', 'fields': ['MAT', 'SIZE'],
                             'separator': ' / ', 'prefix': 'Pipe ', 'suffix': ' mm',
                             'height': 3.5, 'include_abandoned': True}

    def export(self, assets, custom_assets=None, direction='off'):
        from gis_to_cad.dxf_exporter import export_to_dxf
        output = self.folder / 'labels.dxf'
        cfg = {'gpkg_path': str(self.gpkg), 'output_path': str(output), 'dxf_units': 6,
               'label_height': 1.0, 'arrow_min_length': 1.0, 'arrow_direction': direction,
               'assets': assets, 'custom_assets': custom_assets or []}
        warnings = export_to_dxf(cfg)
        return self.ezdxf.readfile(output), warnings

    def test_custom_line_labels_height_nulls_and_abandoned(self):
        asset = {**self.pipe, 'label_settings': self.custom_label}
        doc, warnings = self.export({'water_main': asset})
        self.assertEqual(warnings, [])
        labels = list(doc.modelspace().query('TEXT[layer=="WM-PIPE-LBL"]'))
        self.assertEqual([e.dxf.text for e in labels],
                         ['Pipe PVC / 300 mm', 'Pipe DI / 400 mm', 'Pipe CI mm'])
        self.assertTrue(all(e.dxf.height == 3.5 for e in labels))
        self.assertAlmostEqual(labels[0].dxf.insert.x, 10.0)
        self.assertAlmostEqual(labels[0].dxf.insert.y, 2.1)
        self.assertAlmostEqual(labels[0].dxf.rotation, 0.0)
        without_abandoned = {**self.custom_label, 'include_abandoned': False, 'height': None}
        doc, _ = self.export({'water_main': {**self.pipe, 'label_settings': without_abandoned}})
        labels = list(doc.modelspace().query('TEXT[layer=="WM-PIPE-LBL"]'))
        self.assertEqual(len(labels), 2)
        self.assertTrue(all(e.dxf.height == 1.0 for e in labels))

    def test_unlabeled_builtin_point_gets_labels_without_resizing_symbol(self):
        label = {'mode': 'custom', 'fields': ['NAME'], 'height': 3.5,
                 'include_abandoned': True}
        doc, warnings = self.export({'water_valve': {**self.point, 'label_settings': label}})
        self.assertEqual(warnings, [])
        labels = list(doc.modelspace().query('TEXT[layer=="WM-VALV-LBL"]'))
        self.assertEqual([e.dxf.text for e in labels], ['A', 'B', 'C', 'D'])
        self.assertTrue(all(e.dxf.height == 3.5 for e in labels))
        self.assertAlmostEqual(labels[0].dxf.insert.x, 31.3)
        self.assertAlmostEqual(labels[0].dxf.insert.y, 0.3)
        inserts = list(doc.modelspace().query('INSERT'))
        self.assertEqual(len(inserts), 4)
        self.assertTrue(all(e.dxf.xscale == 2.0 for e in inserts))
        self.assertIn('WM-VALV-LBL', doc.layers)

    def test_custom_line_and_point_assets_can_be_labeled(self):
        defs = [{'key': 'custom_line', 'display_name': 'Custom line', 'system': 'water',
                 'geometry_type': 'line', 'cad_layer': 'C-LINE', 'cad_color': 4, 'fields': []},
                {'key': 'custom_point', 'display_name': 'Custom point', 'system': 'water',
                 'geometry_type': 'point', 'cad_layer': 'C-POINT', 'cad_color': 4,
                 'symbol_shape': 'circle', 'fields': []}]
        label = {'mode': 'custom', 'fields': ['NAME'], 'height': None}
        doc, warnings = self.export({'custom_line': {**self.pipe, 'label_settings': label},
                                     'custom_point': {**self.point, 'label_settings': label}}, defs)
        self.assertEqual(warnings, [])
        self.assertEqual(len(doc.modelspace().query('TEXT[layer=="C-LINE-LBL"]')), 3)
        self.assertEqual(len(doc.modelspace().query('TEXT[layer=="C-POINT-LBL"]')), 3)
        self.assertIn('C-POINT-LBL', doc.layers)

    def test_default_disabled_missing_fields_and_arrow_independence(self):
        doc, _ = self.export({'water_main': self.pipe}, direction='forward')
        default_labels = list(doc.modelspace().query('TEXT[layer=="WM-PIPE-LBL"]'))
        self.assertEqual(default_labels[0].dxf.text, '300 PVC')
        self.assertEqual(default_labels[0].dxf.height, 1.0)
        explicit_default, _ = self.export({'water_main': {**self.pipe, 'label_settings': None}},
                                          direction='forward')
        self.assertEqual([e.dxf.text for e in default_labels],
                         [e.dxf.text for e in explicit_default.modelspace().query('TEXT[layer=="WM-PIPE-LBL"]')])
        old_arrows = [list(e.get_points('xy')) for e in doc.modelspace().query('LWPOLYLINE') if e.closed]
        customized, _ = self.export({'water_main': {**self.pipe, 'label_settings': self.custom_label}},
                                     direction='forward')
        new_arrows = [list(e.get_points('xy')) for e in customized.modelspace().query('LWPOLYLINE') if e.closed]
        self.assertEqual(old_arrows, new_arrows)
        disabled, _ = self.export({'water_main': {**self.pipe, 'label_settings': {'mode': 'disabled'}}})
        self.assertEqual(len(disabled.modelspace().query('TEXT')), 0)
        missing = {**self.custom_label, 'fields': ['not_a_field']}
        doc, warnings = self.export({'water_main': {**self.pipe, 'label_settings': missing}})
        self.assertIn('Missing label fields', warnings[0])
        self.assertEqual(len(doc.modelspace().query('TEXT')), 0)
        self.assertEqual(len(doc.modelspace().query('LWPOLYLINE')), 4)

    def test_label_dialog_field_order_preview_and_validation(self):
        from gis_to_cad.asset_config import ASSET_REGISTRY
        from gis_to_cad.label_settings_dialog import LabelSettingsDialog
        asset = next(a for a in ASSET_REGISTRY if a.key == 'water_main')
        dialog = LabelSettingsDialog(asset, ['SIZE', 'MAT'], {'SIZE': '300', 'MAT': 'PVC'})
        dialog._mode.setCurrentIndex(dialog._mode.findData('custom'))
        dialog._available_fields.setCurrentIndex(dialog._available_fields.findText('SIZE'))
        dialog._add_field()
        dialog._available_fields.setCurrentIndex(dialog._available_fields.findText('MAT'))
        dialog._add_field()
        dialog._selected_fields.setCurrentRow(1)
        dialog._move_up()
        dialog._separator.setText(' / ')
        dialog._prefix.setText('Pipe ')
        dialog._suffix.setText(' mm')
        dialog._use_default_height.setChecked(False)
        dialog._height.setValue(2.5)
        self.assertIn('Pipe PVC / 300 mm', dialog._preview.text())
        self.assertEqual(dialog.get_settings()['fields'], ['MAT', 'SIZE'])
        self.assertEqual(dialog.get_settings()['height'], 2.5)
        dialog.accept()
        self.assertEqual(dialog.result(), dialog.Accepted)
        missing = LabelSettingsDialog(asset, ['SIZE'], {'SIZE': '300'},
                                      {**self.custom_label, 'fields': ['missing']})
        self.assertIn('Missing label fields', missing._preview.text())
        with patch('gis_to_cad.label_settings_dialog.QMessageBox.warning') as warning:
            missing.accept()
            warning.assert_called_once()
        self.assertNotEqual(missing.result(), missing.Accepted)
        close_without_prompt(dialog)
        close_without_prompt(missing)

    def test_asset_row_opens_editor_with_real_source_fields_and_sample(self):
        from gis_to_cad.main_dialog import MainDialog
        dialog = MainDialog(settings=MemorySettings())
        dialog._gpkg_edit.setText(str(self.gpkg))
        dialog._on_gpkg_changed()
        row = dialog._asset_rows['water_main']
        row.set_layer_name('pipes')
        with patch('gis_to_cad.label_settings_dialog.LabelSettingsDialog') as editor:
            editor.Accepted = 1
            editor.return_value.exec_.return_value = 1
            editor.return_value.get_settings.return_value = self.custom_label
            row._open_label_dialog()
        args = editor.call_args.args
        self.assertIn('SIZE', args[1])
        self.assertIn('MAT', args[1])
        self.assertEqual(args[2]['SIZE'], '300')
        self.assertEqual(row.get_label_settings(), self.custom_label)
        close_without_prompt(dialog)

    def test_custom_asset_label_settings_roundtrip(self):
        from gis_to_cad.main_dialog import MainDialog
        definition = {'key': 'custom_point', 'display_name': 'Custom Point', 'system': 'water',
                      'geometry_type': 'point', 'cad_layer': 'C-POINT', 'cad_color': 4,
                      'symbol_shape': 'circle', 'fields': [], 'source_layer': 'points'}
        dialog = MainDialog(settings=MemorySettings())
        dialog._gpkg_edit.setText(str(self.gpkg))
        dialog._on_gpkg_changed()
        dialog._add_custom_asset(definition)
        row = dialog._asset_rows['custom_point']
        label = {'mode': 'custom', 'fields': ['NAME'], 'height': 2.5,
                 'include_abandoned': True}
        row.load_from_dict({**self.point, 'label_settings': label})
        path = self.folder / 'custom-profile.json'
        with patch('gis_to_cad.main_dialog.QFileDialog.getSaveFileName', return_value=(str(path), '')):
            dialog._save_config()
        loaded = MainDialog(settings=MemorySettings())
        with patch('gis_to_cad.main_dialog.QFileDialog.getOpenFileName', return_value=(str(path), '')):
            loaded._load_config()
        self.assertEqual(loaded._asset_rows['custom_point'].get_label_settings(), label)
        self.assertEqual(loaded._asset_rows['custom_point'].get_layer_name(), 'points')
        close_without_prompt(dialog)
        close_without_prompt(loaded)

    def test_profile_roundtrip_and_export_preflight(self):
        from gis_to_cad.main_dialog import MainDialog
        dialog = MainDialog(settings=MemorySettings())
        dialog._gpkg_edit.setText(str(self.gpkg))
        dialog._on_gpkg_changed()
        row = dialog._asset_rows['water_main']
        row.load_from_dict({**self.pipe, 'label_settings': self.custom_label})
        path = self.folder / 'profile.json'
        with patch('gis_to_cad.main_dialog.QFileDialog.getSaveFileName', return_value=(str(path), '')):
            dialog._save_config()
        self.assertEqual(json.loads(path.read_text())['assets']['water_main']['label_settings'],
                         self.custom_label)
        loaded = MainDialog(settings=MemorySettings())
        with patch('gis_to_cad.main_dialog.QFileDialog.getOpenFileName', return_value=(str(path), '')):
            loaded._load_config()
        loaded_row = loaded._asset_rows['water_main']
        self.assertEqual(loaded_row.get_label_settings(), self.custom_label)
        loaded._out_edit.setText(str(self.folder / 'out.dxf'))
        with patch('gis_to_cad.main_dialog.ExportWorker') as worker:
            worker.return_value.isRunning.return_value = False
            loaded._start_export()
        self.assertEqual(worker.call_args.args[0]['assets']['water_main']['label_settings'],
                         self.custom_label)
        worker.return_value.start.assert_called_once()
        loaded._export_btn.setEnabled(True)
        loaded_row._label_settings = {**self.custom_label, 'fields': ['missing']}
        with patch('gis_to_cad.main_dialog.ExportWorker') as worker, \
             patch('gis_to_cad.main_dialog.QMessageBox.warning') as warning:
            loaded._start_export()
        worker.assert_not_called()
        self.assertIn('Missing label fields', warning.call_args.args[2])
        close_without_prompt(dialog)
        close_without_prompt(loaded)


if __name__ == '__main__':
    unittest.main()
