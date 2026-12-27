from dataclasses import FrozenInstanceError
from datetime import date
import hashlib
from io import BytesIO
from zipfile import ZipFile, ZIP_DEFLATED
import xml.etree.ElementTree as ET

import openpyxl
import pytest
from openpyxl.utils.datetime import MAC_EPOCH, WINDOWS_EPOCH, to_excel

from src import IngestionConfig, IngestionError, ingest_file, process_file


def test_xlsx_provenance_and_formatting_rows(make_xlsx, row):
    path = make_xlsx([row, row], formatting_row=8)
    before = path.read_bytes()
    source = ingest_file(path)
    assert len(source.records) == 2
    assert source.excluded_empty_rows == 5
    assert source.worksheet_names == ('CSR', 'TAT')
    assert [r.row_number for r in source.records] == [2, 3]
    assert source.columns[0].position == 1
    assert source.records[0].cells[0].cell_reference == 'A2'
    assert source.sha256 == hashlib.sha256(before).hexdigest().upper()
    assert path.read_bytes() == before
    with pytest.raises(FrozenInstanceError):
        source.records[0].cells[0].value = 'modified'


def test_sheet_name_matching_and_missing_sheet(make_xlsx, row):
    assert ingest_file(make_xlsx([row], name=' csr ')).worksheet == ' csr '
    with pytest.raises(IngestionError, match='worksheet'):
        ingest_file(make_xlsx([row], name='Other'))


def test_ambiguous_sheet_names(make_xlsx, row):
    path = make_xlsx([row])
    wb = openpyxl.load_workbook(path)
    wb.create_sheet(' CSR ')
    wb.save(path)
    wb.close()
    with pytest.raises(IngestionError, match='exactly one'):
        ingest_file(path)


def test_missing_essential_column(make_xlsx, row):
    row.pop('Billing Date')
    with pytest.raises(IngestionError, match='Billing Date'):
        ingest_file(make_xlsx([row]))


def test_duplicate_analytical_headers_require_mapping(make_xlsx, row):
    headers = list(row) + ['Qty in MT']
    path = make_xlsx([row], headers=headers)
    with pytest.raises(IngestionError, match='Ambiguous duplicate'):
        ingest_file(path)
    source = ingest_file(path, IngestionConfig(column_mapping={'qty_mt': len(headers)}))
    assert source.columns[-1].field == 'qty_mt'
    assert source.columns[3].field is None
    assert len(source.records[0].cells) == len(headers)


def test_duplicate_excluded_and_unnamed_columns_preserved(make_xlsx, row):
    headers = list(row) + ['On Time', 'On Time', None, 'On Time Delivered']
    source = ingest_file(make_xlsx([row], headers=headers))
    assert [c.role for c in source.columns[-4:]] == ['excluded', 'excluded', 'unresolved', 'excluded']
    assert len(source.records[0].cells) == len(headers)


@pytest.mark.parametrize('mapping', [{'made_up': 1}, {'qty_mt': 0}, {'qty_mt': 999},
                                    {'qty_mt': True}, {'qty_mt': 1}])
def test_invalid_mapping_rejected(make_xlsx, row, mapping):
    with pytest.raises(IngestionError):
        ingest_file(make_xlsx([row]), IngestionConfig(column_mapping=mapping))


def test_explicit_custom_header_mapping(make_xlsx, row):
    row['Custom Weight'] = row.pop('Qty in MT')
    source = ingest_file(make_xlsx([row]), IngestionConfig(column_mapping={'qty_mt': len(row)}))
    assert source.columns[-1].field == 'qty_mt'


def test_formula_missing_cache_and_formula_only_record(make_xlsx, row):
    row['Actual TAT'] = '=1+2'
    path = make_xlsx([row])
    wb = openpyxl.load_workbook(path)
    wb['CSR']['A3'] = '=1+2'
    wb.save(path)
    wb.close()
    source = ingest_file(path)
    formula = next(c for c in source.records[0].cells if c.formula)
    assert formula.original_value == formula.formula == '=1+2'
    assert formula.value is None
    assert source.formula_only_rows == 1
    assert len(source.records) == 2
    result = process_file(path, analysis_date=date(2026, 1, 10))
    assert result.counts['candidate_records'] == 2
    assert any('no cached result' in w for w in result.warnings)
    assert result.processed_records[1]['operational_status'] is None


