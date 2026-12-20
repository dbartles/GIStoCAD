"""Symbol rotation, embedded GIS attributes, CSV and profile regression tests."""
import csv
import json
import math
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from support import MemorySettings, close_without_prompt
from gis_to_cad.interoperability import (
    APPID, _json_value, read_xdata_record, rotation_degrees,
    validate_attribute_settings, validate_rotation_settings,
)


class InteropValidationTests(unittest.TestCase):
    def test_angle_conventions_and_invalid_values(self):
        from qgis.PyQt.QtCore import QVariant
        for convention, value, expected in (
                ('ccw_east', 90, 90), ('cw_east', 90, 270),
                ('cw_north', 90, 0), ('ccw_north', 90, 180),
                ('ccw_east', -90, 270), ('ccw_east', 450, 90)):
            with self.subTest(convention=convention, value=value):
                self.assertEqual(rotation_degrees(value, convention), expected)
        for value in (None, QVariant(), '', 'bad', float('nan'), float('inf'), True):
            with self.subTest(value=value), self.assertRaises(ValueError):
                rotation_degrees(value, 'ccw_east')
        self.assertEqual(rotation_degrees(0, 'cw_north', 90), 0)
        self.assertEqual(rotation_degrees(90, 'cw_north', 90), 270)
        self.assertTrue(validate_rotation_settings({'field': 'ANGLE', 'convention': 'bad'}, ['ANGLE']))
        self.assertTrue(validate_rotation_settings({'field': 'missing', 'convention': 'ccw_east'}, ['ANGLE']))
        self.assertEqual(validate_rotation_settings(None, []), [])

    def test_attribute_validation_and_typed_values(self):
        from qgis.PyQt.QtCore import QByteArray, QDate, QDateTime, QTime, Qt, QVariant
        self.assertEqual(validate_attribute_settings(None, []), [])
        self.assertEqual(validate_attribute_settings({'mode': 'all'}, []), [])
        self.assertEqual(validate_attribute_settings({'mode': 'selected', 'fields': ['NAME']}, ['NAME']), [])
        for settings in ({'mode': 'selected', 'fields': []},
                         {'mode': 'selected', 'fields': ['NOPE']},
                         {'mode': 'selected', 'fields': ['NAME', 'NAME']}, {'mode': 'bad'}):
            with self.subTest(settings=settings):
                self.assertTrue(validate_attribute_settings(settings, ['NAME']))
        self.assertIsNone(_json_value(QVariant()))
        self.assertEqual(_json_value(QDate(2024, 5, 6)), '2024-05-06')
        self.assertEqual(_json_value(QTime(12, 34, 56, 789)), '12:34:56.789')
        self.assertEqual(_json_value(QDateTime(QDate(2024, 5, 6), QTime(12, 34, 56, 789), Qt.UTC)),
                         '2024-05-06T12:34:56.789Z')
        self.assertEqual(_json_value(QByteArray(b'\x00\xff')), {'encoding': 'base64', 'value': 'AP8='})
        self.assertEqual(_json_value(float('inf')), {'encoding': 'nonfinite_float', 'value': 'inf'})
        self.assertEqual(_json_value({'nested': [0, False, 'é']}), {'nested': [0, False, 'é']})
        with self.assertRaises(ValueError):
            _json_value(object())


class InteropIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        try:
            from qgis.core import QgsApplication
            from qgis.PyQt.QtCore import QEventLoop, QTimer, Qt
            from osgeo import ogr
            import ezdxf
        except ImportError as exc:
            raise unittest.SkipTest(f'QGIS, GDAL and ezdxf required: {exc}')
        cls.ogr = ogr
        cls.ezdxf = ezdxf
        cls.QEventLoop = QEventLoop
        cls.QTimer = QTimer
        cls.Qt = Qt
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
        for layer_name, geom_type, wkts in (
                ('points', self.ogr.wkbPoint, ['POINT (0 0)', 'POINT (10 0)', 'POINT (20 0)']),
                ('pipes', self.ogr.wkbMultiLineString,
                 ['MULTILINESTRING ((0 0, 10 0), (20 0, 30 0))']),
                ('areas', self.ogr.wkbPolygon,
                 ['POLYGON ((0 0, 10 0, 10 10, 0 10, 0 0), (2 2, 2 4, 4 4, 4 2, 2 2))']),
                ('short', self.ogr.wkbPoint, ['POINT (0 0)'])):
            layer = ds.CreateLayer(layer_name, geom_type=geom_type)
            for field_name, field_type in (('NAME', self.ogr.OFTString), ('ANGLE', self.ogr.OFTString),
                                           ('SIZE', self.ogr.OFTInteger), ('EMPTY', self.ogr.OFTString),
                                           ('LONG', self.ogr.OFTString)):
                layer.CreateField(self.ogr.FieldDefn(field_name, field_type))
            if layer_name == 'short':
                layer.CreateField(self.ogr.FieldDefn('DATE', self.ogr.OFTDate))
                layer.CreateField(self.ogr.FieldDefn('BLOB', self.ogr.OFTBinary))
            for i, wkt in enumerate(wkts):
                f = self.ogr.Feature(layer.GetLayerDefn())
                f.SetField('NAME', 'München, =1')
                if i == 0:
                    f.SetField('ANGLE', '90')
                elif i == 1:
                    f.SetField('ANGLE', 'bad')
                f.SetField('SIZE', -2 if layer_name == 'short' else 300 + i)
                f.SetField('LONG', 'short' if layer_name == 'short' else 'x' * 8000)
                if layer_name == 'short':
                    f.SetField('DATE', 2024, 5, 6, 0, 0, 0, 0)
                    f.SetFieldBinaryFromHexString('BLOB', '00FF')
                f.SetGeometry(self.ogr.CreateGeometryFromWkt(wkt))
                layer.CreateFeature(f)
            f = layer = None
        ds = None
        self.dxf = self.folder / 'drawing.dxf'
        self.csv = self.folder / 'attributes.csv'
        self.point = {'enabled': True, 'layer_name': 'points', 'field_map': {}}
        self.line = {'enabled': True, 'layer_name': 'pipes', 'field_map': {'diameter': 'SIZE'}}
        self.attrs = {'mode': 'selected', 'fields': ['NAME', 'SIZE', 'EMPTY']}
        self.rotation = {'field': 'ANGLE', 'convention': 'ccw_east'}

    def export(self, assets, custom_assets=None, arrow_direction='off'):
        from gis_to_cad.dxf_exporter import export_to_dxf
        cfg = {'gpkg_path': str(self.gpkg), 'output_path': str(self.dxf), 'label_height': 1.0,
               'arrow_direction': arrow_direction, 'arrow_min_length': 1,
               'assets': assets, 'custom_assets': custom_assets or []}
        warnings = export_to_dxf(cfg)
        return self.ezdxf.readfile(self.dxf), warnings

    def test_rotation_on_blocks_and_invalid_value_warnings(self):
        asset = {**self.point, 'rotation_settings': self.rotation}
        doc, warnings = self.export({'water_valve': asset})
        inserts = list(doc.modelspace().query('INSERT[layer=="WM-VALV"]'))
        self.assertEqual([entity.dxf.rotation for entity in inserts], [90, 0, 0])
        self.assertTrue(any('2 point(s) had missing or invalid rotation' in w for w in warnings))
        asset['rotation_settings'] = {'field': 'ANGLE', 'convention': 'cw_north'}
        doc, _ = self.export({'water_valve': asset})
        self.assertEqual(list(doc.modelspace().query('INSERT'))[0].dxf.rotation, 0)
        asset['rotation_settings']['base_angle'] = 90
        doc, _ = self.export({'water_valve': asset})
        self.assertEqual(list(doc.modelspace().query('INSERT'))[0].dxf.rotation, 270)

    def test_legacy_defaults_do_not_rotate_or_embed_attributes(self):
        doc, warnings = self.export({'water_valve': self.point})
        self.assertEqual(warnings, [])
        self.assertNotIn(APPID, doc.appids)
        self.assertTrue(all(entity.dxf.rotation == 0 for entity in doc.modelspace().query('INSERT')))
        self.assertTrue(all(not entity.has_xdata(APPID) for entity in doc.modelspace()))

    def test_inline_custom_triangle_rotates_about_insertion_point(self):
        definition = {'key': 'triangle', 'display_name': 'Triangle', 'system': 'water',
                      'geometry_type': 'point', 'cad_layer': 'TRI', 'cad_color': 4,
                      'symbol_shape': 'triangle', 'fields': []}
        asset = {**self.point, 'rotation_settings': self.rotation, 'attribute_settings': self.attrs}
        doc, _ = self.export({'triangle': asset}, [definition])
        shapes = list(doc.modelspace().query('LWPOLYLINE[layer=="TRI"]'))
        self.assertEqual(len(shapes), 3)
        self.assertAlmostEqual(shapes[0].get_points('xy')[0][0], -0.9)
        self.assertAlmostEqual(shapes[0].get_points('xy')[0][1], 0.0, places=6)
        self.assertTrue(all(entity.has_xdata(APPID) for entity in shapes))
        # A north-facing symbol at zero, with an eastward compass bearing,
        # should point east after applying its 90° reference angle.
        asset['rotation_settings'] = {'field': 'ANGLE', 'convention': 'cw_north', 'base_angle': 90}
        doc, _ = self.export({'triangle': asset}, [definition])
        vertex = list(doc.modelspace().query('LWPOLYLINE[layer=="TRI"]'))[0].get_points('xy')[0]
        self.assertAlmostEqual(vertex[0], 0.9)
        self.assertAlmostEqual(vertex[1], 0.0, places=6)

    def test_metadata_on_source_entities_only_including_multipart_and_polygon_rings(self):
        area = {'key': 'area', 'display_name': 'Area', 'system': 'storm',
                'geometry_type': 'polygon', 'cad_layer': 'AREA', 'cad_color': 3, 'fields': []}
        cfg = {'water_main': {**self.line, 'attribute_settings': self.attrs},
               'hydrant': {**self.point, 'attribute_settings': self.attrs},
               'area': {'enabled': True, 'layer_name': 'areas', 'attribute_settings': self.attrs}}
        doc, warnings = self.export(cfg, [area], arrow_direction='forward')
        self.assertEqual(warnings, [])
        self.assertIn(APPID, doc.appids)
        pipes = [e for e in doc.modelspace().query('LWPOLYLINE[layer=="WM-PIPE-PUB"]') if not e.closed]
        arrows = [e for e in doc.modelspace().query('LWPOLYLINE[layer=="WM-PIPE-PUB"]') if e.closed]
        areas = list(doc.modelspace().query('LWPOLYLINE[layer=="AREA"]'))
        inserts = list(doc.modelspace().query('INSERT'))
        self.assertEqual((len(pipes), len(arrows), len(areas), len(inserts)), (2, 2, 2, 3))
        self.assertTrue(all(e.has_xdata(APPID) for e in pipes + areas + inserts))
        self.assertTrue(all(not e.has_xdata(APPID) for e in arrows))
        self.assertTrue(all(not e.has_xdata(APPID) for e in doc.modelspace().query('TEXT')))
        record = read_xdata_record(pipes[0])
        self.assertEqual((record['asset_type'], record['source_layer']), ('water_main', 'pipes'))
        self.assertEqual([entry['name'] for entry in record['attributes']], ['NAME', 'SIZE', 'EMPTY'])
        self.assertTrue(all(entry['type'] for entry in record['attributes']))
        self.assertTrue(all(len(tag.value.encode('utf-8')) <= 255 for tag in pipes[0].get_xdata(APPID)))
        values = {entry['name']: entry['value'] for entry in record['attributes']}
        self.assertEqual(values, {'NAME': 'München, =1', 'SIZE': 300, 'EMPTY': None})
        self.assertEqual(read_xdata_record(pipes[0])['feature_id'], read_xdata_record(pipes[1])['feature_id'])
        auditor = doc.audit()
        self.assertFalse(auditor.has_errors)

    def test_cross_attaches_metadata_to_both_cad_entities(self):
        definition = {'key': 'cross', 'display_name': 'Cross', 'system': 'water',
                      'geometry_type': 'point', 'cad_layer': 'CROSS', 'cad_color': 4,
                      'symbol_shape': 'cross', 'fields': []}
        doc, _ = self.export({'cross': {**self.point, 'attribute_settings': self.attrs}}, [definition])
        lines = list(doc.modelspace().query('LINE[layer=="CROSS"]'))
        self.assertEqual(len(lines), 6)
        self.assertTrue(all(line.has_xdata(APPID) for line in lines))
        self.assertEqual(read_xdata_record(lines[0])['feature_id'], read_xdata_record(lines[1])['feature_id'])

    def test_all_fields_mode_embeds_every_available_source_field(self):
        doc, warnings = self.export({'hydrant': {'enabled': True, 'layer_name': 'short',
                                                 'attribute_settings': {'mode': 'all'}}})
        self.assertEqual(warnings, [])
        record = read_xdata_record(list(doc.modelspace().query('INSERT'))[0])
        values = {field['name']: field['value'] for field in record['attributes']}
        self.assertTrue({'NAME', 'ANGLE', 'SIZE', 'EMPTY', 'LONG', 'DATE', 'BLOB'} <= set(values))
        self.assertEqual(values['DATE'], '2024-05-06')
        self.assertEqual(values['BLOB'], {'encoding': 'base64', 'value': 'AP8='})
        self.assertEqual(values['SIZE'], -2)
        from gis_to_cad.attribute_csv import export_xdata_csv
        export_xdata_csv(str(self.dxf), str(self.csv))
        with self.csv.open(encoding='utf-8-sig', newline='') as source:
            rows = list(csv.DictReader(source))
        self.assertEqual(json.loads(next(r['value_json'] for r in rows if r['field_name'] == 'SIZE')), -2)

    def test_all_fields_mode_and_explicit_size_failure_preserve_old_output(self):
        # All fields includes LONG, intentionally exceeding the conservative XDATA budget.
        self.dxf.write_text('ORIGINAL')
        with self.assertRaisesRegex(ValueError, 'exceed the safe XDATA size limit'):
            self.export({'water_valve': {**self.point, 'attribute_settings': {'mode': 'all'}}})
        self.assertEqual(self.dxf.read_text(), 'ORIGINAL')
        self.assertEqual(list(self.folder.glob('.drawing.dxf.*.tmp')), [])
        asset = {**self.point, 'attribute_settings': {'mode': 'selected', 'fields': ['DOES_NOT_EXIST']}}
        with self.assertRaisesRegex(ValueError, 'GIS attribute fields not found'):
            self.export({'water_valve': asset})
        self.assertEqual(self.dxf.read_text(), 'ORIGINAL')

    def test_attribute_csv_preserves_identity_values_and_source_dxf(self):
        from gis_to_cad.attribute_csv import export_xdata_csv
        self.export({'hydrant': {**self.point, 'attribute_settings': self.attrs}})
        original = self.dxf.read_bytes()
        entities, rows = export_xdata_csv(str(self.dxf), str(self.csv))
        self.assertEqual((entities, rows), (3, 9))
        self.assertEqual(self.dxf.read_bytes(), original)
        with self.csv.open(encoding='utf-8-sig', newline='') as source:
            records = list(csv.DictReader(source))
        self.assertEqual(len(records), 9)
        self.assertEqual({r['source_layer'] for r in records}, {'points'})
        self.assertEqual({r['asset_type'] for r in records}, {'hydrant'})
        self.assertEqual({r['field_name'] for r in records}, {'NAME', 'SIZE', 'EMPTY'})
        self.assertEqual(json.loads(next(r['value_json'] for r in records if r['field_name'] == 'NAME')),
                         'München, =1')
        self.assertEqual(json.loads(next(r['value_json'] for r in records if r['field_name'] == 'SIZE')), 300)
        self.assertIsNone(json.loads(next(r['value_json'] for r in records if r['field_name'] == 'EMPTY')))

    def test_csv_formula_cells_are_safe_and_no_xdata_preserves_existing_output(self):
        from gis_to_cad.attribute_csv import _spreadsheet_safe, export_xdata_csv
        self.assertEqual(_spreadsheet_safe('  =1+1'), "'  =1+1")
        self.assertEqual(_spreadsheet_safe('@payload'), "'@payload")
        self.assertEqual(_spreadsheet_safe('normal'), 'normal')
        self.export({'hydrant': self.point})
        self.csv.write_text('ORIGINAL CSV')
        with self.assertRaisesRegex(ValueError, 'No GIS to CAD XDATA'):
            export_xdata_csv(str(self.dxf), str(self.csv))
        self.assertEqual(self.csv.read_text(), 'ORIGINAL CSV')

    def test_invalid_xdata_or_failed_csv_write_preserves_existing_file(self):
        from unittest.mock import Mock
        from qgis.PyQt.QtCore import QSaveFile
        from gis_to_cad.attribute_csv import export_xdata_csv
        doc = self.ezdxf.new('R2010')
        doc.appids.add(APPID)
        entity = doc.modelspace().add_line((0, 0), (1, 1))
        entity.set_xdata(APPID, [(1000, 'GIS_TO_CAD_V1'), (1000, '{bad json')])
        doc.saveas(self.dxf)
        self.csv.write_text('ORIGINAL CSV')
        with self.assertRaisesRegex(ValueError, 'Invalid GIS XDATA'):
            export_xdata_csv(str(self.dxf), str(self.csv))
        self.assertEqual(self.csv.read_text(), 'ORIGINAL CSV')
        self.export({'hydrant': {**self.point, 'attribute_settings': self.attrs}})
        real_save = QSaveFile(str(self.csv))
        wrapped = Mock(wraps=real_save)
        wrapped.commit.return_value = False
        wrapped.errorString.return_value = 'simulated failure'
        with patch('gis_to_cad.attribute_csv.QSaveFile', return_value=wrapped), \
             self.assertRaisesRegex(OSError, 'simulated failure'):
            export_xdata_csv(str(self.dxf), str(self.csv))
        self.assertEqual(self.csv.read_text(), 'ORIGINAL CSV')

    def test_gui_fields_rotation_attributes_and_saved_setup(self):
        from gis_to_cad.asset_config import ASSET_REGISTRY
        from gis_to_cad.field_mapping_dialog import FieldMappingDialog
        from gis_to_cad.main_dialog import MainDialog
        asset_def = next(a for a in ASSET_REGISTRY if a.key == 'water_valve')
        editor = FieldMappingDialog(asset_def, ['ANGLE', 'NAME', 'SIZE'], {}, [], [], [])
        self.addCleanup(editor.close)
        self.assertFalse(editor._rotation_group.isChecked())
        self.assertFalse(editor._attribute_group.isChecked())
        editor._rotation_group.setChecked(True)
        editor._attribute_group.setChecked(True)
        with patch('gis_to_cad.field_mapping_dialog.QMessageBox.warning') as invalid:
            editor.accept()
        invalid.assert_called_once()
        self.assertNotEqual(editor.result(), editor.Accepted)
        editor._rotation_field.setCurrentIndex(editor._rotation_field.findData('ANGLE'))
        editor._rotation_convention.setCurrentIndex(editor._rotation_convention.findData('cw_north'))
        editor._attribute_group.setChecked(True)
        for i in range(editor._attribute_fields.count()):
            item = editor._attribute_fields.item(i)
            if item.data(self.Qt.UserRole) in ('NAME', 'SIZE'):
                item.setCheckState(self.Qt.Checked)
        self.assertEqual(editor.get_rotation_settings(), {'field': 'ANGLE', 'convention': 'cw_north',
                                                           'base_angle': 0.0})
        self.assertEqual(editor.get_attribute_settings(), {'mode': 'selected', 'fields': ['NAME', 'SIZE']})
        editor.accept()
        self.assertEqual(editor.result(), editor.Accepted)
        settings = MemorySettings()
        dialog = MainDialog(settings=settings)
        self.addCleanup(close_without_prompt, dialog)
        dialog._gpkg_edit.setText(str(self.gpkg))
        dialog._on_gpkg_changed()
        row = dialog._asset_rows['water_valve']
        row.load_from_dict({**self.point, 'rotation_settings': editor.get_rotation_settings(),
                            'attribute_settings': editor.get_attribute_settings()})
        self.assertTrue(dialog._has_unsaved_changes())
        path = self.folder / 'profile.json'
        with patch('gis_to_cad.main_dialog.QFileDialog.getSaveFileName', return_value=(str(path), '')):
            self.assertTrue(dialog._save_config())
        loaded = MainDialog(settings=MemorySettings())
        self.addCleanup(close_without_prompt, loaded)
        with patch('gis_to_cad.main_dialog.QFileDialog.getOpenFileName', return_value=(str(path), '')):
            self.assertTrue(loaded._load_config())
        loaded_row = loaded._asset_rows['water_valve']
        self.assertEqual(loaded_row.get_rotation_settings(), {'field': 'ANGLE', 'convention': 'cw_north',
                                                              'base_angle': 0.0})
        self.assertEqual(loaded_row.get_attribute_settings(), {'mode': 'selected', 'fields': ['NAME', 'SIZE']})
        self.assertFalse(loaded._has_unsaved_changes())
        automatically_loaded = MainDialog(settings=settings)
        self.addCleanup(close_without_prompt, automatically_loaded)
        self.assertEqual(automatically_loaded._asset_rows['water_valve'].get_rotation_settings(),
                         editor.get_rotation_settings())
        self.assertEqual(automatically_loaded._asset_rows['water_valve'].get_attribute_settings(),
                         editor.get_attribute_settings())

    def test_csv_path_safety_rejects_input_hardlink_and_symlink(self):
        from gis_to_cad.attribute_csv import validate_csv_paths
        self.export({'hydrant': {**self.point, 'attribute_settings': self.attrs}})
        hardlink = self.folder / 'source.csv'
        try:
            os.link(self.dxf, hardlink)
        except OSError as exc:
            self.skipTest(f'hardlinks unavailable: {exc}')
        with self.assertRaisesRegex(ValueError, 'must not overwrite'):
            validate_csv_paths(str(self.dxf), str(hardlink))
        symlink = self.folder / 'linked.csv'
        try:
            symlink.symlink_to(self.dxf)
        except OSError as exc:
            self.skipTest(f'symlinks unavailable: {exc}')
        with self.assertRaisesRegex(ValueError, 'symbolic link'):
            validate_csv_paths(str(self.dxf), str(symlink))

    def test_asset_row_applies_editor_interoperability_settings(self):
        from gis_to_cad.main_dialog import MainDialog
        dialog = MainDialog(settings=MemorySettings())
        self.addCleanup(close_without_prompt, dialog)
        dialog._gpkg_edit.setText(str(self.gpkg))
        dialog._on_gpkg_changed()
        row = dialog._asset_rows['water_valve']
        row.set_layer_name('points')
        with patch('gis_to_cad.field_mapping_dialog.FieldMappingDialog') as editor:
            editor.Accepted = 1
            editor.return_value.exec_.return_value = 1
            editor.return_value.get_field_map.return_value = {}
            editor.return_value.get_dashed_vals.return_value = []
            editor.return_value.get_abandoned_vals.return_value = []
            editor.return_value.get_public_owner_vals.return_value = []
            editor.return_value.get_rotation_settings.return_value = self.rotation
            editor.return_value.get_attribute_settings.return_value = self.attrs
            row._open_field_dialog()
        self.assertEqual(row.get_rotation_settings(), self.rotation)
        self.assertEqual(row.get_attribute_settings(), self.attrs)
        self.assertTrue(dialog._has_unsaved_changes())

    def test_gui_blocks_missing_selected_gis_fields(self):
        from gis_to_cad.main_dialog import MainDialog
        dialog = MainDialog(settings=MemorySettings())
        self.addCleanup(close_without_prompt, dialog)
        dialog._gpkg_edit.setText(str(self.gpkg))
        dialog._on_gpkg_changed()
        dialog._out_edit.setText(str(self.dxf))
        dialog._asset_rows['water_valve'].load_from_dict(
            {**self.point, 'attribute_settings': {'mode': 'selected', 'fields': ['NOT_PRESENT']}})
        with patch('gis_to_cad.main_dialog.ExportWorker') as worker, \
             patch('gis_to_cad.main_dialog.QMessageBox.warning') as warning:
            dialog._start_export()
        worker.assert_not_called()
        self.assertIn('GIS attribute fields not found', warning.call_args.args[2])

    def test_custom_asset_settings_survive_profile_roundtrip(self):
        from gis_to_cad.main_dialog import MainDialog
        definition = {'key': 'triangle', 'display_name': 'Triangle', 'system': 'water',
                      'geometry_type': 'point', 'cad_layer': 'TRI', 'cad_color': 4,
                      'symbol_shape': 'triangle', 'fields': [], 'source_layer': 'points'}
        dialog = MainDialog(settings=MemorySettings())
        self.addCleanup(close_without_prompt, dialog)
        dialog._gpkg_edit.setText(str(self.gpkg))
        dialog._on_gpkg_changed()
        dialog._add_custom_asset(definition)
        row = dialog._asset_rows['triangle']
        row.load_from_dict({**self.point, 'rotation_settings': self.rotation,
                            'attribute_settings': self.attrs})
        path = self.folder / 'custom-profile.json'
        with patch('gis_to_cad.main_dialog.QFileDialog.getSaveFileName', return_value=(str(path), '')):
            self.assertTrue(dialog._save_config())
        loaded = MainDialog(settings=MemorySettings())
        self.addCleanup(close_without_prompt, loaded)
        with patch('gis_to_cad.main_dialog.QFileDialog.getOpenFileName', return_value=(str(path), '')):
            self.assertTrue(loaded._load_config())
        self.assertEqual(loaded._asset_rows['triangle'].get_rotation_settings(), self.rotation)
        self.assertEqual(loaded._asset_rows['triangle'].get_attribute_settings(), self.attrs)

    def test_csv_worker_reports_no_embedded_data_without_creating_output(self):
        from gis_to_cad.main_dialog import MainDialog
        self.export({'hydrant': self.point})
        dialog = MainDialog(settings=MemorySettings())
        self.addCleanup(close_without_prompt, dialog)
        with patch('gis_to_cad.main_dialog.QFileDialog.getOpenFileName', return_value=(str(self.dxf), '')), \
             patch('gis_to_cad.main_dialog.QFileDialog.getSaveFileName', return_value=(str(self.csv), '')), \
             patch('gis_to_cad.main_dialog.QMessageBox.critical') as error:
            dialog._start_csv_export()
            worker = dialog._worker
            loop = self.QEventLoop()
            timer = self.QTimer()
            timer.setSingleShot(True)
            timer.timeout.connect(loop.quit)
            worker.finished.connect(loop.quit)
            timer.start(5000)
            loop.exec_()
            timer.stop()
            self.app.processEvents()
        self.assertTrue(worker.isFinished())
        self.assertIn('No GIS to CAD XDATA', error.call_args.args[2])
        self.assertTrue(dialog._csv_btn.isEnabled())
        self.assertFalse(self.csv.exists())

    def test_optional_csv_button_runs_background_worker(self):
        from gis_to_cad.main_dialog import MainDialog
        self.export({'hydrant': {**self.point, 'attribute_settings': self.attrs}})
        dialog = MainDialog(settings=MemorySettings())
        self.addCleanup(close_without_prompt, dialog)
        with patch('gis_to_cad.main_dialog.QFileDialog.getOpenFileName', return_value=(str(self.dxf), '')), \
             patch('gis_to_cad.main_dialog.QFileDialog.getSaveFileName', return_value=(str(self.csv), '')), \
             patch('gis_to_cad.main_dialog.QMessageBox.information') as info:
            dialog._start_csv_export()
            worker = dialog._worker
            loop = self.QEventLoop()
            timer = self.QTimer()
            timer.setSingleShot(True)
            timer.timeout.connect(loop.quit)
            worker.finished.connect(loop.quit)
            timer.start(5000)
            loop.exec_()
            timer.stop()
            self.app.processEvents()
        self.assertTrue(worker.isFinished())
        self.assertTrue(dialog._csv_btn.isEnabled())
        self.assertTrue(self.csv.exists())
        self.assertIn('CSV successfully saved', info.call_args.args[2])


if __name__ == '__main__':
    unittest.main()
