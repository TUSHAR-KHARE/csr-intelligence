"""In-memory raw sample downloads from the existing canonical synthetic CSV."""
import csv
from datetime import datetime
from decimal import Decimal
from io import BytesIO, StringIO

from openpyxl import Workbook

from ..ingestion.schema import LABELS


def build_sample_report(format_name, canonical_csv):
    """Only the web's trusted demo generator supplies this payload; never uploads."""
    if format_name not in {'csv', 'xlsx'}:
        raise ValueError('unsupported_sample_format')
    reader = csv.DictReader(StringIO(canonical_csv.decode('utf-8'), newline=''))
    rows = list(reader)
    if reader.fieldnames != list(LABELS.values()) or len(rows) != 72:
        raise ValueError('invalid_sample_fixture')
    if format_name == 'csv':
        return canonical_csv, 'CSR_Sample_Report.csv', 'text/csv'

    workbook = Workbook()
    try:
        sheet = workbook.active
        sheet.title = 'CSR' # The approved reader expects this source worksheet.
        sheet.append(reader.fieldnames)
        date_columns = {LABELS['billing_date'], LABELS['db_delivery_date']}
        number_columns = {LABELS['qty_mt'], LABELS['standard_tat']}
        for row in rows:
            sheet.append([None] * len(reader.fieldnames))
            for index, name in enumerate(reader.fieldnames, 1):
                value = row[name]
                cell = sheet.cell(sheet.max_row, index)
                if not value:
                    continue
                if name in date_columns:
                    cell.value = datetime.strptime(value, '%d-%m-%Y')
                    cell.number_format = 'DD-MM-YYYY'
                elif name in number_columns:
                    # The fixed sample uses only small, three-decimal quantities
                    # and integer TATs; equivalence tests cover every value after XLSX re-read.
                    number = Decimal(value)
                    cell.value = int(number) if number == number.to_integral_value() else float(number)
                    cell.number_format = '0.000' if name == LABELS['qty_mt'] else '0'
                else:
                    cell.value = value
                    cell.data_type = 's' # Identifiers remain text; no executable formulas.
        sheet.freeze_panes = 'A2'
        sheet.auto_filter.ref = sheet.dimensions
        workbook.properties.creator = 'CSR Intelligence'
        workbook.properties.title = 'Synthetic CSR Sample Report'
        workbook.properties.description = '72 independently generated synthetic demonstration records.'
        output = BytesIO()
        workbook.save(output)
        return output.getvalue(), 'CSR_Sample_Report.xlsx', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    finally:
        workbook.close()
