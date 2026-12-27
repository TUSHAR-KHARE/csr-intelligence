"""Synthetic tests only; no confidential workbook needed."""
from datetime import datetime
import importlib.util
from pathlib import Path

import openpyxl
from openpyxl.utils.datetime import WINDOWS_EPOCH, MAC_EPOCH, to_excel
import pytest

spec = importlib.util.spec_from_file_location('verify', Path(__file__).parent / 'helpers/workbook_checks.py')
verify = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verify)


@pytest.mark.parametrize('epoch', [WINDOWS_EPOCH, MAC_EPOCH])
def test_completed_db_arithmetic(epoch):
    b, e, db = datetime(2026, 1, 1), datetime(2026, 1, 4), datetime(2026, 1, 6)
    assert verify.classify(5, 2, b, e, e, db, epoch) == 'DB_date_arithmetic_matches'


def test_pending_zero_operand_is_not_completed_delivery():
    b, e = datetime(2026, 1, 1), datetime(2026, 1, 4)
    assert verify.classify(-to_excel(b), -to_excel(e), b, e, e, None, WINDOWS_EPOCH) == 'missing_DB_date_zero_operand_pattern'


def test_incorrect_completed_arithmetic():
    b, e, db = datetime(2026, 1, 1), datetime(2026, 1, 4), datetime(2026, 1, 6)
    assert verify.classify(99, 2, b, e, e, db, WINDOWS_EPOCH) == 'DB_date_arithmetic_mismatch'


def test_uncached_formula_and_formatting_only_row(tmp_path):
    path = tmp_path / 'synthetic.xlsx'
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'CSR'
    ws.append(['Synthetic'] + [None] * 34)
    ws['A2'] = '=1+1'
    ws['AI8'].number_format = '0.00'
    wb.create_sheet('TAT').append(['Synthetic'])
    wb.save(path)
    # Inspect a formula-only row without assuming that an absent cache is empty input.
    formulas = openpyxl.load_workbook(path)
    cached = openpyxl.load_workbook(path, data_only=True)
    assert formulas['CSR'].max_row == 8
    assert verify.present(formulas['CSR']['A2'].value)
    assert formulas['CSR']['A2'].data_type == 'f'
    assert cached['CSR']['A2'].value is None
    assert not any(verify.present(c.value) for c in formulas['CSR'][8])
    formulas.close()
    cached.close()


def test_blank_and_tolerance():
    assert not verify.present('  ')
    assert verify.present(0)
    assert verify.equal(1, 1.000001)
    assert not verify.equal(None, 0)