def test_shared_formulas_and_caches_expanded(make_xlsx, row):
    # Construct valid synthetic shared formula XML; OpenPyXL does not calculate formulas.
    path = make_xlsx([row, row])
    before = path.read_bytes()
    ns = {'m': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
    out = BytesIO()
    with ZipFile(BytesIO(before)) as archive, ZipFile(out, 'w', ZIP_DEFLATED) as target:
        for name in archive.namelist():
            data = archive.read(name)
            if name == 'xl/worksheets/sheet1.xml':
                xml = ET.fromstring(data)
                for ref, value in [('J2', '-45000'), ('J3', '-45001')]:
                    c = xml.find(f'.//m:c[@r="{ref}"]', ns)
                    c.attrib.pop('t', None)
                    for child in list(c):
                        c.remove(child)
                    attrs = {'t': 'shared', 'si': '0'}
                    if ref == 'J2':
                        attrs['ref'] = 'J2:J3'
                    f = ET.SubElement(c, '{'+ns['m']+'}f', attrs)
                    if ref == 'J2':
                        f.text = 'B2-A2'
                    ET.SubElement(c, '{'+ns['m']+'}v').text = value
                data = ET.tostring(xml)
            target.writestr(name, data)
    path.write_bytes(out.getvalue())
    source = ingest_file(path)
    first, second = [r.cells[9] for r in source.records]
    assert first.formula == '=B2-A2'
    assert second.formula == '=B3-A3'
    assert first.value == -45000 and second.value == -45001
    assert second.raw_formula_text is None
    assert dict(second.raw_formula_attributes) == {'t': 'shared', 'si': '0'}
    assert second.raw_xml_value == '-45001'


@pytest.mark.parametrize('encoding', ['utf-8', 'utf-8-sig', 'utf-16', 'cp1252'])
def test_csv_encodings_quoting_and_identifiers(make_csv, row, encoding):
    row['Vehicle No'] = 'SYN, "café"\nsecond line'
    source = ingest_file(make_csv([row], encoding=encoding),
                         IngestionConfig(csv_encoding='cp1252') if encoding == 'cp1252' else None)
    assert source.worksheet is None and source.epoch is None
    assert source.worksheet_names == ()
    rec = source.records[0]
    assert rec.source_record_position == 2 and rec.row_number is None
    assert rec.line_end > rec.line_start
    assert rec.cells[-1].value == '000007'
    assert all(c.formula is None and c.cell_reference is None for c in rec.cells)


def test_csv_formula_like_values_are_literal(make_csv, row):
    row['Actual TAT'] = '=not_a_formula'
    source = ingest_file(make_csv([row]))
    assert source.records[0].cells[9].original_value == '=not_a_formula'
    assert source.records[0].cells[9].formula is None


@pytest.mark.parametrize('payload', [b'"unclosed', b'Billing Date,DB Delivery Date,LR No.,Qty in MT,Standard TAT\n1,2,3',
                                     b'', b'\xff\xff', b'A\x00,B'])
def test_bad_csv_rejected(tmp_path, payload):
    path = tmp_path / 'bad.csv'
    path.write_bytes(payload)
    with pytest.raises(IngestionError):
        ingest_file(path)


def test_unsupported_encoding(make_csv, row):
    with pytest.raises(IngestionError, match='encoding'):
        ingest_file(make_csv([row]), IngestionConfig(csv_encoding='utf-32'))


@pytest.mark.parametrize('filename,payload', [('bad.xlsx', b'not a zip'), ('bad.xls', b'old'),
                                            ('bad.txt', b'text')])
def test_unsupported_or_unreadable_files(tmp_path, filename, payload):
    path = tmp_path / filename
    path.write_bytes(payload)
    with pytest.raises(IngestionError):
        ingest_file(path)


def test_unreadable_path(tmp_path):
    with pytest.raises(IngestionError, match='read'):
        ingest_file(tmp_path / 'absent.xlsx')


def test_identifiers_preserve_padding(make_xlsx, row):
    path = make_xlsx([row])
    wb = openpyxl.load_workbook(path)
    ws = wb['CSR']
    ws.cell(2, len(row), 7).number_format = '000000'
    wb.save(path)
    wb.close()
    result = process_file(path, analysis_date=date(2026, 1, 10))
    assert result.processed_records[0]['normalized']['billing_document'] == '000007'
    assert result.original_records[0].cells[-1].value == 7


@pytest.mark.parametrize('epoch', [WINDOWS_EPOCH, MAC_EPOCH])
def test_serial_dates_in_explicit_date_columns(make_xlsx, row, epoch):
    from datetime import datetime
    row['Billing Date'] = to_excel(datetime(2026, 1, 1), epoch)
    row['DB Delivery Date'] = to_excel(datetime(2026, 1, 4), epoch)
    result = process_file(make_xlsx([row], epoch=epoch), analysis_date=date(2026, 1, 10))
    assert result.processed_records[0]['derived']['actual_tat'] == 3
    assert not result.validation_exceptions


def test_csv_blank_record_positions(make_csv, row):
    path = make_csv([row])
    lines = path.read_text().splitlines(keepends=True)
    path.write_text(lines[0] + '\n' + lines[1], encoding='utf-8')
    source = ingest_file(path)
    assert len(source.records) == 1 and source.excluded_empty_rows == 1
    assert source.records[0].source_record_position == 3
    assert source.records[0].line_start == 3


def test_header_row_configuration(make_xlsx, make_csv, row):
    path = make_xlsx([row])
    wb = openpyxl.load_workbook(path)
    wb['CSR'].insert_rows(1)
    wb['CSR']['A1'] = 'Synthetic preamble'
    wb.save(path)
    wb.close()
    assert ingest_file(path, IngestionConfig(header_row=2)).records[0].row_number == 3
    csv_path = make_csv([row])
    csv_path.write_text('Synthetic preamble\n' + csv_path.read_text(), encoding='utf-8')
    source = ingest_file(csv_path, IngestionConfig(header_row=2))
    assert source.records[0].source_record_position == 3


@pytest.mark.parametrize('header_row', [0, -1, True, 999])
def test_invalid_header_rows(make_xlsx, row, header_row):
    with pytest.raises(IngestionError):
        ingest_file(make_xlsx([row]), IngestionConfig(header_row=header_row))


def test_nontext_excel_formula_rejected_clearly(make_xlsx, row):
    from openpyxl.worksheet.formula import ArrayFormula
    path = make_xlsx([row])
    wb = openpyxl.load_workbook(path)
    wb['CSR']['J2'] = ArrayFormula(ref='J2:J3', text='=ROW(A1:A2)')
    wb.save(path)
    wb.close()
    with pytest.raises(IngestionError, match='non-text Excel formula'):
        ingest_file(path)


def test_header_only_dataset_has_no_fabricated_records(make_xlsx, row):
    path = make_xlsx([row])
    wb = openpyxl.load_workbook(path)
    wb['CSR'].delete_rows(2)
    wb.save(path)
    wb.close()
    result = process_file(path, analysis_date=date(2026, 1, 10))
    assert result.counts['candidate_records'] == 0
    assert result.data_quality['empty_dataset'] and result.data_quality['provisional']
