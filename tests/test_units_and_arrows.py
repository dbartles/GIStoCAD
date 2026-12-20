"""Priority 0 regression tests for DXF units and geometry-direction arrows."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from support import MemorySettings, close_without_prompt


class UnitsAndArrowsTests(unittest.TestCase):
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
        for name in ('DIAMETER', 'MATERIAL'):
            layer.CreateField(self.ogr.FieldDefn(name, self.ogr.OFTString))
        feature = self.ogr.Feature(layer.GetLayerDefn())
        feature.SetField('DIAMETER', '300')
        feature.SetField('MATERIAL', 'PVC')
        geom = self.ogr.Geometry(self.ogr.wkbLineString)
        geom.AddPoint_2D(0, 0)
        geom.AddPoint_2D(20, 0)
        feature.SetGeometry(geom)
        layer.CreateFeature(feature)
        feature = geom = layer = ds = None

    def export(self, direction=None, units=6, custom=False, minimum=15, custom_arrow=True):
        from gis_to_cad.dxf_exporter import export_to_dxf
        asset = {'enabled': True, 'layer_name': 'pipes',
                 'field_map': {'diameter': 'DIAMETER', 'material': 'MATERIAL'}}
        cfg = {'gpkg_path': str(self.gpkg), 'output_path': str(self.folder / 'out.dxf'),
               'dxf_units': units, 'label_height': 1.0, 'arrow_min_length': minimum}
        if direction is not None:
            cfg['arrow_direction'] = direction
        if custom:
            cfg['custom_assets'] = [{'key': 'custom_pipe', 'display_name': 'Custom pipe',
                                     'system': 'storm', 'geometry_type': 'line',
                                     'cad_layer': 'CUSTOM', 'cad_color': 3,
                                     'fields': [], 'arrow_at_end': custom_arrow}]
            cfg['assets'] = {'custom_pipe': asset}
        else:
            cfg['assets'] = {'water_main': asset}
        warnings = export_to_dxf(cfg)
        return self.ezdxf.readfile(cfg['output_path']), warnings

    @staticmethod
    def polylines(doc):
        return list(doc.modelspace().query('LWPOLYLINE'))

    def test_default_and_off_never_draw_arrows_for_builtin_or_custom(self):
        for custom in (False, True):
            for direction in (None, 'off'):
                with self.subTest(custom=custom, direction=direction):
                    doc, warnings = self.export(direction, custom=custom)
                    self.assertEqual(warnings, [])
                    self.assertEqual(len(self.polylines(doc)), 1)

    def test_forward_and_reverse_arrows_follow_chosen_geometry_direction(self):
        for custom in (False, True):
            for direction, expected_tip in (('forward', (20, 0)), ('reverse', (0, 0))):
                with self.subTest(custom=custom, direction=direction):
                    doc, warnings = self.export(direction, custom=custom)
                    self.assertEqual(warnings, [])
                    lines = self.polylines(doc)
                    self.assertEqual(len(lines), 2)
                    pipe, arrow = lines
                    self.assertFalse(pipe.closed)
                    self.assertTrue(arrow.closed)
                    arrow_points = arrow.get_points('xy')
                    self.assertEqual(tuple(arrow_points[0]), expected_tip)
                    if direction == 'forward':
                        self.assertLess(arrow_points[1][0], expected_tip[0])
                    else:
                        self.assertGreater(arrow_points[1][0], expected_tip[0])
                    self.assertEqual(tuple(pipe.get_points('xy')[0]), (0, 0))
                    self.assertEqual(tuple(pipe.get_points('xy')[-1]), (20, 0))

    def test_threshold_applies_to_builtin_but_not_opted_in_custom_lines(self):
        for minimum in (0, 20, 21):
            with self.subTest(minimum=minimum):
                doc, _ = self.export('forward', minimum=minimum)
                self.assertEqual(len(self.polylines(doc)), 1)
        doc, _ = self.export('forward', custom=True, minimum=0)
        self.assertEqual(len(self.polylines(doc)), 2)
        doc, _ = self.export('forward', custom=True, minimum=15, custom_arrow=False)
        self.assertEqual(len(self.polylines(doc)), 1)

    def test_unrecognized_direction_fails_safe(self):
        doc, warnings = self.export('unexpected', custom=True)
        self.assertEqual(len(self.polylines(doc)), 1)
        self.assertIn('disabled', warnings[0])

    def test_repeated_endpoint_vertices_still_produce_arrows(self):
        from gis_to_cad.dxf_exporter import _add_flow_arrow
        doc = self.ezdxf.new()
        msp = doc.modelspace()
        for coords in ([(0, 0), (20, 0), (20, 0)],
                       [(20, 0), (0, 0), (0, 0)]):
            _add_flow_arrow(msp, coords, '0', 1.0)
        _add_flow_arrow(msp, [(0, 0), (0, 0)], '0', 1.0)
        arrows = self.polylines(doc)
        self.assertEqual(len(arrows), 2)
        self.assertEqual(tuple(arrows[0].get_points('xy')[0]), (20, 0))
        self.assertEqual(tuple(arrows[1].get_points('xy')[0]), (0, 0))

    def test_units_save_load_and_export_without_rescaling(self):
        from gis_to_cad.main_dialog import MainDialog
        for units in (6, 2, 21):
            with self.subTest(units=units):
                path = self.folder / f'profile-{units}.json'
                dialog = MainDialog(settings=MemorySettings())
                dialog._units_combo.setCurrentIndex(dialog._units_combo.findData(units))
                dialog._arrow_direction.setCurrentIndex(dialog._arrow_direction.findData('reverse'))
                with patch('gis_to_cad.main_dialog.QFileDialog.getSaveFileName',
                           return_value=(str(path), '')):
                    dialog._save_config()
                data = json.loads(path.read_text())
                self.assertEqual(data['dxf_units'], units)
                self.assertEqual(data['arrow_direction'], 'reverse')
                dialog._units_combo.setCurrentIndex(dialog._units_combo.findData(4))
                dialog._arrow_direction.setCurrentIndex(0)
                dialog._mark_clean()
                with patch('gis_to_cad.main_dialog.QFileDialog.getOpenFileName',
                           return_value=(str(path), '')):
                    dialog._load_config()
                self.assertEqual(dialog._units_combo.currentData(), units)
                self.assertEqual(dialog._arrow_direction.currentData(), 'reverse')
                doc, _ = self.export('off', units=units)
                self.assertEqual(doc.header['$INSUNITS'], units)
                pipe = self.polylines(doc)[0]
                self.assertEqual(tuple(pipe.get_points('xy')[0]), (0, 0))
                self.assertEqual(tuple(pipe.get_points('xy')[-1]), (20, 0))
                close_without_prompt(dialog)

    def test_legacy_units_require_confirmation_and_arrows_reset_off(self):
        from gis_to_cad.main_dialog import MainDialog, QMessageBox
        path = self.folder / 'legacy.json'
        path.write_text(json.dumps({'dxf_units': 3, 'arrow_min_length': 15,
                                    'output_path': 'legacy.dxf', 'assets': {}}))
        dialog = MainDialog(settings=MemorySettings())
        dialog._arrow_direction.setCurrentIndex(dialog._arrow_direction.findData('forward'))
        dialog._mark_clean()
        with patch('gis_to_cad.main_dialog.QFileDialog.getOpenFileName',
                   return_value=(str(path), '')), \
             patch('gis_to_cad.main_dialog.QMessageBox.question', return_value=QMessageBox.No):
            dialog._load_config()
        self.assertNotEqual(dialog._out_edit.text(), 'legacy.dxf')
        self.assertEqual(dialog._arrow_direction.currentData(), 'forward')
        with patch('gis_to_cad.main_dialog.QFileDialog.getOpenFileName',
                   return_value=(str(path), '')), \
             patch('gis_to_cad.main_dialog.QMessageBox.question', return_value=QMessageBox.Yes), \
             patch('gis_to_cad.main_dialog.QMessageBox.information') as info:
            dialog._load_config()
        self.assertEqual(dialog._units_combo.currentData(), 21)
        self.assertEqual(dialog._arrow_direction.currentData(), 'off')
        self.assertEqual(dialog._out_edit.text(), 'legacy.dxf')
        self.assertIn('arrows are off', info.call_args.args[2])
        self.assertEqual(json.loads(path.read_text())['dxf_units'], 3)
        migrated_path = self.folder / 'migrated.json'
        with patch('gis_to_cad.main_dialog.QFileDialog.getSaveFileName',
                   return_value=(str(migrated_path), '')):
            dialog._save_config()
        saved = json.loads(migrated_path.read_text())
        self.assertEqual(saved['dxf_units'], 21)
        self.assertEqual(saved['arrow_direction'], 'off')
        close_without_prompt(dialog)

    def test_invalid_saved_arrow_direction_resets_off_with_warning(self):
        from gis_to_cad.main_dialog import MainDialog
        path = self.folder / 'invalid.json'
        path.write_text(json.dumps({'dxf_units': 6, 'arrow_direction': 'unexpected', 'assets': {}}))
        dialog = MainDialog(settings=MemorySettings())
        dialog._arrow_direction.setCurrentIndex(dialog._arrow_direction.findData('forward'))
        dialog._mark_clean()
        with patch('gis_to_cad.main_dialog.QFileDialog.getOpenFileName',
                   return_value=(str(path), '')), \
             patch('gis_to_cad.main_dialog.QMessageBox.information') as info:
            dialog._load_config()
        self.assertEqual(dialog._arrow_direction.currentData(), 'off')
        self.assertIn('Unrecognized arrow direction', info.call_args.args[2])
        close_without_prompt(dialog)


if __name__ == '__main__':
    unittest.main()
