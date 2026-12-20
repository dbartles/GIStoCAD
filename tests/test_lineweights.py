"""DXF lineweight, GUI and saved-profile regression tests."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from support import MemorySettings, close_without_prompt

from gis_to_cad.lineweight_settings import (
    CAD_DEFAULT, VALID_LINEWEIGHTS, resolve_lineweight, validate_lineweights,
)


class LineweightValidationTests(unittest.TestCase):
    def test_valid_values_and_inheritance(self):
        for value in VALID_LINEWEIGHTS:
            self.assertEqual(validate_lineweights({'active': value}), [])
        self.assertEqual(validate_lineweights(None), [])
        self.assertEqual(validate_lineweights({'private': CAD_DEFAULT}, override=True), [])
        self.assertEqual(resolve_lineweight({'active': 25}, {'active': 35}, 'active'), 35)
        self.assertEqual(resolve_lineweight({'active': 25}, {'active': None}, 'active'), 25)
        self.assertIsNone(resolve_lineweight({'active': 25}, {'active': CAD_DEFAULT}, 'active'))

    def test_invalid_values_are_rejected(self):
        for value in ({'active': 26}, {'active': True}, {'active': '25'},
                      {'active': -3}, {'unknown': 25}, {'active': CAD_DEFAULT}, 'invalid'):
            with self.subTest(value=value):
                self.assertTrue(validate_lineweights(value))


class LineweightIntegrationTests(unittest.TestCase):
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
        for name, geom_type in (('pipes', self.ogr.wkbLineString), ('points', self.ogr.wkbPoint),
                                ('areas', self.ogr.wkbPolygon)):
            layer = ds.CreateLayer(name, geom_type=geom_type)
            for field in ('STATUS', 'ID'):
                layer.CreateField(self.ogr.FieldDefn(field, self.ogr.OFTString))
            for i, status in enumerate(('Active', 'Private', 'Abandoned')):
                feature = self.ogr.Feature(layer.GetLayerDefn())
                feature.SetField('STATUS', status)
                feature.SetField('ID', str(i))
                geom = self.ogr.Geometry(geom_type)
                if name == 'pipes':
                    geom.AddPoint_2D(0, i * 10)
                    geom.AddPoint_2D(20, i * 10)
                elif name == 'points':
                    geom.AddPoint_2D(30, i * 10)
                else:
                    ring = self.ogr.Geometry(self.ogr.wkbLinearRing)
                    for x, y in ((0, 0), (5, 0), (5, 5), (0, 0)):
                        ring.AddPoint_2D(x, y + i * 10)
                    geom.AddGeometry(ring)
                feature.SetGeometry(geom)
                layer.CreateFeature(feature)
            feature = geom = layer = None
        ds = None
        self.line = {'enabled': True, 'layer_name': 'pipes',
                     'field_map': {'lifestatus': 'STATUS', 'assetid': 'ID'},
                     'dashed_vals': ['Private'], 'abandoned_vals': ['Abandoned']}
        self.point = {'enabled': True, 'layer_name': 'points',
                      'field_map': {'lifestatus': 'STATUS', 'assetid': 'ID'},
                      'abandoned_vals': ['Abandoned']}
        self.custom_point = {'key': 'custom_point', 'display_name': 'Custom Point',
                             'system': 'water', 'geometry_type': 'point', 'cad_layer': 'C-PT',
                             'cad_color': 4, 'symbol_shape': 'circle', 'fields': ['assetid'],
                             'source_layer': 'points'}
        self.custom_area = {'key': 'custom_area', 'display_name': 'Custom Area',
                            'system': 'storm', 'geometry_type': 'polygon', 'cad_layer': 'C-AREA',
                            'cad_color': 3, 'fields': [], 'source_layer': 'areas'}
        self.global_weights = {'active': 25, 'private': 20, 'abandoned': 18, 'labels': 13}

    def export(self, assets, weights=None, custom_assets=None, units=6):
        from gis_to_cad.dxf_exporter import export_to_dxf
        output = self.folder / 'weights.dxf'
        config = {'gpkg_path': str(self.gpkg), 'output_path': str(output), 'dxf_units': units,
                  'arrow_direction': 'off', 'lineweights': weights,
                  'assets': assets, 'custom_assets': custom_assets or []}
        warnings = export_to_dxf(config)
        return self.ezdxf.readfile(output), warnings

    def test_legacy_defaults_preserved(self):
        doc, warnings = self.export({'water_main': self.line, 'hydrant': self.point})
        self.assertEqual(warnings, [])
        for name in ('WM-PIPE-PUB', 'WM-PIPE-PRV', 'WM-PIPE-ABN', 'WM-PIPE-LBL', 'WM-HYDT'):
            self.assertEqual(doc.layers.get(name).dxf.lineweight, -3, name)

    def test_layer_weights_states_symbols_labels_and_geometry(self):
        assets = {'water_main': self.line, 'hydrant': self.point,
                  'custom_point': self.point, 'custom_area': {**self.line, 'layer_name': 'areas'}}
        doc, warnings = self.export(assets, self.global_weights,
                                    [self.custom_point, self.custom_area], units=21)
        self.assertEqual(warnings, [])
        expected = {'WM-PIPE-PUB': 25, 'WM-PIPE-PRV': 20, 'WM-PIPE-ABN': 18,
                    'WM-PIPE-LBL': 13, 'WM-HYDT': 25, 'WM-HYDT-ABN': 18,
                    'WM-HYDT-LBL': 13, 'C-PT': 25, 'C-PT-ABN': 18,
                    'C-AREA': 25, 'C-AREA-ABN': 18}
        for name, value in expected.items():
            self.assertEqual(doc.layers.get(name).dxf.lineweight, value, name)
        for entity in doc.modelspace():
            self.assertEqual(entity.dxf.get('lineweight', -1), -1)
        for entity in doc.modelspace().query('LWPOLYLINE[layer=="WM-PIPE-PUB"]'):
            self.assertEqual(entity.dxf.const_width, 0)
            self.assertEqual(tuple(entity.get_points('xy')[0]), (0, 0))
            self.assertEqual(tuple(entity.get_points('xy')[-1]), (20, 0))
        for entity in doc.blocks.get('HYDRANT'):
            self.assertEqual(entity.dxf.layer, '0')
            self.assertEqual(entity.dxf.get('lineweight', -1), -1)
        self.assertEqual(doc.header['$INSUNITS'], 21)

    def test_asset_overrides_and_explicit_cad_default(self):
        override = {'active': 35, 'private': CAD_DEFAULT, 'abandoned': 50, 'labels': 0}
        doc, warnings = self.export({'water_main': {**self.line, 'lineweights': override},
                                     'hydrant': self.point}, self.global_weights)
        self.assertEqual(warnings, [])
        for layer, value in {'WM-PIPE-PUB': 35, 'WM-PIPE-PRV': -3, 'WM-PIPE-ABN': 50,
                             'WM-PIPE-LBL': 0, 'WM-HYDT': 25}.items():
            self.assertEqual(doc.layers.get(layer).dxf.lineweight, value)

    def test_conflicting_shared_layers_warn_instead_of_silent_loss(self):
        custom = {'key': 'same_layer', 'display_name': 'Same layer', 'system': 'water',
                  'geometry_type': 'line', 'cad_layer': 'WM-PIPE', 'cad_color': 4, 'fields': []}
        assets = {'water_main': self.line,
                  'same_layer': {**self.line, 'lineweights': {'active': 35}}}
        doc, warnings = self.export(assets, self.global_weights, [custom])
        self.assertEqual(doc.layers.get('WM-PIPE-PUB').dxf.lineweight, 25)
        self.assertTrue(any('WM-PIPE-PUB' in warning and 'conflicting' in warning for warning in warnings))

    def test_invalid_direct_settings_warn_and_use_safe_defaults(self):
        doc, warnings = self.export({'water_main': {**self.line, 'lineweights': {'active': 27}}},
                                    {'active': 99})
        self.assertTrue(any('Invalid global lineweights' in w for w in warnings))
        self.assertTrue(any('invalid lineweights' in w for w in warnings))
        self.assertEqual(doc.layers.get('WM-PIPE-PUB').dxf.lineweight, -3)

    def test_dialog_preset_and_per_asset_switching(self):
        from gis_to_cad.lineweight_dialog import LineweightDialog
        assets = [('water_main', 'Water Main', 'water', 'line'),
                  ('hydrant', 'Fire Hydrant', 'water', 'point')]
        dialog = LineweightDialog(assets)
        self.assertEqual(dialog.get_settings()[0], None)
        dialog._apply_suggested()
        dialog._override['active'].setCurrentIndex(dialog._override['active'].findData(35))
        dialog._asset_combo.setCurrentIndex(1)
        self.assertFalse(dialog._override['private'].isEnabled())
        dialog._override['labels'].setCurrentIndex(dialog._override['labels'].findData(CAD_DEFAULT))
        dialog._asset_combo.setCurrentIndex(0)
        self.assertEqual(dialog._override['active'].currentData(), 35)
        global_weights, overrides = dialog.get_settings()
        self.assertEqual(global_weights, {'active': 25, 'private': 25, 'abandoned': 18, 'labels': 18})
        self.assertEqual(overrides['water_main'], {'active': 35})
        self.assertEqual(overrides['hydrant'], {'labels': CAD_DEFAULT})
        close_without_prompt(dialog)

    def test_main_dialog_applies_changes_only_on_accept(self):
        from gis_to_cad.main_dialog import MainDialog
        dialog = MainDialog(settings=MemorySettings())
        dialog._lineweights = {'active': 25}
        dialog._asset_rows['water_main'].set_lineweights({'labels': 18})
        with patch('gis_to_cad.lineweight_dialog.LineweightDialog') as editor:
            editor.Accepted = 1
            editor.return_value.exec_.return_value = 0
            dialog._open_lineweight_dialog()
            self.assertEqual(dialog._lineweights, {'active': 25})
            self.assertEqual(dialog._asset_rows['water_main'].get_lineweights(), {'labels': 18})
            editor.return_value.exec_.return_value = 1
            editor.return_value.get_settings.return_value = (
                {'active': 35}, {'water_main': {'labels': CAD_DEFAULT}})
            dialog._open_lineweight_dialog()
        self.assertEqual(dialog._lineweights, {'active': 35})
        self.assertEqual(dialog._asset_rows['water_main'].get_lineweights(), {'labels': CAD_DEFAULT})
        close_without_prompt(dialog)

    def test_profile_roundtrip_and_old_profile_fallback(self):
        from gis_to_cad.main_dialog import MainDialog
        dialog = MainDialog(settings=MemorySettings())
        dialog._gpkg_edit.setText(str(self.gpkg))
        dialog._on_gpkg_changed()
        dialog._lineweights = self.global_weights.copy()
        dialog._asset_rows['water_main'].load_from_dict({**self.line, 'lineweights': {'active': 35}})
        dialog._add_custom_asset(self.custom_point)
        dialog._asset_rows['custom_point'].load_from_dict({**self.point, 'lineweights': {'labels': CAD_DEFAULT}})
        path = self.folder / 'profile.json'
        with patch('gis_to_cad.main_dialog.QFileDialog.getSaveFileName', return_value=(str(path), '')):
            dialog._save_config()
        saved = json.loads(path.read_text())
        self.assertEqual(saved['lineweights'], self.global_weights)
        loaded = MainDialog(settings=MemorySettings())
        with patch('gis_to_cad.main_dialog.QFileDialog.getOpenFileName', return_value=(str(path), '')):
            loaded._load_config()
        self.assertEqual(loaded._lineweights, self.global_weights)
        self.assertEqual(loaded._asset_rows['water_main'].get_lineweights(), {'active': 35})
        self.assertEqual(loaded._asset_rows['custom_point'].get_lineweights(), {'labels': CAD_DEFAULT})
        loaded._out_edit.setText(str(self.folder / 'out.dxf'))
        with patch('gis_to_cad.main_dialog.ExportWorker') as worker:
            worker.return_value.isRunning.return_value = False
            loaded._start_export()
        cfg = worker.call_args.args[0]
        self.assertEqual(cfg['lineweights'], self.global_weights)
        self.assertEqual(cfg['assets']['water_main']['lineweights'], {'active': 35})
        self.assertEqual(cfg['assets']['custom_point']['lineweights'], {'labels': CAD_DEFAULT})
        loaded._apply_config({'arrow_direction': 'off', 'assets': {'water_main': self.line}})
        self.assertIsNone(loaded._lineweights)
        self.assertIsNone(loaded._asset_rows['water_main'].get_lineweights())
        close_without_prompt(dialog)
        close_without_prompt(loaded)

    def test_bad_profile_and_gui_export_are_blocked(self):
        from gis_to_cad.main_dialog import MainDialog
        dialog = MainDialog(settings=MemorySettings())
        path = self.folder / 'bad.json'
        path.write_text(json.dumps({'lineweights': {'active': 27}, 'output_path': 'not-applied.dxf', 'assets': {}}))
        with patch('gis_to_cad.main_dialog.QFileDialog.getOpenFileName', return_value=(str(path), '')), \
             patch('gis_to_cad.main_dialog.QMessageBox.warning') as warning:
            dialog._load_config()
        warning.assert_called_once()
        self.assertNotEqual(dialog._out_edit.text(), 'not-applied.dxf')
        dialog._gpkg_edit.setText(str(self.gpkg))
        dialog._on_gpkg_changed()
        dialog._out_edit.setText(str(self.folder / 'out.dxf'))
        dialog._asset_rows['water_main'].load_from_dict({**self.line, 'lineweights': {'active': 27}})
        with patch('gis_to_cad.main_dialog.ExportWorker') as worker, \
             patch('gis_to_cad.main_dialog.QMessageBox.warning') as warning:
            dialog._start_export()
        worker.assert_not_called()
        self.assertIn('Invalid active lineweight', warning.call_args.args[2])
        close_without_prompt(dialog)


if __name__ == '__main__':
    unittest.main()
