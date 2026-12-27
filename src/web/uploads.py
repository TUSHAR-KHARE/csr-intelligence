"""Bounded wrapper checks before handing a local snapshot to protected engines."""
import csv
from io import BytesIO, StringIO
from pathlib import PurePosixPath
import re
from zipfile import ZipFile
import xml.etree.ElementTree as ET

from openpyxl.utils.cell import range_boundaries
from ..ingestion.readers import _decode


class UploadRejected(ValueError):
    pass


def filename(name):
    if (not isinstance(name, str) or not name or len(name) > 128 or name != name.strip()
            or any(c in name for c in '/\\:< >|?*'.replace(' ', ''))
            or any(ord(c) < 32 or ord(c) == 127 for c in name)):
        raise UploadRejected('invalid_filename')
    suffix = PurePosixPath(name).suffix.lower()
    if suffix not in {'.csv', '.xlsx'}:
        raise UploadRejected('unsupported_file_type')
    return suffix


def preflight(payload, suffix, limits, encoding=None):
    if not payload or len(payload) > limits['UPLOAD_BYTES']:
        raise UploadRejected('upload_size')
    if suffix == '.csv':
        text, _ = _decode(payload, encoding)
        for index, row in enumerate(csv.reader(StringIO(text, newline=''), strict=True), 1):
            if index > limits['MAX_ROWS'] or len(row) > limits['MAX_COLUMNS']:
                raise UploadRejected('spreadsheet_limits')
        return
    if not payload.startswith(b'PK\x03\x04'):
        raise UploadRejected('invalid_workbook')
    ns = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
    with ZipFile(BytesIO(payload)) as archive:
        infos = archive.infolist()
        if len(infos) > 128 or len({i.filename for i in infos}) != len(infos):
            raise UploadRejected('archive_limits')
        if sum(i.file_size for i in infos) > limits['EXPANDED_BYTES']:
            raise UploadRejected('archive_limits')
        cell_count = 0
        for info in infos:
            path = PurePosixPath(info.filename)
            if ('..' in path.parts or path.is_absolute() or '\\' in info.filename or info.flag_bits & 1
                    or info.file_size > max(1, info.compress_size) * 150
                    or (path.suffix.lower() == '.bin' and path.parent != PurePosixPath('xl/printerSettings'))
                    or any(p in {'externalLinks', 'embeddings'} for p in path.parts)):
                raise UploadRejected('unsafe_workbook')
            if path.suffix.lower() not in {'.xml', '.rels'}:
                continue
            raw = archive.read(info)
            # Decode established XML encodings before checking declarations: UTF-16
            # is valid OOXML, and must not evade DTD/entity checks through NUL bytes.
            text = raw.decode('utf-16' if raw.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8-sig')
            if '\x00' in text or '<!DOCTYPE' in text.upper() or '<!ENTITY' in text.upper():
                raise UploadRejected('unsafe_xml')
            root = ET.fromstring(text)
            if any(any(term in value.lower() for term in ('vbaproject', 'macroenabled', 'macrosheet'))
                   for node in root.iter() for value in node.attrib.values()):
                raise UploadRejected('macros_not_supported')
            if any(n.attrib.get('TargetMode', '').lower() == 'external' for n in root.iter()):
                raise UploadRejected('external_relationship')
            if root.tag == ns + 'worksheet':
                dim = root.find(ns + 'dimension')
                if dim is not None:
                    _, _, col, row = range_boundaries(dim.attrib['ref'])
                    if col > limits['MAX_COLUMNS'] or row > limits['MAX_ROWS']:
                        raise UploadRejected('spreadsheet_limits')
                for row in root.iter(ns + 'row'):
                    if int(row.attrib.get('r', 0)) > limits['MAX_ROWS']:
                        raise UploadRejected('spreadsheet_limits')
                for cell in root.iter(ns + 'c'):
                    cell_count += 1
                    ref = cell.attrib.get('r', '')
                    if not re.fullmatch(r'[A-Z]+[1-9][0-9]*', ref):
                        raise UploadRejected('invalid_cell_reference')
                    _, _, col, row = range_boundaries(ref)
                    if col > limits['MAX_COLUMNS'] or row > limits['MAX_ROWS'] or cell_count > limits['MAX_CELLS']:
                        raise UploadRejected('spreadsheet_limits')
