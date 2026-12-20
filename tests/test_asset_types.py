"""Regression tests for water-main consolidation and storm forcemains."""
import copy
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from support import MemorySettings, close_without_prompt

from gis_to_cad.asset_config import ASSET_REGISTRY, migrate_water_main_config


class AssetTypeTests(unittest.TestCase):
    def test_registry_consolidates_water_and_adds_storm_forcemain(self):
        assets = {a.key: a for a in ASSET_REGISTRY}
        self.assertEqual(assets['water_main'].cad_layer, 'WM-PIPE')
        self.assertNotIn('water_transmission', assets)
        self.assertNotIn('water_forcemain', assets)
        storm = assets['storm_forcemain']
        self.assertEqual((storm.system, storm.geometry_type, storm.cad_layer),
                         ('storm', 'line', 'SW-FORCE'))
        self.assertEqual(assets['sanitary_forcemain'].cad_layer, 'SS-FORCE')

    def test_one_legacy_type_migrates_without_mutating_input(self):
        for key in ('water_transmission', 'water_forcemain'):
            with self.subTest(key=key):
                old = {'assets': {'water_main': {'enabled': False},
                                  key: {'enabled': True, 'layer_name': 'pipes',
                                        'field_map': {'diameter': 'SIZE'}}}}
                original = copy.deepcopy(old)
                migrated, notices = migrate_water_main_config(old)
                self.assertEqual(old, original)
                self.assertEqual(migrated['assets']['water_main'], old['assets'][key])
                self.assertNotIn(key, migrated['assets'])
                self.assertIn('WM-PIPE', notices[0])

    def test_multiple_enabled_water_types_are_rejected(self):
        for keys in (('water_main', 'water_transmission'),
                     ('water_transmission', 'water_forcemain')):
            with self.subTest(keys=keys):
                cfg = {'assets': {key: {'enabled': True} for key in keys}}
                with self.assertRaisesRegex(ValueError, 'multiple water main types'):
                    migrate_water_main_config(cfg)

    def test_disabled_legacy_types_do_not_conflict(self):
        cfg = {'assets': {'water_main': {'enabled': True, 'layer_name': 'main'},
                          'water_forcemain': {'enabled': False}}}
        migrated, notices = migrate_water_main_config(cfg)
        self.assertEqual(migrated['assets']['water_main']['layer_name'], 'main')
        self.assertEqual(notices, [])

    def test_legacy_named_custom_asset_is_not_migrated(self):
        cfg = {'custom_assets': [{'key': 'water_forcemain'}],
               'assets': {'water_forcemain': {'enabled': True}}}
        migrated, notices = migrate_water_main_config(cfg)
        self.assertIn('water_forcemain', migrated['assets'])
        self.assertEqual(notices, [])

    def test_existing_custom_storm_forcemain_is_preserved(self):
        cfg = {'custom_assets': [{'key': 'storm_forcemain', 'cad_layer': 'OLD'}],
               'assets': {'storm_forcemain': {'enabled': True, 'layer_name': 'old'}}}
        migrated, notices = migrate_water_main_config(cfg)
        key = migrated['custom_assets'][0]['key']
        self.assertNotEqual(key, 'storm_forcemain')
        self.assertEqual(migrated['custom_assets'][0]['cad_layer'], 'OLD')
        self.assertEqual(migrated['assets'][key]['layer_name'], 'old')
        self.assertNotIn('storm_forcemain', migrated['assets'])
        self.assertTrue(notices)


