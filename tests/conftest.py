"""Synthetic fixtures only; the real workbook is never a pytest fixture."""
from pathlib import Path
import sys

import openpyxl
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

@pytest.fixture
def row():
    return {
        'Billing Date': '01-01-2026', 'DB Delivery Date': '04-01-2026',
        'LR No.': 'LR-SYN-001', 'Qty in MT': '1.25', 'Standard TAT': '3',
        'Status': 'Delivered', 'Live Status': 'On Time',
        'Delivery Date': '  do not alter E  ', 'Expected Delivery Date': 'original expected',
        'Actual TAT': -12345, 'Delivery Delay': -12348,
        'Vehicle No': 'SYN-TRUCK', 'Billing Document': '000007',
    }


@pytest.fixture
def make_xlsx(tmp_path):
    def make(rows, *, headers=None, name='CSR', formatting_row=None, epoch=None):
        path = tmp_path / 'synthetic.xlsx'
        wb = openpyxl.Workbook()
        if epoch is not None:
            wb.epoch = epoch
        ws = wb.active
        ws.title = name
        headers = headers or list(rows[0])
        ws.append(headers)
        for row in rows:
            ws.append([row.get(h) for h in headers])
        if formatting_row is not None:
            ws.cell(formatting_row, len(headers)).number_format = '0.000'
        tat = wb.create_sheet('TAT')
        tat.append(['Actual TAT', 'Actual TAT', None])
        tat.append([1, 2, 'synthetic reference'])
        wb.save(path)
        wb.close()
        return path
    return make


@pytest.fixture
def make_csv(tmp_path):
    import csv
    from io import StringIO

    def make(rows, *, encoding='utf-8', headers=None):
        path = tmp_path / 'synthetic.csv'
        stream = StringIO(newline='')
        writer = csv.writer(stream)
        headers = headers or list(rows[0])
        writer.writerow(headers)
        for row in rows:
            writer.writerow([row.get(h) for h in headers])
        path.write_bytes(stream.getvalue().encode(encoding))
        return path
    return make


@pytest.fixture
def analytics_rows():
    # Synthetic records deliberately include invalid MT and unclassified timeliness.
    rows = []
    specs = [
        ('01-01-2026', '03-01-2026', 'LR-A', '10', '3', ' Alpha  DB ', '001', 'City A', 'Carrier A', 'V-1'),
        ('02-01-2026', '06-01-2026', 'LR-B', '20', '3', 'alpha db', '002', 'City A', 'Carrier B', 'V-1'),
        ('03-01-2026', None, 'LR-C', '5', '3', 'Beta DB', '003', 'City B', 'Carrier A', 'V-2'),
        ('04-01-2026', None, None, '5', '3', 'Gamma DB', '004', 'City B', 'Carrier C', 'V-3'),
        ('01-01-2026', '04-01-2026', 'LR-E', '0', '3', 'Beta DB', '003', 'City C', 'Carrier D', 'V-4'),
        ('01-01-2026', '05-01-2026', 'LR-F', '7', None, 'Delta DB', '005', None, 'Carrier A', None),
    ]
    headers = ('Billing Date', 'DB Delivery Date', 'LR No.', 'Qty in MT', 'Standard TAT',
               'Ship to Party Name', 'Ship to Party', 'Ship to Party City',
               'Forwarding Agent Name', 'Vehicle No')
    for i, spec in enumerate(specs):
        rows.append({**dict(zip(headers, spec)), 'Status': None, 'Live Status': None,
                     'Billing Document': f'SYN-BILL-{i:03d}'})
    return rows


@pytest.fixture
def analytics_factory(make_csv):
    from datetime import date
    from src import process_file
    from src.analytics import AnalyticsEngine

    def make(rows):
        result = process_file(make_csv(rows), analysis_date=date(2026, 1, 31))
        return AnalyticsEngine(result), result
    return make
