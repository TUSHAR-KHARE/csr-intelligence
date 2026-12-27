"""Verified CSR labels. Explicit mappings select one-based source positions."""
from dataclasses import dataclass, field
import re

from .models import IngestionError, SourceColumn


LABELS = {
    'plant': 'Plant', 'plant_city': 'Plant City', 'name': 'Name',
    'sales_order': 'Sales Order', 'delivery_date': 'Delivery Date',
    'delivery_number': 'Delivery Number', 'billing_date': 'Billing Date',
    'billing_document': 'Billing Document', 'billing_type': 'Billing Type',
    'sold_to_party': 'Sold to Party', 'ship_to_party': 'Ship to Party',
    'ship_to_party_name': 'Ship to Party Name', 'ship_to_party_city': 'Ship to Party City',
    'unloading_point_name': 'Unloading Point Name', 'unloading_point_city': 'Unloading Point City',
    'forwarding_agent_name': 'Forwarding Agent Name', 'vehicle_number': 'Vehicle No',
    'vehicle_type': 'Vehicle Type', 'lr_number': 'LR No.', 'eway_bill_number': 'Eway Bill No',
    'eway_bill_date': 'Eway Bill Date', 'invoiced_qty': 'Invoiced Qty', 'net_value': 'Net Value',
    'qty_mt': 'Qty in MT', 'standard_tat': 'Standard TAT',
    'expected_delivery_date': 'Expected Delivery Date', 'actual_tat': 'Actual TAT',
    'delivery_delay': 'Delivery Delay', 'live_status': 'Live Status', 'status': 'Status',
    'db_delivery_date': 'DB Delivery Date',
}
REQUIRED = frozenset({'billing_date', 'db_delivery_date', 'lr_number', 'qty_mt', 'standard_tat'})
IDENTIFIERS = frozenset({'plant', 'sales_order', 'delivery_number', 'billing_document',
                         'sold_to_party', 'ship_to_party', 'vehicle_number', 'lr_number',
                         'eway_bill_number'})
EXCLUDED = frozenset({'on time delivered', 'on time', 'delivered', 'pending'})


def label_key(value):
    return re.sub(r'\s+', ' ', value.strip()).casefold() if isinstance(value, str) else ''


@dataclass(frozen=True)
class IngestionConfig:
    worksheet_name: str = 'CSR'
    header_row: int = 1
    column_mapping: dict[str, int] = field(default_factory=dict)
    csv_encoding: str | None = None


def resolve_columns(headers, mapping):
    if set(mapping) - LABELS.keys():
        raise IngestionError('Column mapping contains unknown analytical fields.')
    if any(type(p) is not int or not 1 <= p <= len(headers) for p in mapping.values()):
        raise IngestionError('Column mappings must use existing one-based column positions.')
    selected = {}
    for key, label in LABELS.items():
        matches = [i for i, h in enumerate(headers, 1) if label_key(h) == label_key(label)]
        if key in mapping:
            selected[key] = mapping[key]
        elif len(matches) > 1:
            raise IngestionError(f'Ambiguous duplicate column for {label}; supply an explicit mapping.')
        elif matches:
            selected[key] = matches[0]
    missing = REQUIRED - selected.keys()
    if missing:
        raise IngestionError('Missing essential CSR columns: ' + ', '.join(LABELS[k] for k in sorted(missing)))
    if len(set(selected.values())) != len(selected):
        raise IngestionError('A source column cannot map to multiple analytical fields.')
    reverse = {v: k for k, v in selected.items()}
    columns = []
    for position, name in enumerate(headers, 1):
        key = reverse.get(position)
        role = ('required' if key in REQUIRED else 'optional') if key else (
            'excluded' if label_key(name) in EXCLUDED else 'unresolved')
        if key == 'delivery_date':
            role = 'preserved_excluded'
        columns.append(SourceColumn(position, name, key, role))
    return tuple(columns)
