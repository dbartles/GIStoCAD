"""
GIS to CAD Exporter — Main Plugin Class
Registers the plugin menu entry and toolbar button in QGIS.
"""

import os
import sys
import subprocess

from qgis.PyQt.QtWidgets import QAction, QMessageBox
from qgis.PyQt.QtGui import QIcon


class GisToCadPlugin:
    def __init__(self, iface):
        self.iface = iface
        self.action = None
        self.dialog = None

    def initGui(self):
        icon_path = os.path.join(os.path.dirname(__file__), "icon.png")
        icon = QIcon(icon_path) if os.path.exists(icon_path) else QIcon()

        self.action = QAction(icon, "Export Utilities to CAD…", self.iface.mainWindow())
        self.action.setToolTip("Export GeoPackage utility data to AutoCAD DXF")
        self.action.triggered.connect(self.show_dialog)

        self.iface.addToolBarIcon(self.action)
        self.iface.addPluginToMenu("GIS to CAD", self.action)

    def unload(self):
        self.iface.removePluginMenu("GIS to CAD", self.action)
        self.iface.removeToolBarIcon(self.action)
        if self.dialog:
            self.dialog.close()

    def show_dialog(self):
        # Check ezdxf is available before opening the dialog
        try:
            import ezdxf  # noqa: F401
        except ImportError:
            msg = QMessageBox(self.iface.mainWindow())
            msg.setIcon(QMessageBox.Critical)
            msg.setWindowTitle("Missing Dependency")
            msg.setText("The 'ezdxf' Python package is required but not installed.")
            msg.setInformativeText(
                "Click 'Install Now' to install it automatically, or run this in "
                "the QGIS Python Console (Plugins → Python Console):\n\n"
                "    import subprocess, sys\n"
                "    subprocess.run([sys.executable, '-m', 'pip', 'install', 'ezdxf'])\n\n"
                "After installing, restart QGIS and try again."
            )
            install_btn = msg.addButton("Install Now", QMessageBox.AcceptRole)
            msg.addButton("Cancel", QMessageBox.RejectRole)
            msg.exec_()

            if msg.clickedButton() is install_btn:
                self._install_ezdxf()
            return

        # Import lazily to avoid loading Qt widgets at QGIS startup
        try:
            from .main_dialog import MainDialog
        except Exception as e:
            QMessageBox.critical(
                self.iface.mainWindow(),
                "Plugin Error",
                f"Failed to load the export dialog:\n\n{e}"
            )
            return

        if self.dialog is None:
            self.dialog = MainDialog(self.iface.mainWindow())

        self.dialog.show()
        self.dialog.raise_()
        self.dialog.activateWindow()

    def _install_ezdxf(self):
        """Attempt to pip-install ezdxf into QGIS's Python environment."""
        try:
            result = subprocess.run(
                [sys.executable, "-m", "pip", "install", "ezdxf"],
                capture_output=True,
                text=True,
                timeout=120,
            )
            if result.returncode == 0:
                QMessageBox.information(
                    self.iface.mainWindow(),
                    "Installation Successful",
                    "ezdxf was installed successfully.\n\nPlease restart QGIS, then run the plugin again.",
                )
            else:
                QMessageBox.critical(
                    self.iface.mainWindow(),
                    "Installation Failed",
                    f"pip returned an error:\n\n{result.stderr}\n\n"
                    f"Try running in a terminal:\n    {sys.executable} -m pip install ezdxf",
                )
        except Exception as e:
            QMessageBox.critical(
                self.iface.mainWindow(),
                "Installation Failed",
                f"Could not run pip: {e}\n\n"
                f"Try running in a terminal:\n    {sys.executable} -m pip install ezdxf",
            )
