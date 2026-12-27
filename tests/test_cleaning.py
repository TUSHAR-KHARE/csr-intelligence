from datetime import date, datetime
from decimal import Decimal

import pytest
from openpyxl.utils.datetime import MAC_EPOCH, WINDOWS_EPOCH, to_excel

from src.cleaning.values import (identifier, lr_availability, normalize_status,
                                 parse_date, parse_number)


@pytest.mark.parametrize('value', ['13-02-2026', '13.02.2026', '13/02/2026', ' 13/02/2026 ',
                                  datetime(2026, 2, 13), date(2026, 2, 13)])
def test_dates_supported(value):
    assert parse_date(value, file_type='csv').value == datetime(2026, 2, 13)


def test_day_first_is_explicit_not_ambiguous():
    assert parse_date('01/02/2026', file_type='csv').value == datetime(2026, 2, 1)


@pytest.mark.parametrize('value', ['31-02-2026', '2026-02-13', '02/13/2026', '1/2-2026',
                                  'tomorrow', '46000', '-', float('inf'), True])
def test_invalid_or_unsupported_dates(value):
    assert parse_date(value, file_type='csv').state == 'invalid'


@pytest.mark.parametrize('epoch', [WINDOWS_EPOCH, MAC_EPOCH])
def test_excel_serial_dates(epoch):
    expected = datetime(2026, 2, 13)
    assert parse_date(to_excel(expected, epoch), file_type='xlsx', epoch=epoch).value == expected


def test_serial_requires_excel_context_and_rejects_fictitious_day():
    assert parse_date(46000, file_type='csv').state == 'invalid'
    assert parse_date(datetime(1900, 2, 28), file_type='xlsx', epoch=WINDOWS_EPOCH,
                      raw_xml_value='60').state == 'invalid'
    assert parse_date(0, file_type='xlsx', epoch=MAC_EPOCH).value == MAC_EPOCH
    assert parse_date(60, file_type='xlsx', epoch=WINDOWS_EPOCH).reason == 'excel_fictitious_leap_day'


def test_shared_string_index_is_not_a_date_serial():
    parsed = parse_date('13/02/2026', file_type='xlsx', epoch=WINDOWS_EPOCH, raw_xml_value='60')
    assert parsed.value == datetime(2026, 2, 13)


@pytest.mark.parametrize('value', ['1', 2, 0.25, Decimal('1.25'), ' 2.50 ', '1e2'])
def test_positive_quantities(value):
    assert parse_number(value, positive=True).state == 'valid'


@pytest.mark.parametrize('value', [0, -1, None, '', 'abc', 'NaN', float('nan'),
                                  'Infinity', float('-inf'), True, '1,000', '1_000'])
def test_invalid_quantities(value):
    assert parse_number(value, positive=True).state != 'valid'


def test_standard_tat_allows_zero_but_not_missing_or_negative():
    assert parse_number(0, positive=False).value == 0
    for value in [None, -1, 'NaN', 'unknown']:
        assert parse_number(value, positive=False).state != 'valid'


@pytest.mark.parametrize('value,expected', [(' in-transit ', 'In Transit'), ('IN  TRANSIT', 'In Transit'),
                                          ('on-time', 'On Time'), (' delivered ', 'Delivered'),
                                          ('PENDING', 'Pending'), ('Delayed', 'Delayed'),
                                          ('Early Delivery', None)])
def test_status_normalization(value, expected):
    assert normalize_status(value) == expected


@pytest.mark.parametrize('value,expected', [(None, 'missing'), (' ', 'missing'), ('N/A', 'ambiguous'),
                                          ('-', 'ambiguous'), (False, 'ambiguous'),
                                          ('SYN\x00LR', 'ambiguous'), (0, 'available'),
                                          ('0001', 'available'), ('any-format/OK', 'available')])
def test_lr_evidence_without_format_invention(value, expected):
    assert lr_availability(value) == expected


def test_identifier_conversion():
    assert identifier(' 000012 ') == '000012'
    assert identifier(12, '000000') == '000012'
    assert identifier(12, 'General') == '12'
