"""Unsaved setup prompts, atomic saves and last-used-profile regression tests."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from support import MemorySettings, close_without_prompt


class SetupMemoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        try:
            from qgis.core import QgsApplication
            from qgis.PyQt.QtWidgets import QMessageBox
            from qgis.PyQt.QtCore import QSaveFile, Qt
            from qgis.PyQt.QtTest import QTest
            from osgeo import ogr
        except ImportError as exc:
            raise unittest.SkipTest(f'QGIS and GDAL required: {exc}')
        cls.app = QgsApplication.instance()
        if cls.app is None:
            cls.app = QgsApplication([], False)
            cls.app.initQgis()
        cls.ogr = ogr
        cls.QMessageBox = QMessageBox
        cls.QSaveFile = QSaveFile
        cls.Qt = Qt
        cls.QTest = QTest

    def setUp(self):
        from gis_to_cad.main_dialog import MainDialog
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.folder = Path(self.tempdir.name)
        self.settings = MemorySettings()
        self.dialog = MainDialog(settings=self.settings)
        self.addCleanup(close_without_prompt, self.dialog)

    def make_gpkg(self):
        gpkg = self.folder / 'source.gpkg'
        ds = self.ogr.GetDriverByName('GPKG').CreateDataSource(str(gpkg))
        layer = ds.CreateLayer('pipes', geom_type=self.ogr.wkbLineString)
        layer.CreateField(self.ogr.FieldDefn('SIZE', self.ogr.OFTString))
        feature = self.ogr.Feature(layer.GetLayerDefn())
        feature.SetField('SIZE', '300')
        geom = self.ogr.Geometry(self.ogr.wkbLineString)
        geom.AddPoint_2D(0, 0)
        geom.AddPoint_2D(20, 0)
        feature.SetGeometry(geom)
        layer.CreateFeature(feature)
        feature = geom = layer = ds = None
        return gpkg

    def save_to(self, path):
        with patch('gis_to_cad.main_dialog.QFileDialog.getSaveFileName', return_value=(str(path), '')):
            return self.dialog._save_config()

    def test_clean_close_and_reverted_change_do_not_prompt(self):
        self.assertFalse(self.dialog._has_unsaved_changes())
        self.dialog._lbl_height.setValue(2)
        self.assertTrue(self.dialog._has_unsaved_changes())
        self.dialog._lbl_height.setValue(1)
        self.assertFalse(self.dialog._has_unsaved_changes())
        self.dialog.show()
        with patch('gis_to_cad.main_dialog.QMessageBox.question') as question:
            self.assertTrue(self.dialog.close())
        question.assert_not_called()

    def test_all_setup_categories_are_tracked(self):
        row = self.dialog._asset_rows['water_main']
        changes = [
            lambda: self.dialog._gpkg_edit.setText('source.gpkg'),
            lambda: self.dialog._out_edit.setText('export.dxf'),
            lambda: self.dialog._lbl_height.setValue(2),
            lambda: self.dialog._arrow_direction.setCurrentIndex(self.dialog._arrow_direction.findData('forward')),
            lambda: setattr(self.dialog, '_lineweights', {'active': 25}),
            lambda: row._field_map.update({'diameter': 'SIZE'}),
            lambda: setattr(row, '_label_settings', {'mode': 'disabled'}),
            lambda: setattr(row, '_arrow_size', {'length': 4, 'width': 2}),
            lambda: setattr(row, '_lineweights', {'active': 35}),
            lambda: self.dialog._add_custom_asset({'key': 'custom', 'display_name': 'Custom',
                'system': 'water', 'geometry_type': 'line', 'cad_layer': 'C-PIPE',
                'cad_color': 4, 'fields': []}),
        ]
        for change in changes:
            with self.subTest(change=change):
                self.dialog._mark_clean()
                change()
                self.assertTrue(self.dialog._has_unsaved_changes())

    def test_cancel_close_and_discard_restore_saved_state(self):
        self.dialog._out_edit.setText('saved.dxf')
        self.assertTrue(self.save_to(self.folder / 'setup.json'))
        self.dialog._out_edit.setText('changed.dxf')
        self.dialog._add_custom_asset({'key': 'custom', 'display_name': 'Custom', 'system': 'water',
                                       'geometry_type': 'line', 'cad_layer': 'C-PIPE',
                                       'cad_color': 4, 'fields': []})
        self.dialog.show()
        with patch('gis_to_cad.main_dialog.QMessageBox.question', return_value=self.QMessageBox.Cancel):
            self.assertFalse(self.dialog.close())
        self.assertTrue(self.dialog.isVisible())
        self.assertEqual(self.dialog._out_edit.text(), 'changed.dxf')
        with patch('gis_to_cad.main_dialog.QMessageBox.question', return_value=self.QMessageBox.Discard):
            self.assertTrue(self.dialog.close())
        self.assertFalse(self.dialog.isVisible())
        self.assertEqual(self.dialog._out_edit.text(), 'saved.dxf')
        self.assertNotIn('custom', self.dialog._asset_rows)
        self.assertFalse(self.dialog._has_unsaved_changes())

    def test_save_on_close_and_auto_restore_last_successful_setup(self):
        from gis_to_cad.main_dialog import MainDialog
        gpkg = self.make_gpkg()
        self.dialog._gpkg_edit.setText(str(gpkg))
        self.dialog._on_gpkg_changed()
        row = self.dialog._asset_rows['water_main']
        row.load_from_dict({'enabled': True, 'layer_name': 'pipes',
                            'field_map': {'diameter': 'SIZE'},
                            'label_settings': {'mode': 'custom', 'fields': ['SIZE'],
                                               'height': 2.0}})
        self.dialog._arrow_direction.setCurrentIndex(self.dialog._arrow_direction.findData('forward'))
        self.dialog._lineweights = {'active': 25}
        self.dialog._add_custom_asset({'key': 'custom', 'display_name': 'Custom', 'system': 'water',
                                       'geometry_type': 'line', 'cad_layer': 'C-PIPE',
                                       'cad_color': 4, 'fields': [], 'source_layer': 'pipes'})
        self.dialog._asset_rows['custom'].load_from_dict(
            {'enabled': True, 'layer_name': 'pipes', 'arrow_size': {'length': 4, 'width': 2}})
        self.dialog.show()
        path = self.folder / 'setup.json'
        with patch('gis_to_cad.main_dialog.QMessageBox.question', return_value=self.QMessageBox.Save), \
             patch('gis_to_cad.main_dialog.QFileDialog.getSaveFileName', return_value=(str(path), '')):
            self.assertTrue(self.dialog.close())
        self.assertTrue(path.exists())
        self.assertFalse(self.dialog._has_unsaved_changes())
        self.assertEqual(self.settings.value(MainDialog.LAST_SETUP_KEY), str(path))
        restored = MainDialog(settings=self.settings)
        self.addCleanup(close_without_prompt, restored)
        self.assertEqual(restored._gpkg_edit.text(), str(gpkg))
        self.assertEqual(restored._asset_rows['water_main'].get_layer_name(), 'pipes')
        self.assertEqual(restored._asset_rows['water_main'].get_label_settings()['fields'], ['SIZE'])
        self.assertEqual(restored._arrow_direction.currentData(), 'forward')
        self.assertEqual(restored._lineweights, {'active': 25})
        self.assertEqual(restored._asset_rows['custom'].get_arrow_size(), {'length': 4, 'width': 2})
        self.assertEqual(restored._asset_rows['custom'].get_layer_name(), 'pipes')
        self.assertFalse(restored._has_unsaved_changes())

    def test_cancelled_save_or_failed_save_keeps_dialog_open(self):
        self.dialog._out_edit.setText('changed.dxf')
        self.dialog.show()
        with patch('gis_to_cad.main_dialog.QMessageBox.question', return_value=self.QMessageBox.Save), \
             patch('gis_to_cad.main_dialog.QFileDialog.getSaveFileName', return_value=('', '')):
            self.assertFalse(self.dialog.close())
        self.assertTrue(self.dialog.isVisible())
        self.assertTrue(self.dialog._has_unsaved_changes())
        self.assertEqual(self.settings.values, {})
        bad = self.folder / 'missing-directory' / 'settings.json'
        with patch('gis_to_cad.main_dialog.QMessageBox.question', return_value=self.QMessageBox.Save), \
             patch('gis_to_cad.main_dialog.QFileDialog.getSaveFileName', return_value=(str(bad), '')), \
             patch('gis_to_cad.main_dialog.QMessageBox.critical') as error:
            self.assertFalse(self.dialog.close())
        error.assert_called_once()
        self.assertTrue(self.dialog.isVisible())
        self.assertTrue(self.dialog._has_unsaved_changes())
        self.assertEqual(self.settings.values, {})

    def test_failed_atomic_commit_preserves_existing_profile(self):
        path = self.folder / 'existing.json'
        path.write_text('ORIGINAL CONTENT')
        self.dialog._out_edit.setText('changed.dxf')
        real_save_file = self.QSaveFile(str(path))
        wrapped = Mock(wraps=real_save_file)
        wrapped.commit.return_value = False
        wrapped.errorString.return_value = 'simulated commit failure'
        with patch('gis_to_cad.main_dialog.QSaveFile', return_value=wrapped), \
             patch('gis_to_cad.main_dialog.QFileDialog.getSaveFileName', return_value=(str(path), '')), \
             patch('gis_to_cad.main_dialog.QMessageBox.critical') as error:
            self.assertFalse(self.dialog._save_config())
        error.assert_called_once()
        self.assertEqual(path.read_text(), 'ORIGINAL CONTENT')
        self.assertTrue(self.dialog._has_unsaved_changes())
        self.assertEqual(self.settings.values, {})

    def test_close_button_honours_cancel_and_discard(self):
        from qgis.PyQt.QtWidgets import QPushButton
        button = next(b for b in self.dialog.findChildren(QPushButton) if b.text() == 'Close')
        self.dialog._out_edit.setText('changed.dxf')
        self.dialog.show()
        with patch('gis_to_cad.main_dialog.QMessageBox.question', return_value=self.QMessageBox.Cancel):
            self.QTest.mouseClick(button, self.Qt.LeftButton)
        self.assertTrue(self.dialog.isVisible())
        with patch('gis_to_cad.main_dialog.QMessageBox.question', return_value=self.QMessageBox.Discard):
            self.QTest.mouseClick(button, self.Qt.LeftButton)
        self.assertFalse(self.dialog.isVisible())
        self.assertEqual(self.dialog._out_edit.text(), '')

    def test_escape_honours_cancel_and_discard(self):
        self.dialog._out_edit.setText('changed.dxf')
        self.dialog.show()
        with patch('gis_to_cad.main_dialog.QMessageBox.question', return_value=self.QMessageBox.Cancel):
            self.QTest.keyClick(self.dialog, self.Qt.Key_Escape)
        self.assertTrue(self.dialog.isVisible())
        with patch('gis_to_cad.main_dialog.QMessageBox.question', return_value=self.QMessageBox.Discard):
            self.QTest.keyClick(self.dialog, self.Qt.Key_Escape)
        self.assertFalse(self.dialog.isVisible())
        self.assertEqual(self.dialog._out_edit.text(), '')

    def test_plugin_unload_attempts_prompt_but_cannot_cancel_host_unload(self):
        from gis_to_cad.gis_to_cad_plugin import GisToCadPlugin
        iface = Mock()
        plugin = GisToCadPlugin(iface)
        plugin.action = object()
        plugin.dialog = self.dialog
        self.dialog._out_edit.setText('changed.dxf')
        self.dialog.show()
        with patch('gis_to_cad.main_dialog.QMessageBox.question', return_value=self.QMessageBox.Cancel):
            plugin.unload()
        self.assertTrue(self.dialog.isVisible())
        self.assertTrue(self.dialog._has_unsaved_changes())
        iface.removePluginMenu.assert_called_once()
        iface.removeToolBarIcon.assert_called_once()

    def test_missing_remembered_profile_is_non_destructive(self):
        from gis_to_cad.main_dialog import MainDialog
        path = str(self.folder / 'missing.json')
        settings = MemorySettings({MainDialog.LAST_SETUP_KEY: path})
        dialog = MainDialog(settings=settings)
        self.addCleanup(close_without_prompt, dialog)
        self.assertIn('Previous setup not found', dialog._status_lbl.text())
        self.assertFalse(dialog._has_unsaved_changes())
        self.assertEqual(settings.value(MainDialog.LAST_SETUP_KEY), path)

    def test_corrupt_remembered_profile_does_not_replace_current_setup(self):
        from gis_to_cad.main_dialog import MainDialog
        path = self.folder / 'bad.json'
        path.write_text('{not json')
        settings = MemorySettings({MainDialog.LAST_SETUP_KEY: str(path)})
        with patch('gis_to_cad.main_dialog.QMessageBox.critical') as error:
            dialog = MainDialog(settings=settings)
        self.addCleanup(close_without_prompt, dialog)
        error.assert_called_once()
        self.assertFalse(dialog._has_unsaved_changes())
        self.assertEqual(dialog._out_edit.text(), '')
        self.assertEqual(settings.value(MainDialog.LAST_SETUP_KEY), str(path))

    def test_missing_source_preserves_saved_layer_name(self):
        from gis_to_cad.main_dialog import MainDialog
        gpkg = self.make_gpkg()
        self.dialog._gpkg_edit.setText(str(gpkg))
        self.dialog._on_gpkg_changed()
        self.dialog._asset_rows['water_main'].load_from_dict({'enabled': True, 'layer_name': 'pipes'})
        path = self.folder / 'profile.json'
        self.assertTrue(self.save_to(path))
        gpkg.unlink()
        with patch('gis_to_cad.main_dialog.QMessageBox.information') as info:
            restored = MainDialog(settings=self.settings)
        self.addCleanup(close_without_prompt, restored)
        info.assert_called_once()
        row = restored._asset_rows['water_main']
        self.assertEqual(row.get_layer_name(), 'pipes')
        self.assertIn('[unavailable]', row._layer_combo.currentText())
        self.assertFalse(restored._has_unsaved_changes())
        self.assertEqual(restored._collect_config()['assets']['water_main']['layer_name'], 'pipes')

    def test_loading_new_profile_prompts_and_invalid_load_preserves_edits(self):
        from gis_to_cad.main_dialog import MainDialog
        valid = self.folder / 'new.json'
        valid.write_text(json.dumps({'output_path': 'new.dxf', 'arrow_direction': 'off', 'assets': {}}))
        invalid = self.folder / 'invalid.json'
        invalid.write_text('{not json')
        self.dialog._out_edit.setText('unsaved.dxf')
        self.dialog._add_custom_asset({'key': 'old_custom', 'display_name': 'Old', 'system': 'water',
                                       'geometry_type': 'line', 'cad_layer': 'OLD',
                                       'cad_color': 4, 'fields': []})
        with patch('gis_to_cad.main_dialog.QFileDialog.getOpenFileName', return_value=(str(valid), '')), \
             patch('gis_to_cad.main_dialog.QMessageBox.question', return_value=self.QMessageBox.Cancel):
            self.assertFalse(self.dialog._load_config())
        self.assertEqual(self.dialog._out_edit.text(), 'unsaved.dxf')
        with patch('gis_to_cad.main_dialog.QFileDialog.getOpenFileName', return_value=(str(invalid), '')), \
             patch('gis_to_cad.main_dialog.QMessageBox.question', return_value=self.QMessageBox.Discard), \
             patch('gis_to_cad.main_dialog.QMessageBox.critical') as error:
            self.assertFalse(self.dialog._load_config())
        error.assert_called_once()
        self.assertEqual(self.dialog._out_edit.text(), 'unsaved.dxf')
        self.assertIn('old_custom', self.dialog._asset_rows)
        self.assertTrue(self.dialog._has_unsaved_changes())
        with patch('gis_to_cad.main_dialog.QFileDialog.getOpenFileName', return_value=(str(valid), '')), \
             patch('gis_to_cad.main_dialog.QMessageBox.question', return_value=self.QMessageBox.Discard):
            self.assertTrue(self.dialog._load_config())
        self.assertEqual(self.dialog._out_edit.text(), 'new.dxf')
        self.assertNotIn('old_custom', self.dialog._asset_rows)
        self.assertFalse(self.dialog._has_unsaved_changes())
        self.assertEqual(self.settings.value(MainDialog.LAST_SETUP_KEY), str(valid))

    def test_loading_new_profile_can_save_previous_edits_first(self):
        new = self.folder / 'new.json'
        new.write_text(json.dumps({'output_path': 'new.dxf', 'arrow_direction': 'off', 'assets': {}}))
        old = self.folder / 'previous.json'
        self.dialog._out_edit.setText('previous.dxf')
        with patch('gis_to_cad.main_dialog.QFileDialog.getOpenFileName', return_value=(str(new), '')), \
             patch('gis_to_cad.main_dialog.QMessageBox.question', return_value=self.QMessageBox.Save), \
             patch('gis_to_cad.main_dialog.QFileDialog.getSaveFileName', return_value=(str(old), '')):
            self.assertTrue(self.dialog._load_config())
        self.assertEqual(json.loads(old.read_text())['output_path'], 'previous.dxf')
        self.assertEqual(self.dialog._out_edit.text(), 'new.dxf')
        self.assertFalse(self.dialog._has_unsaved_changes())

    def test_remembered_setup_survives_new_processes_using_qgis_settings(self):
        config_dir = self.folder / 'isolated-config'
        data_dir = self.folder / 'isolated-data'
        profile = self.folder / 'persistent.json'
        env = os.environ.copy()
        env.update({'HOME': str(self.folder), 'XDG_CONFIG_HOME': str(config_dir),
                    'XDG_DATA_HOME': str(data_dir), 'QT_QPA_PLATFORM': 'offscreen',
                    'QGIS_CUSTOM_CONFIG_PATH': str(self.folder / 'isolated-qgis')})
        save = '''\nfrom unittest.mock import patch\nfrom qgis.core import QgsApplication\nfrom gis_to_cad.main_dialog import MainDialog\napp = QgsApplication([], False); app.initQgis()\ndialog = MainDialog()\ndialog._out_edit.setText('persisted.dxf')\nwith patch('gis_to_cad.main_dialog.QFileDialog.getSaveFileName', return_value=(PROFILE, '')):\n    assert dialog._save_config()\n'''.replace('PROFILE', repr(str(profile)))
        restore = '''\nfrom qgis.core import QgsApplication\nfrom gis_to_cad.main_dialog import MainDialog\napp = QgsApplication([], False); app.initQgis()\ndialog = MainDialog()\nassert dialog._out_edit.text() == 'persisted.dxf'\nassert not dialog._has_unsaved_changes()\nprint('restored')\n'''
        subprocess.run([sys.executable, '-c', save], env=env, check=True,
                       capture_output=True, text=True, timeout=30)
        result = subprocess.run([sys.executable, '-c', restore], env=env, check=True,
                                capture_output=True, text=True, timeout=30)
        self.assertIn('restored', result.stdout)

    def test_failed_custom_asset_load_restores_unsaved_setup(self):
        invalid = self.folder / 'bad-custom.json'
        invalid.write_text(json.dumps({'output_path': 'bad.dxf', 'arrow_direction': 'off',
            'assets': {}, 'custom_assets': [{'key': 'bad', 'system': 'water',
                                            'cad_color': 'not a number'}]}))
        self.dialog._out_edit.setText('unsaved.dxf')
        self.dialog._add_custom_asset({'key': 'original', 'display_name': 'Original',
            'system': 'water', 'geometry_type': 'line', 'cad_layer': 'ORIGINAL',
            'cad_color': 4, 'fields': []})
        before = self.dialog._collect_config()
        with patch('gis_to_cad.main_dialog.QFileDialog.getOpenFileName', return_value=(str(invalid), '')), \
             patch('gis_to_cad.main_dialog.QMessageBox.question', return_value=self.QMessageBox.Discard), \
             patch('gis_to_cad.main_dialog.QMessageBox.critical') as error:
            self.assertFalse(self.dialog._load_config())
        error.assert_called_once()
        self.assertEqual(self.dialog._collect_config(), before)
        self.assertTrue(self.dialog._has_unsaved_changes())
        self.assertEqual(self.settings.values, {})

    def test_bad_profile_values_do_not_replace_current_state_or_memory(self):
        from gis_to_cad.main_dialog import MainDialog
        valid = self.folder / 'valid.json'
        self.dialog._out_edit.setText('saved.dxf')
        self.assertTrue(self.save_to(valid))
        invalid = self.folder / 'bad.json'
        invalid.write_text(json.dumps({'label_height': 'not a number', 'output_path': 'bad.dxf'}))
        with patch('gis_to_cad.main_dialog.QFileDialog.getOpenFileName', return_value=(str(invalid), '')), \
             patch('gis_to_cad.main_dialog.QMessageBox.critical') as error:
            self.assertFalse(self.dialog._load_config())
        error.assert_called_once()
        self.assertEqual(self.dialog._out_edit.text(), 'saved.dxf')
        self.assertEqual(self.settings.value(MainDialog.LAST_SETUP_KEY), str(valid))


if __name__ == '__main__':
    unittest.main()
