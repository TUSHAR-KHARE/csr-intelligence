"""Read-only table projection from Phase 1; no analytical calculations."""
from ..analytics.models import distributor_identity, json_value, text_value


TABLE_COLUMNS = [
    {'key': 'source_row', 'label': 'Source row', 'format': 'text'},
    {'key': 'billing_date', 'label': 'Billing date', 'format': 'date'},
    {'key': 'distributor', 'label': 'Distributor', 'format': 'text'},
    {'key': 'city', 'label': 'City', 'format': 'text'},
    {'key': 'transporter', 'label': 'Transporter', 'format': 'text'},
    {'key': 'vehicle', 'label': 'Vehicle', 'format': 'text'},
    {'key': 'status', 'label': 'Delivery status', 'format': 'status'},
    {'key': 'timeliness', 'label': 'Timeliness', 'format': 'status'},
    {'key': 'quantity_mt', 'label': 'Qty in MT', 'format': 'quantity'},
    {'key': 'standard_tat', 'label': 'Standard TAT', 'format': 'number'},
    {'key': 'actual_tat', 'label': 'Actual TAT', 'format': 'number'},
    {'key': 'delivery_delay', 'label': 'Delay (days)', 'format': 'number'},
]


def project_table(processed, engine):
    rows = {}
    for record in processed.processed_records:
        fields = record['normalized']
        identity = distributor_identity(fields.get('ship_to_party_name'))
        position = record['source_position']
        rows[record['record_id']] = json_value({
            'record_id': record['record_id'],
            'source_row': position['original_row_number'] or position['source_record_position'],
            'billing_date': fields.get('billing_date'),
            'db_delivery_date': fields.get('db_delivery_date'),
            'expected_delivery_date': record['derived']['expected_delivery_date'],
            'distributor': engine._labels.get(identity),
            'ship_to_party_code': fields.get('ship_to_party'),
            'city': text_value(fields.get('ship_to_party_city')),
            'transporter': text_value(fields.get('forwarding_agent_name')),
            'vehicle': text_value(fields.get('vehicle_number')),
            'status': record['operational_status'], 'timeliness': record['timeliness'],
            'quantity_mt': record['quantity_for_kpi'], 'source_quantity': fields.get('qty_mt'),
            'quantity_exclusion_reason': record['quantity_exclusion_reason'],
            'standard_tat': fields.get('standard_tat') if record['standard_tat_valid'] else None,
            'actual_tat': record['derived']['actual_tat'],
            'delivery_delay': record['derived']['delivery_delay'],
            'requires_verification': record['requires_verification'],
            'follow_up': record['follow_up'],
        })
    return rows
