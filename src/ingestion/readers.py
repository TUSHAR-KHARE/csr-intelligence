"""Read local XLSX/CSV snapshots without changing the source or evaluating formulas."""
import codecs
import csv
import hashlib
from io import BytesIO, StringIO
from pathlib import Path
import posixpath
from zipfile import ZipFile, BadZipFile
import xml.etree.ElementTree as ET

import openpyxl

from .models import IngestionError, SourceCell, SourceData, SourceRecord
from .schema import IngestionConfig, label_key, resolve_columns


def present(value):
    return value is not None and (not isinstance(value, str) or bool(value.strip()))


def _raw_cells(payload, sheet_name):
    ns = {'s': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
    with ZipFile(BytesIO(payload)) as archive:
        workbook = ET.fromstring(archive.read('xl/workbook.xml'))
        rels = ET.fromstring(archive.read('xl/_rels/workbook.xml.rels'))
        target_by_id = {r.attrib['Id']: r.attrib['Target'] for r in rels}
        sheet = next(s for s in workbook.findall('s:sheets/s:sheet', ns) if s.get('name') == sheet_name)
        rid = sheet.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id')
        target = target_by_id[rid]
        part = posixpath.normpath(target.lstrip('/') if target.startswith('/') else 'xl/' + target)
        root = ET.fromstring(archive.read(part))
        cells = {}
        for cell in root.findall('s:sheetData/s:row/s:c', ns):
            value, formula = cell.find('s:v', ns), cell.find('s:f', ns)
            cells[cell.get('r')] = (value.text if value is not None else None,
                                    formula.text if formula is not None else None,
                                    tuple(sorted(formula.attrib.items())) if formula is not None else ())
        return cells


def _xlsx(payload, filename, digest, config):
    formulas = cached = None
    try:
        # Normal mode expands shared formulas and retains exact formatted dimensions.
        formulas = openpyxl.load_workbook(BytesIO(payload), data_only=False, keep_links=False)
        cached = openpyxl.load_workbook(BytesIO(payload), data_only=True, keep_links=False)
        names = [n for n in formulas.sheetnames if label_key(n) == label_key(config.worksheet_name)]
        if len(names) != 1:
            raise IngestionError('Expected exactly one matching CSR worksheet.')
        name = names[0]
        ws, cv = formulas[name], cached[name]
        if config.header_row > ws.max_row:
            raise IngestionError('Header row is outside the worksheet.')
        columns = resolve_columns([c.value for c in next(ws.iter_rows(
            min_row=config.header_row, max_row=config.header_row))], config.column_mapping)
        raw = _raw_cells(payload, name)
        records, excluded, formula_only = [], 0, 0
        for row in ws.iter_rows(min_row=config.header_row + 1):
            if not any(present(c.value) for c in row):
                excluded += 1
                continue
            formula_only += not any(present(c.value) and c.data_type != 'f' for c in row)
            cells = []
            for cell in row:
                cache = cv[cell.coordinate]
                formula = cell.value if cell.data_type == 'f' else None
                if formula is not None and not isinstance(formula, str):
                    raise IngestionError('Unsupported non-text Excel formula in CSR; no formula was evaluated.')
                rv, rf, attrs = raw.get(cell.coordinate, (None, None, ()))
                cells.append(SourceCell(cell.column, cell.value, cache.value if formula else cell.value,
                                        formula, cell.coordinate, cell.number_format, cell.data_type,
                                        cache.data_type, rv, rf, attrs))
            row_number = row[0].row
            records.append(SourceRecord(f'{digest}:xlsx:{name}:{row_number}', row_number,
                                        None, None, None, tuple(cells)))
        return SourceData(filename, 'xlsx', digest, name, tuple(formulas.sheetnames),
                          formulas.epoch, None, config.header_row, columns, tuple(records), excluded,
                          formula_only, ws.max_row - config.header_row,
                          ('TAT/reference worksheets are retained only in the unchanged source; no merge performed.',)
                          if len(formulas.sheetnames) > 1 else ())
    except IngestionError:
        raise
    except (BadZipFile, ET.ParseError, KeyError, ValueError, TypeError, OSError, StopIteration) as exc:
        raise IngestionError('Unreadable or malformed XLSX workbook.') from exc
    finally:
        if formulas is not None:
            formulas.close()
        if cached is not None:
            cached.close()


def _decode(payload, explicit):
    allowed = {'utf-8', 'utf-8-sig', 'utf-16', 'utf-16-le', 'utf-16-be', 'cp1252'}
    if explicit is not None:
        try:
            encoding = codecs.lookup(explicit).name
        except LookupError as exc:
            raise IngestionError('Unsupported CSV encoding.') from exc
        if encoding not in allowed:
            raise IngestionError('Unsupported CSV encoding.')
    elif payload.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        encoding = 'utf-16'
    else:
        encoding = 'utf-8-sig'
    try:
        text = payload.decode(encoding)
    except UnicodeError as exc:
        raise IngestionError('Unsupported or invalid CSV encoding; specify a supported encoding explicitly.') from exc
    if '\x00' in text:
        raise IngestionError('CSV contains null characters or an unsupported encoding.')
    return text, encoding


def _csv(payload, filename, digest, config):
    text, encoding = _decode(payload, config.csv_encoding)
    reader = csv.reader(StringIO(text, newline=''), strict=True)
    records, excluded, physical = [], 0, 0
    try:
        for _ in range(config.header_row - 1):
            next(reader)
        headers = next(reader)
        if not headers:
            raise IngestionError('CSV header is empty.')
        columns = resolve_columns(headers, config.column_mapping)
        record_position = config.header_row
        while True:
            line_start = reader.line_num + 1
            try:
                row = next(reader)
            except StopIteration:
                break
            record_position += 1
            physical += 1
            if not any(present(v) for v in row):
                excluded += 1
                continue
            if len(row) != len(headers):
                raise IngestionError('Malformed CSV: record width differs from the header.')
            records.append(SourceRecord(f'{digest}:csv:{record_position}', None, record_position,
                                        line_start, reader.line_num, tuple(
                                            SourceCell(i, v, v) for i, v in enumerate(row, 1))))
    except (csv.Error, StopIteration) as exc:
        raise IngestionError('Malformed or empty CSV file.') from exc
    return SourceData(filename, 'csv', digest, None, (), None, encoding, config.header_row, columns,
                      tuple(records), excluded, 0, physical, ())


def ingest_file(path, config=None):
    """Snapshot a local file; raises IngestionError before returning unreliable schemas."""
    config = config or IngestionConfig()
    if type(config.header_row) is not int or config.header_row < 1:
        raise IngestionError('Header row must be a positive integer.')
    path = Path(path)
    extension = path.suffix.casefold()
    if extension not in {'.xlsx', '.csv'}:
        raise IngestionError('Unsupported file type; expected XLSX or CSV.')
    try:
        payload = path.read_bytes()
    except OSError as exc:
        raise IngestionError('Cannot read the source file.') from exc
    digest = hashlib.sha256(payload).hexdigest().upper()
    return (_xlsx if extension == '.xlsx' else _csv)(payload, path.name, digest, config)
