"""Web filter limits use the full prepared dataset, never a narrowed result."""
from datetime import date
import re


class BillingDateRejected(ValueError):
    pass


def parse_billing_date(value):
    if value is None:
        return None
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        raise BillingDateRejected()
    try:
        return date.fromisoformat(value)
    except ValueError as error:
        raise BillingDateRejected() from error


def billing_bounds(engine):
    dates = [row.billing_date for row in engine._rows if row.billing_date is not None]
    return (min(dates), max(dates)) if dates else (None, None)


def validate_billing_range(engine, filters):
    start, end = billing_bounds(engine)
    for value in (filters.billing_start, filters.billing_end):
        if value is not None and (start is None or not start <= value <= end):
            raise BillingDateRejected()
    if filters.billing_start and filters.billing_end and filters.billing_start > filters.billing_end:
        raise BillingDateRejected()
    return {'start': start.isoformat() if start else None, 'end': end.isoformat() if end else None,
            'basis': 'complete_dataset_valid_billing_dates'}
