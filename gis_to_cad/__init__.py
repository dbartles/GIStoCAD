# GIS to CAD Exporter — QGIS Plugin
# Entry point required by QGIS plugin loader.

def classFactory(iface):  # noqa: N802
    from .gis_to_cad_plugin import GisToCadPlugin
    return GisToCadPlugin(iface)
