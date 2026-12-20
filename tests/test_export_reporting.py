"""Export failures, accurate skip reporting and safe-output regression tests."""
import os
import stat
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from support import MemorySettings, close_without_prompt


class ExportReportingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        try:
            from qgis.core import QgsApplication
            from qgis.PyQt.QtCore import QEventLoop, QTimer
            from qgis.PyQt.QtTest import QSignalSpy
            from osgeo import ogr
            import ezdxf
        except ImportError as exc:
            raise unittest.SkipTest(f'QGIS, GDAL and ezdxf required: {exc}')
        cls.app = QgsApplication.instance()
        if cls.app is None:
            cls.app = QgsApplication([], False)
            cls.app.initQgis()
        cls.ogr = ogr
        cls.ezdxf = ezdxf
        cls.QEventLoop = QEventLoop
        cls.QTimer = QTimer
        cls.QSignalSpy = QSignalSpy

    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.folder = Path(self.tempdir.name)
        self.gpkg = self.folder / 'source.gpkg'
        ds = self.ogr.GetDriverByName('GPKG').CreateDataSource(str(self.gpkg))
        for name, wkts in (
            ('mixed', ['LINESTRING (0 0, 20 0)', None, 'POINT (1 2)',
                       'LINESTRING (3 3, 3 3)',
                       'MULTILINESTRING ((0 10, 20 10), (3 3, 3 3))',
                       'CIRCULARSTRING (0 0, 5 5, 10 0)']),
            ('points', ['POINT (1 2)', 'MULTIPOINT ((3 4), (5 6))']),
            ('areas', ['POLYGON ((0 0, 10 0, 10 10, 0 0))',
                       'POLYGON ((0 0, 10 10, 0 10, 10 0, 0 0))']),
            ('empty', []),
        ):
            layer = ds.CreateLayer(name, geom_type=self.ogr.wkbUnknown)
            for field in ('SIZE', 'OWNER'):
                layer.CreateField(self.ogr.FieldDefn(field, self.ogr.OFTString))
            for wkt in wkts:
                feature = self.ogr.Feature(layer.GetLayerDefn())
                feature.SetField('SIZE', '300')
                # OWNER deliberately left NULL to verify it isn't treated as private.
                if wkt is not None:
                    feature.SetGeometry(self.ogr.CreateGeometryFromWkt(wkt))
                layer.CreateFeature(feature)
            layer = None
        ds = None
        self.output = self.folder / 'out.dxf'
        self.asset = {'enabled': True, 'layer_name': 'mixed',
                      'field_map': {'diameter': 'SIZE', 'material': 'MISSING', 'ownership': 'OWNER'},
                      'public_owner_vals': ['Public']}
        self.config = {'gpkg_path': str(self.gpkg), 'output_path': str(self.output),
                       'assets': {'water_main': self.asset}, 'arrow_direction': 'off'}

    def test_skip_counts_missing_columns_and_null_ownership(self):
        from gis_to_cad.dxf_exporter import export_to_dxf
        progress = []
        warnings = export_to_dxf(self.config, progress_cb=lambda message, percent: progress.append(message))
        text = '\n'.join(warnings)
        self.assertIn('mapped columns not found: MISSING', text)
        self.assertIn('skipped 4 feature(s)', text)
        self.assertIn('1 null or empty geometry', text)
        self.assertIn('1 incompatible geometry (expected line)', text)
        self.assertIn('1 degenerate or nonfinite geometry', text)
        self.assertIn('1 unsupported curved geometry', text)
        self.assertIn('skipped 1 invalid or degenerate part(s)', text)
        self.assertTrue(any('2 features written; 4 skipped' in message for message in progress))
        doc = self.ezdxf.readfile(self.output)
        self.assertEqual(len(doc.modelspace().query('LWPOLYLINE[layer=="WM-PIPE-PUB"]')), 2)
        self.assertEqual(len(doc.modelspace().query('LWPOLYLINE[layer=="WM-PIPE-PRV"]')), 0)

    def test_multipart_points_are_skipped_with_warning_not_crash(self):
        from gis_to_cad.dxf_exporter import export_to_dxf
        config = {**self.config, 'assets': {'hydrant': {'enabled': True, 'layer_name': 'points'}}}
        warnings = export_to_dxf(config)
        self.assertTrue(any('1 unsupported multipart point geometry' in w for w in warnings))
        self.assertEqual(len(self.ezdxf.readfile(self.output).modelspace().query('INSERT')), 1)

    def test_invalid_polygon_topology_warns_but_preserves_outline(self):
        from gis_to_cad.dxf_exporter import export_to_dxf
        definition = {'key': 'custom_area', 'display_name': 'Custom Area', 'system': 'storm',
                      'geometry_type': 'polygon', 'cad_layer': 'C-AREA', 'cad_color': 3,
                      'fields': []}
        config = {**self.config, 'assets': {'custom_area': {'enabled': True, 'layer_name': 'areas'}},
                  'custom_assets': [definition]}
        warnings = export_to_dxf(config)
        self.assertTrue(any('1 polygon(s) have invalid topology' in w for w in warnings))
        self.assertTrue(any('outlines were exported' in w for w in warnings))
        doc = self.ezdxf.readfile(self.output)
        self.assertEqual(len(doc.modelspace().query('LWPOLYLINE[layer=="C-AREA"]')), 2)

    def test_missing_point_symbol_is_reported_without_false_feature_count(self):
        from gis_to_cad.dxf_exporter import export_to_dxf
        definition = {'key': 'bad_point', 'display_name': 'Bad Point', 'system': 'water',
                      'geometry_type': 'point', 'cad_layer': 'BAD', 'cad_color': 4,
                      'symbol_shape': '', 'fields': []}
        config = {**self.config, 'assets': {'water_main': self.asset,
                                             'bad_point': {'enabled': True, 'layer_name': 'points'}},
                  'custom_assets': [definition]}
        progress = []
        warnings = export_to_dxf(config, lambda message, pct: progress.append(message))
        self.assertTrue(any('1 missing or unsupported point symbol' in w for w in warnings))
        self.assertTrue(any('0 features written; 2 skipped' in message for message in progress))
        self.assertEqual(len(self.ezdxf.readfile(self.output).modelspace().query('INSERT')), 0)

    def test_partial_layers_warn_but_zero_features_do_not_replace_output(self):
        from gis_to_cad.dxf_exporter import export_to_dxf
        config = {**self.config, 'assets': {'water_main': self.asset,
                                            'storm_main': {'enabled': True, 'layer_name': 'missing'}}}
        warnings = export_to_dxf(config)
        self.assertTrue(any("could not open layer 'missing'" in w for w in warnings))
        self.assertTrue(self.output.exists())
        self.output.write_text('ORIGINAL DXF')
        config['assets'] = {'water_main': {'enabled': True, 'layer_name': 'empty'}}
        with self.assertRaisesRegex(ValueError, 'No features were exported'):
            export_to_dxf(config)
        self.assertEqual(self.output.read_text(), 'ORIGINAL DXF')

    def test_unsafe_paths_are_rejected_without_modifying_input(self):
        from gis_to_cad.dxf_exporter import validate_export_paths
        with self.assertRaisesRegex(ValueError, 'must not overwrite'):
            validate_export_paths(str(self.gpkg), str(self.gpkg))
        with self.assertRaisesRegex(ValueError, 'must end in .dxf'):
            validate_export_paths(str(self.gpkg), str(self.folder / 'not-a-dxf.gpkg'))
        with self.assertRaisesRegex(ValueError, 'folder does not exist'):
            validate_export_paths(str(self.gpkg), str(self.folder / 'missing' / 'out.dxf'))
        hardlink = self.folder / 'hardlink.dxf'
        try:
            os.link(self.gpkg, hardlink)
        except OSError as exc:
            self.skipTest(f'hardlinks unavailable: {exc}')
        with self.assertRaisesRegex(ValueError, 'must not overwrite'):
            validate_export_paths(str(self.gpkg), str(hardlink))
        self.assertTrue(self.gpkg.exists())

    def test_failed_write_or_replace_preserves_existing_file_and_cleans_temp(self):
        from gis_to_cad.dxf_exporter import export_to_dxf
        self.output.write_text('ORIGINAL DXF')
        for target in ('ezdxf.document.Drawing.saveas', 'gis_to_cad.dxf_exporter.os.replace'):
            with self.subTest(target=target), patch(target, side_effect=OSError('simulated disk failure')):
                with self.assertRaisesRegex(OSError, 'simulated disk failure'):
                    export_to_dxf(self.config)
                self.assertEqual(self.output.read_text(), 'ORIGINAL DXF')
                self.assertEqual(list(self.folder.glob('.out.dxf.*.tmp')), [])

    def test_successful_replacement_preserves_permissions_and_symlink(self):
        from gis_to_cad.dxf_exporter import export_to_dxf
        target = self.folder / 'target.dxf'
        target.write_text('old')
        target.chmod(0o640)
        try:
            self.output.symlink_to(target.name)
        except OSError as exc:
            self.skipTest(f'symlinks unavailable: {exc}')
        export_to_dxf(self.config)
        self.assertTrue(self.output.is_symlink())
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o640)
        self.assertEqual(self.ezdxf.readfile(target).dxfversion, 'AC1024')
        self.assertEqual(list(self.folder.glob('.target.dxf.*.tmp')), [])

    def test_worker_emits_success_or_failure_without_raising(self):
        from gis_to_cad.main_dialog import ExportWorker
        worker = ExportWorker(self.config)
        success = self.QSignalSpy(worker.succeeded)
        failure = self.QSignalSpy(worker.failed)
        with patch('gis_to_cad.dxf_exporter.export_to_dxf', return_value=['partial warning']):
            worker.run()
        self.assertEqual(list(success[0][0]), ['partial warning'])
        self.assertEqual(len(failure), 0)
        with patch('gis_to_cad.dxf_exporter.export_to_dxf', side_effect=OSError('disk full')):
            worker.run()
        self.assertEqual(len(failure), 1)
        self.assertIn('disk full', failure[0][0])

    def make_dialog(self):
        from gis_to_cad.main_dialog import MainDialog
        dialog = MainDialog(settings=MemorySettings())
        self.addCleanup(close_without_prompt, dialog)
        dialog._gpkg_edit.setText(str(self.gpkg))
        dialog._on_gpkg_changed()
        dialog._out_edit.setText(str(self.output))
        dialog._asset_rows['water_main'].load_from_dict(self.asset)
        return dialog

    def wait_for_worker(self, dialog):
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
        self.assertTrue(worker.isFinished(), 'worker did not finish')

    def test_gui_blocks_enabled_assets_without_source_layer(self):
        dialog = self.make_dialog()
        dialog._asset_rows['storm_main']._chk.setChecked(True)
        with patch('gis_to_cad.main_dialog.ExportWorker') as worker, \
             patch('gis_to_cad.main_dialog.QMessageBox.warning') as warning:
            dialog._start_export()
        worker.assert_not_called()
        self.assertEqual(warning.call_args.args[1], 'Missing Asset Layers')
        self.assertIn('Storm Sewer Main', warning.call_args.args[2])

    def test_gui_confirms_before_replacing_an_existing_dxf(self):
        from qgis.PyQt.QtWidgets import QMessageBox
        dialog = self.make_dialog()
        self.output.write_text('ORIGINAL DXF')
        with patch('gis_to_cad.main_dialog.ExportWorker') as worker, \
             patch('gis_to_cad.main_dialog.QMessageBox.question', return_value=QMessageBox.No):
            dialog._start_export()
        worker.assert_not_called()
        self.assertEqual(self.output.read_text(), 'ORIGINAL DXF')
        with patch('gis_to_cad.main_dialog.ExportWorker') as worker, \
             patch('gis_to_cad.main_dialog.QMessageBox.question', return_value=QMessageBox.Yes):
            worker.return_value.isRunning.return_value = False
            dialog._start_export()
        worker.return_value.start.assert_called_once()

    def test_real_export_of_empty_layer_fails_without_creating_dxf(self):
        dialog = self.make_dialog()
        dialog._asset_rows['water_main'].set_layer_name('empty')
        with patch('gis_to_cad.main_dialog.QMessageBox.critical') as error:
            dialog._start_export()
            self.wait_for_worker(dialog)
        self.assertIn('No features were exported', error.call_args.args[2])
        self.assertTrue(dialog._export_btn.isEnabled())
        self.assertEqual(dialog._status_lbl.text(), 'Export failed.')
        self.assertFalse(self.output.exists())

    def test_real_partial_export_saves_dxf_and_displays_warnings(self):
        dialog = self.make_dialog()
        with patch('gis_to_cad.main_dialog.QMessageBox.warning') as warning:
            dialog._start_export()
            self.wait_for_worker(dialog)
        self.assertIn('skipped 4 feature(s)', warning.call_args.args[2])
        self.assertEqual(dialog._status_lbl.text(), 'Export complete with warnings.')
        self.assertTrue(dialog._export_btn.isEnabled())
        self.assertTrue(self.output.exists())
        self.assertEqual(len(self.ezdxf.readfile(self.output).modelspace().query('LWPOLYLINE')), 2)

    def test_real_thread_failure_restores_ui_and_reports_error(self):
        dialog = self.make_dialog()
        with patch('gis_to_cad.dxf_exporter.export_to_dxf', side_effect=OSError('disk full')), \
             patch('gis_to_cad.main_dialog.QMessageBox.critical') as error:
            dialog._start_export()
            self.assertFalse(dialog._export_btn.isEnabled())
            self.wait_for_worker(dialog)
        self.assertTrue(dialog._export_btn.isEnabled())
        self.assertIsNone(dialog._worker)
        self.assertEqual(dialog._status_lbl.text(), 'Export failed.')
        self.assertIn('disk full', error.call_args.args[2])
        self.assertFalse(self.output.exists())

    def test_real_thread_partial_success_surfaces_warnings(self):
        dialog = self.make_dialog()
        with patch('gis_to_cad.dxf_exporter.export_to_dxf', return_value=['some features skipped']), \
             patch('gis_to_cad.main_dialog.QMessageBox.warning') as warning:
            dialog._start_export()
            self.wait_for_worker(dialog)
        self.assertEqual(dialog._status_lbl.text(), 'Export complete with warnings.')
        self.assertEqual(warning.call_args.args[1], 'Export Complete (with warnings)')
        self.assertIn('some features skipped', warning.call_args.args[2])
        self.assertTrue(dialog._export_btn.isEnabled())

    def test_real_thread_success_reports_actual_original_path(self):
        dialog = self.make_dialog()
        def slow_success(config, progress_cb=None):
            time.sleep(0.05)
            return []
        with patch('gis_to_cad.dxf_exporter.export_to_dxf', side_effect=slow_success), \
             patch('gis_to_cad.main_dialog.QMessageBox.information') as success:
            dialog._start_export()
            dialog._out_edit.setText(str(self.folder / 'changed.dxf'))
            self.wait_for_worker(dialog)
        self.assertTrue(dialog._export_btn.isEnabled())
        self.assertEqual(dialog._status_lbl.text(), 'Export complete.')
        self.assertIn(str(self.output), success.call_args.args[2])
        self.assertNotIn('changed.dxf', success.call_args.args[2])

    def test_close_and_duplicate_export_blocked_while_worker_running(self):
        dialog = self.make_dialog()
        fake = Mock()
        fake.isRunning.return_value = True
        dialog._worker = fake
        dialog.show()
        with patch('gis_to_cad.main_dialog.QMessageBox.warning') as warning, \
             patch('gis_to_cad.main_dialog.QMessageBox.question') as unsaved:
            self.assertFalse(dialog.close())
            dialog._start_export()
        self.assertTrue(dialog.isVisible())
        self.assertEqual(warning.call_count, 2)
        unsaved.assert_not_called()
        fake.isRunning.return_value = False
        dialog._worker = None


if __name__ == '__main__':
    unittest.main()
