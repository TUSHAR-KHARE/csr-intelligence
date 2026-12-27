"""One selection is shared by all KPIs and charts. No source reclassification."""
from datetime import date

from .models import Filters, STATUSES, TIMELINESS, distributor_identity, text_value

DIMENSIONS = {'db': 'ship_to_party_name', 'city': 'ship_to_party_city',
              'transporter': 'forwarding_agent_name', 'vehicle': 'vehicle_number',
              'status': None, 'timeliness': None, 'billing_date': 'billing_date'}
ROW_FIELDS = {'db': 'distributor', 'city': 'city', 'transporter': 'transporter',
              'vehicle': 'vehicle', 'status': 'status', 'timeliness': 'timeliness'}


def validate_filters(filters):
    if not isinstance(filters, Filters):
        raise ValueError('filters must be a Filters instance.')
    for value in (filters.billing_start, filters.billing_end):
        if value is not None and type(value) is not date:
            raise ValueError('Billing date bounds must be datetime.date values.')
    if filters.billing_start and filters.billing_end and filters.billing_start > filters.billing_end:
        raise ValueError('Billing date start cannot follow the end.')
    selected = {}
    for dimension in ROW_FIELDS:
        values = getattr(filters, dimension)
        if values is None:
            continue
        if not isinstance(values, tuple) or not values:
            raise ValueError('Filter selections must be nonempty tuples; use None for All/reset.')
        if any(v is not None and (not isinstance(v, str) or text_value(v) is None) for v in values):
            raise ValueError('Invalid filter value; use None within a selection for unidentified records.')
        if dimension in {'status', 'timeliness'}:
            allowed = STATUSES if dimension == 'status' else TIMELINESS
            if any(v is not None and v not in allowed for v in values):
                raise ValueError('Unsupported operational status or timeliness filter.')
        selected[dimension] = frozenset(distributor_identity(v) if dimension == 'db' else
                                        v.strip() if isinstance(v, str) else None for v in values)
    return selected


def select_rows(rows, filters, availability):
    selected = validate_filters(filters)
    unavailable = [d for d in selected if not availability[d]]
    if unavailable:
        return (), tuple(f'Requested filter dimension is unavailable: {d}; no records matched.' for d in unavailable)
    result = []
    for row in rows:
        if filters.billing_start or filters.billing_end:
            if row.billing_date is None:
                continue
            if filters.billing_start and row.billing_date < filters.billing_start:
                continue
            if filters.billing_end and row.billing_date > filters.billing_end:
                continue
        if all(getattr(row, ROW_FIELDS[d]) in values for d, values in selected.items()):
            result.append(row)
    return tuple(result), ()


def filter_options(rows, availability, distributor_labels):
    options = {}
    for dimension, attr in ROW_FIELDS.items():
        values = {getattr(r, attr) for r in rows}
        ordered = sorted((v for v in values if v is not None), key=lambda x: (x.casefold(), x))
        if None in values:
            ordered.append(None)
        missing_label = ('Unclassified' if dimension == 'status' else 'Unclassified / Not applicable'
                         if dimension == 'timeliness' else 'Unidentified')
        options[dimension] = {'available': availability[dimension], 'options': [
            {'value': v, 'label': missing_label
             if v is None else distributor_labels[v] if dimension == 'db' else v}
            for v in ordered] if availability[dimension] else []}
    dates = [r.billing_date for r in rows if r.billing_date is not None]
    options['billing_date'] = {'available': availability['billing_date'],
                               'minimum': min(dates) if dates else None,
                               'maximum': max(dates) if dates else None,
                               'missing_records': sum(r.billing_date is None for r in rows)}
    return options