class ExportIntegrationTests(unittest.TestCase):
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
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def test_storm_forcemain_export_and_rendering_states(self):
        from gis_to_cad.dxf_exporter import export_to_dxf
        with tempfile.TemporaryDirectory() as folder:
            gpkg = str(Path(folder) / 'storm.gpkg')
            out = str(Path(folder) / 'storm.dxf')
            ds = self.ogr.GetDriverByName('GPKG').CreateDataSource(gpkg)
            layer = ds.CreateLayer('pipes', geom_type=self.ogr.wkbLineString)
            for name in ('DIAMETER', 'MATERIAL', 'STATUS'):
                layer.CreateField(self.ogr.FieldDefn(name, self.ogr.OFTString))
            for i, status in enumerate(('Active', 'Private', 'Abandoned')):
                f = self.ogr.Feature(layer.GetLayerDefn())
                for name, value in (('DIAMETER', '300'), ('MATERIAL', 'PVC'), ('STATUS', status)):
                    f.SetField(name, value)
                geom = self.ogr.Geometry(self.ogr.wkbLineString)
                geom.AddPoint_2D(0, i * 10)
                geom.AddPoint_2D(10, i * 10)
                f.SetGeometry(geom)
                layer.CreateFeature(f)
            layer = None
            ds = None
            asset = {'enabled': True, 'layer_name': 'pipes',
                     'field_map': {'diameter': 'DIAMETER', 'material': 'MATERIAL',
                                   'lifestatus': 'STATUS'},
                     'dashed_vals': ['Private'], 'abandoned_vals': ['Abandoned']}
            cfg = {'gpkg_path': gpkg, 'output_path': out, 'arrow_min_length': 0,
                   'assets': {'storm_forcemain': asset}}
            self.assertEqual(export_to_dxf(cfg), [])
            msp = self.ezdxf.readfile(out).modelspace()
            for suffix in ('PUB', 'PRV', 'ABN'):
                entities = msp.query(f'LWPOLYLINE[layer=="SW-FORCE-{suffix}"]')
                self.assertEqual(len(entities), 1, suffix)
            self.assertEqual(len(msp.query('TEXT[layer=="SW-FORCE-LBL"]')), 2)

            # Direct callers using an older setup must not silently lose data.
            cfg['assets'] = {'water_transmission': asset}
            warnings = export_to_dxf(cfg)
            self.assertIn('WM-PIPE', warnings[0])
            old_msp = self.ezdxf.readfile(out).modelspace()
            self.assertEqual(len(old_msp.query('LWPOLYLINE[layer=="WM-PIPE-PUB"]')), 1)
            self.assertEqual(len(old_msp.query('LWPOLYLINE[layer=="WM-PIPE-PRV"]')), 1)
            self.assertEqual(len(old_msp.query('LWPOLYLINE[layer=="WM-PIPE-ABN"]')), 1)

    def test_dialog_shows_updated_registry_and_preserves_custom_asset(self):
        from gis_to_cad.main_dialog import MainDialog
        dialog = MainDialog(settings=MemorySettings())
        self.assertIn('water_main', dialog._asset_rows)
        self.assertNotIn('water_transmission', dialog._asset_rows)
        self.assertNotIn('water_forcemain', dialog._asset_rows)
        self.assertIn('storm_forcemain', dialog._asset_rows)
        cfg = {'custom_assets': [{'key': 'storm_forcemain', 'display_name': 'Old Custom',
                                  'system': 'storm', 'geometry_type': 'line',
                                  'cad_layer': 'OLD', 'fields': []}],
               'assets': {'storm_forcemain': {'enabled': True}}}
        migrated, _ = migrate_water_main_config(cfg)
        custom_key = migrated['custom_assets'][0]['key']
        dialog._apply_config(migrated)
        self.assertIn('storm_forcemain', dialog._asset_rows)
        self.assertIn(custom_key, dialog._asset_rows)
        self.assertTrue(dialog._asset_rows[custom_key].is_enabled())
        close_without_prompt(dialog)

    def test_load_setup_migrates_or_warns_before_applying(self):
        from gis_to_cad.main_dialog import MainDialog
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'setup.json'
            dialog = MainDialog(settings=MemorySettings())
            cfg = {'assets': {'water_transmission': {'enabled': True,
                                                      'field_map': {'diameter': 'SIZE'}}}}
            path.write_text(json.dumps(cfg))
            with patch('gis_to_cad.main_dialog.QFileDialog.getOpenFileName',
                       return_value=(str(path), '')), \
                 patch('gis_to_cad.main_dialog.QMessageBox.information') as info:
                dialog._load_config()
                self.assertTrue(dialog._asset_rows['water_main'].is_enabled())
                self.assertEqual(dialog._asset_rows['water_main'].get_field_map()['diameter'], 'SIZE')
                info.assert_called_once()

            cfg['assets']['water_forcemain'] = {'enabled': True}
            cfg['output_path'] = 'must-not-be-applied.dxf'
            path.write_text(json.dumps(cfg))
            with patch('gis_to_cad.main_dialog.QFileDialog.getOpenFileName',
                       return_value=(str(path), '')), \
                 patch('gis_to_cad.main_dialog.QMessageBox.warning') as warning:
                dialog._load_config()
                warning.assert_called_once()
                self.assertNotEqual(dialog._out_edit.text(), cfg['output_path'])
            close_without_prompt(dialog)


if __name__ == '__main__':
    unittest.main()
