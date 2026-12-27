"""Synthetic arithmetic checks only; no real-workbook CLI or source identity."""
from datetime import datetime
from openpyxl.utils.datetime import to_excel

def present(value):
    return value is not None and (not isinstance(value, str) or bool(value.strip()))

def serial(value, epoch):
    if isinstance(value, datetime):
        return to_excel(value, epoch)
    if isinstance(value, (int, float)) and (not isinstance(value, bool)):
        return float(value)
    return None

def equal(a, b):
    return a is not None and b is not None and (abs(a - b) < 1e-05)

def classify(actual, delay, billing, expected, delivery, db, epoch):
    a, d, b, e, source, received = [serial(v, epoch) for v in (actual, delay, billing, expected, delivery, db)]
    if received is None:
        return 'missing_DB_date_zero_operand_pattern' if equal(a, -b) and equal(d, -e) else 'missing_DB_date_other'
    if equal(a, received - b) and equal(d, received - e):
        return 'DB_date_arithmetic_matches'
    return 'DB_date_arithmetic_mismatch'
