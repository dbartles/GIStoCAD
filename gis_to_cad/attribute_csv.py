"""Extract GIS_TO_CAD XDATA from an existing DXF into a separate CSV."""
import csv
import io
import json
import os

import ezdxf
from qgis.PyQt.QtCore import QIODevice, QSaveFile

from .interoperability import read_xdata_record


CSV_COLUMNS = ('dxf_handle', 'entity_type', 'cad_layer', 'asset_type',
               'source_layer', 'source_feature_id', 'field_name', 'field_type', 'value_json')


def validate_csv_paths(dxf_path, csv_path):
    if not isinstance(dxf_path, str) or not os.path.isfile(dxf_path):
        raise ValueError('Select an existing source DXF file.')
    if not dxf_path.lower().endswith('.dxf'):
        raise ValueError('The source filename must end in .dxf.')
    if not isinstance(csv_path, str) or not csv_path.lower().endswith('.csv'):
        raise ValueError('The CSV output filename must end in .csv.')
    if os.path.islink(csv_path):
        raise ValueError('Choose a CSV output that is not a symbolic link.')
    if (os.path.normcase(os.path.realpath(dxf_path)) == os.path.normcase(os.path.realpath(csv_path))
            or (os.path.exists(csv_path) and os.path.samefile(dxf_path, csv_path))):
        raise ValueError('The CSV must not overwrite the source DXF.')
    if os.path.isdir(csv_path) or not os.path.isdir(os.path.dirname(os.path.realpath(csv_path))):
        raise ValueError('The CSV output folder is unavailable or the output is a directory.')


def _spreadsheet_safe(value):
    """Prefix formula-like cells; CSV is often opened in spreadsheet software."""
    text = str(value)
    if text.lstrip(' \t\r\n').startswith(('=', '+', '-', '@')):
        return "'" + text
    return text


def export_xdata_csv(dxf_path, csv_path, progress_cb=None):
    """Write one row per GIS field per entity; preserve the old CSV on failure."""
    validate_csv_paths(dxf_path, csv_path)

    def progress(message, percent):
        if progress_cb:
            progress_cb(message, percent)

    progress('Reading DXF GIS attributes…', 0)
    doc = ezdxf.readfile(dxf_path)
    msp = doc.modelspace()
    output = QSaveFile(csv_path)
    if not output.open(QIODevice.WriteOnly):
        raise OSError(output.errorString())
    rows = 0
    entities = 0
    try:
        # UTF-8 BOM improves spreadsheet detection; csv.writer handles quoting.
        if output.write(b'\xef\xbb\xbf') != 3:
            raise OSError(output.errorString())
        buffer = io.StringIO(newline='')
        writer = csv.writer(buffer, lineterminator='\n')

        def write_row(row):
            buffer.seek(0)
            buffer.truncate(0)
            # The last cell is JSON: strings retain their literal quote, and
            # a leading minus can only belong to a genuine numeric value.
            writer.writerow([_spreadsheet_safe(value) for value in row[:-1]] + [str(row[-1])])
            data = buffer.getvalue().encode('utf-8')
            if output.write(data) != len(data):
                raise OSError(output.errorString())

        write_row(CSV_COLUMNS)
        total = len(msp)
        for index, entity in enumerate(msp):
            record = read_xdata_record(entity)
            if record is not None:
                entities += 1
                base = (entity.dxf.handle, entity.dxftype(), entity.dxf.layer,
                        record['asset_type'], record['source_layer'], record['feature_id'])
                attributes = record['attributes'] or [{'name': '', 'type': '', 'value': None}]
                for attribute in attributes:
                    value = json.dumps(attribute['value'], ensure_ascii=False, separators=(',', ':'))
                    write_row(base + (attribute['name'], attribute['type'], value))
                    rows += 1
            if index % 500 == 0:
                progress('Extracting GIS attributes…', 5 + int(90 * index / max(total, 1)))
        if not entities:
            raise ValueError('No GIS to CAD XDATA was found in the selected DXF.')
        if not output.commit():
            raise OSError(output.errorString())
    except Exception:
        if output.isOpen():
            output.cancelWriting()
        raise
    progress('Done.', 100)
    return entities, rows
