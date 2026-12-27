"""Deterministic value normalization. No arbitrary business defaults."""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
import math
import re

from openpyxl.utils.datetime import MAC_EPOCH, from_excel


@dataclass(frozen=True)
class Parsed:
    value: object = None
    state: str = 'valid'  # valid, missing, invalid
    reason: str | None = None


def is_missing(value):
    # Placeholder words are not silently treated as blank business evidence.
    return value is None or isinstance(value, str) and not value.strip()


def trim(value):
    return value.strip() if isinstance(value, str) else value


def parse_number(value, *, positive):
    if is_missing(value):
        return Parsed(state='missing', reason='missing_numeric_value')
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        return Parsed(state='invalid', reason='non_numeric_value')
    text = str(value).strip()
    try:
        number = Decimal(text)
    except InvalidOperation:
        return Parsed(state='invalid', reason='non_numeric_value')
    if not number.is_finite():
        return Parsed(state='invalid', reason='non_finite_value')
    if not re.fullmatch(r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?', text):
        return Parsed(state='invalid', reason='unsupported_numeric_format')
    if number < 0 or positive and number == 0:
        return Parsed(state='invalid', reason='non_positive_quantity' if positive else 'negative_standard_tat')
    return Parsed(number)


def parse_date(value, *, file_type, epoch=None, raw_xml_value=None):
    if is_missing(value):
        return Parsed(state='missing', reason='missing_date')
    # Excel serial 60 is a fictitious leap day that OpenPyXL otherwise folds into 59.
    if (file_type == 'xlsx' and epoch != MAC_EPOCH and raw_xml_value is not None
            and isinstance(value, (date, int, float)) and not isinstance(value, bool)):
        try:
            if Decimal(60) <= Decimal(raw_xml_value) < Decimal(61):
                return Parsed(state='invalid', reason='excel_fictitious_leap_day')
        except InvalidOperation:
            pass
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            return Parsed(state='invalid', reason='unsupported_timezone')
        return Parsed(value)
    if isinstance(value, date):
        return Parsed(datetime.combine(value, time()))
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if file_type != 'xlsx' or epoch is None:
            return Parsed(state='invalid', reason='serial_date_without_excel_epoch')
        try:
            if not math.isfinite(value) or value < (0 if epoch == MAC_EPOCH else 1):
                raise ValueError
            if epoch != MAC_EPOCH and 60 <= value < 61:
                return Parsed(state='invalid', reason='excel_fictitious_leap_day')
            converted = (epoch + timedelta(days=value)) if epoch == MAC_EPOCH else from_excel(value, epoch)
            if not isinstance(converted, datetime):
                raise ValueError
            return Parsed(converted)
        except (ValueError, OverflowError):
            return Parsed(state='invalid', reason='invalid_excel_serial')
    if isinstance(value, str):
        match = re.fullmatch(r'(\d{1,2})([-./])(\d{1,2})\2(\d{4})', value.strip())
        if match:
            day, _, month, year = match.groups()
            try:
                return Parsed(datetime(int(year), int(month), int(day)))
            except ValueError:
                return Parsed(state='invalid', reason='invalid_calendar_date')
    return Parsed(state='invalid', reason='unsupported_date_representation')


def identifier(value, number_format=None):
    """Preserve text zeros; recover numeric padding only from a simple all-zero mask."""
    if is_missing(value):
        return None
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        return value
    if not math.isfinite(value):
        return value
    if value == int(value):
        text = str(int(value))
        if number_format and re.fullmatch(r'0+', number_format):
            return text.zfill(len(number_format))
        return text
    return str(value)


def lr_availability(value):
    if is_missing(value):
        return 'missing'
    if isinstance(value, bool):
        return 'ambiguous'
    if isinstance(value, (int, float, Decimal)):
        return 'available' if math.isfinite(value) else 'ambiguous'
    if not isinstance(value, str):
        return 'ambiguous'
    text = value.strip()
    if text.casefold() in {'na', 'n/a', 'none', 'null', 'nan', '-', '--', '?'}:
        return 'ambiguous'
    if any(ord(c) < 32 or ord(c) == 127 for c in text):
        return 'ambiguous'
    return 'available'


def normalize_status(value):
    if not isinstance(value, str):
        return None
    key = re.sub(r'[\s_\-\u2010-\u2015]+', '', value.strip()).casefold()
    return {'pending': 'Pending', 'intransit': 'In Transit', 'delivered': 'Delivered',
            'ontime': 'On Time', 'delayed': 'Delayed'}.get(key)


def display_date(value):
    return value.strftime('%d-%m-%Y') if value is not None else None
