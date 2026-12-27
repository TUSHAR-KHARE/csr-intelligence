"""Row-level CSR processing. No KPI aggregation, export, network, or source writes."""
from collections import Counter
from datetime import date, timedelta

from ..cleaning.values import (Parsed, display_date, identifier, is_missing, lr_availability,
                               normalize_status, parse_date, parse_number, trim)
from ..ingestion import ingest_file
from ..ingestion.models import ProcessingResult
from ..ingestion.schema import IDENTIFIERS


def _location(source, record, column=None):
    cell = record.cells[column.position - 1] if column else None
    return {
        'source_filename': source.filename, 'worksheet': source.worksheet,
        'record_id': record.record_id, 'original_row_number': record.row_number,
        'source_record_position': record.source_record_position,
        'line_start': record.line_start, 'line_end': record.line_end,
        'original_column_name': column.name if column else None,
        'original_column_position': column.position if column else None,
        'cell_reference': cell.cell_reference if cell else None,
        'original_value': cell.original_value if cell else None,
        'cached_value': cell.value if cell and cell.formula else None,
    }


def _same(left, right):
    return type(left) is type(right) and left == right


def process_source(source, *, analysis_date):
    """Process an immutable ingestion snapshot with an explicit local analysis date."""
    if type(analysis_date) is not date:
        raise ValueError('analysis_date must be an explicit datetime.date.')
    columns = {c.field: c for c in source.columns if c.field}
    exceptions, corrections, processed = [], [], []
    seen = {}
    for record in source.records:
        row_errors = []
        cells = {key: record.cells[col.position - 1] for key, col in columns.items()}
        audit_values = {key: cell.value for key, cell in cells.items()}
        identifiers = {key: identifier(cell.value, cell.number_format)
                       for key, cell in cells.items() if key in IDENTIFIERS}

        def issue(field, category, explanation, action):
            entry = {**_location(source, record, columns.get(field)), 'field': field,
                     'error_category': category, 'explanation': explanation,
                     'recommended_action': action, 'business_identifiers': dict(identifiers)}
            row_errors.append(entry)
            exceptions.append(entry)

        def correction(field, value, reason, *, derived=False):
            original = audit_values.get(field)
            if not _same(original, value):
                corrections.append({**_location(source, record, columns.get(field)),
                                    'field': field, 'previous_effective_value': original,
                                    'corrected_value': value, 'reason': reason,
                                    'target': 'derived' if derived else 'normalized',
                                    'analysis_date': analysis_date})
                audit_values[field] = value

        normalized = {}
        source_calculations = {'actual_tat', 'delivery_delay', 'expected_delivery_date'}
        for key, cell in cells.items():
            if key in {'delivery_date'} | source_calculations:
                # E and the original calculated measures are never normalized or corrected.
                normalized[key] = cell.value
            elif key in IDENTIFIERS:
                normalized[key] = identifiers[key]
                correction(key, normalized[key], 'identifier_representation')
            elif key in {'status', 'live_status'}:
                normalized[key] = normalize_status(cell.value) or trim(cell.value)
                correction(key, normalized[key], 'recognized_status_format')
            else:
                normalized[key] = trim(cell.value)
                correction(key, normalized[key], 'surrounding_whitespace')

        def date_field(key, mandatory=False):
            cell = cells.get(key)
            if cell is None:
                return Parsed(state='missing', reason='missing_date')
            if cell.formula and cell.value is None or cell.cached_type == 'e':
                parsed = Parsed(state='invalid', reason='unavailable_formula_result')
            else:
                parsed = parse_date(cell.value, file_type=source.file_type, epoch=source.epoch,
                                    raw_xml_value=cell.raw_xml_value)
            if parsed.state == 'invalid' or mandatory and parsed.state == 'missing':
                issue(key, parsed.reason, 'Date evidence is missing, invalid or unsupported.',
                      'Verify the source date using the approved day-first convention.')
            normalized[key] = parsed.value
            if parsed.state == 'valid':
                correction(key, parsed.value, 'date_normalization')
            return parsed

        billing = date_field('billing_date', mandatory=True)
        db = date_field('db_delivery_date')
        if 'eway_bill_date' in cells:
            date_field('eway_bill_date')
        qty = parse_number(cells['qty_mt'].value, positive=True)
        standard = parse_number(cells['standard_tat'].value, positive=False)
        for key, parsed in [('qty_mt', qty), ('standard_tat', standard)]:
            if cells[key].formula and cells[key].value is None or cells[key].cached_type == 'e':
                parsed = Parsed(state='invalid', reason='unavailable_formula_result')
                if key == 'qty_mt':
                    qty = parsed
                else:
                    standard = parsed
            if parsed.state != 'valid':
                issue(key, parsed.reason,
                      'Quantity must be finite and positive.' if key == 'qty_mt' else
                      'Standard TAT must be present, finite, numeric and non-negative.',
                      'Verify the original value; no replacement or default was applied.')
                normalized[key] = cells[key].value
            else:
                normalized[key] = parsed.value
                correction(key, parsed.value, 'numeric_representation')

        chronology_valid = db.state == 'valid'
        if db.state == 'valid':
            if db.value.date() > analysis_date:
                chronology_valid = False
                issue('db_delivery_date', 'future_actual_delivery',
                      'Actual DB Delivery Date is after the analysis date.',
                      'Verify the actual receipt date or the chosen analysis date.')
            if billing.state == 'valid' and db.value < billing.value:
                chronology_valid = False
                issue('db_delivery_date', 'delivery_before_billing',
                      'DB Delivery Date precedes Billing Date.',
                      'Verify billing and distributor receipt dates.')

        lr_cell = cells['lr_number']
        lr = lr_availability(lr_cell.value)
        if lr_cell.formula and lr_cell.value is None or lr_cell.cached_type == 'e':
            lr = 'ambiguous'
        if lr == 'ambiguous':
            issue('lr_number', 'ambiguous_dispatch_evidence',
                  'LR evidence is ambiguous or malformed; it has not been treated as missing.',
                  'Verify dispatch evidence; no LR format or missing-LR alert is imposed.')

        original_status = normalize_status(cells['status'].value) if 'status' in cells else None
        original_live = normalize_status(cells['live_status'].value) if 'live_status' in cells else None
        completion_claimed = original_status == 'Delivered' or original_live in {'Delivered', 'On Time', 'Delayed'}
        classification_reason = 'date_and_dispatch_evidence'
        if db.state == 'valid' and chronology_valid:
            operational = 'Delivered'
        elif db.state == 'missing' and completion_claimed:
            operational = None
            classification_reason = 'contradictory_completion_claim'
            issue('db_delivery_date', 'delivered_without_db_date',
                  'An existing completion status has no DB Delivery Date; no downgrade was made.',
                  'Verify completion evidence before changing the delivery classification.')
        elif db.state == 'missing' and lr in {'available', 'missing'}:
            if lr == 'missing' and billing.state != 'valid':
                operational = None
                classification_reason = 'missing_billing_evidence_for_pending'
            else:
                operational = 'In Transit' if lr == 'available' else 'Pending'
        else:
            operational = None
            classification_reason = 'invalid_or_insufficient_evidence'

        expected = actual = delay = None
        if billing.state == 'valid' and standard.state == 'valid':
            try:
                expected = billing.value + timedelta(days=float(standard.value))
            except (OverflowError, ValueError):
                issue('standard_tat', 'expected_date_out_of_range',
                      'Billing Date plus Standard TAT is outside the supported date range.',
                      'Verify the supplied Standard TAT; no default was substituted.')
        applicability = ('applicable' if operational == 'Delivered' else
                         'not_applicable' if operational in {'Pending', 'In Transit'} else 'unclassified')
        if applicability == 'applicable' and billing.state == 'valid' and chronology_valid:
            actual = (db.value - billing.value).total_seconds() / 86400
            if expected is not None:
                delay = (db.value - expected).total_seconds() / 86400
        timeliness = ('Delayed' if delay > 0 else 'On Time') if delay is not None else None
        status = 'Delivered' if operational == 'Delivered' else 'Pending' if operational else None
        live = timeliness if operational == 'Delivered' else operational
        for key, value in [('status', status), ('live_status', live)]:
            if value is not None:
                correction(key, value, 'evidence_based_status', derived=True)

        # Exact complete value-pattern matches are review signals, never deletion rules.
        signature = tuple((type(c.value).__name__, c.value) for c in record.cells)
        if not any(c.formula and c.value is None for c in record.cells):
            if signature in seen:
                issue(None, 'suspected_duplicate_record',
                      'The complete observed row-value pattern repeats an earlier candidate record.',
                      'Verify record granularity; retain both records until explicitly resolved.')
                row_errors[-1]['related_record_id'] = seen[signature]
            else:
                seen[signature] = record.record_id

        processed.append({
            'record_id': record.record_id, 'source_position': _location(source, record),
            'normalized': normalized, 'operational_status': operational,
            'classification_reason': classification_reason, 'status': status, 'live_status': live,
            'dispatch_evidence': lr, 'db_date_state': db.state,
            'completed_delivery_date_evidence': db.state == 'valid',
            'derived': {'expected_delivery_date': expected, 'actual_tat': actual, 'delivery_delay': delay},
            'date_display': {'billing_date': display_date(billing.value),
                             'db_delivery_date': display_date(db.value),
                             'expected_delivery_date': display_date(expected)},
            'tat_applicability': applicability,
            'expected_delivery_date_valid': expected is not None,
            'actual_tat_valid': actual is not None, 'delivery_delay_valid': delay is not None,
            'timeliness': timeliness, 'quantity_valid': qty.state == 'valid',
            'quantity_for_kpi': qty.value if qty.state == 'valid' else None,
            'quantity_exclusion_reason': qty.reason, 'standard_tat_valid': standard.state == 'valid',
            'follow_up': {'Pending': 'CFA', 'In Transit': 'DB'}.get(operational),
            'verification_follow_up': 'CFA or Manager verification' if row_errors else None,
            'requires_verification': bool(row_errors),
            'provisional': bool(row_errors) or operational is None,
        })

    status_counts = Counter(r['operational_status'] or 'Unclassified' for r in processed)
    counts = {'candidate_records': len(source.records), 'processed_records': len(processed),
              'excluded_empty_or_formatting_rows': source.excluded_empty_rows,
              'formula_only_rows': source.formula_only_rows,
              'valid_quantity_records': sum(r['quantity_valid'] for r in processed),
              'invalid_quantity_records': sum(not r['quantity_valid'] for r in processed),
              'operational_status': {s: status_counts[s] for s in ('Pending', 'In Transit', 'Delivered', 'Unclassified')},
              'tat_applicability': {s: sum(r['tat_applicability'] == s for r in processed)
                                    for s in ('applicable', 'not_applicable', 'unclassified')},
              'actionable_exceptions': len(exceptions), 'automatic_corrections': len(corrections),
              'records_requiring_verification': sum(r['requires_verification'] for r in processed)}
    warnings = list(source.warnings)
    if not source.records:
        warnings.append('No candidate records found; no analytical results are available.')
    if any(c.formula and c.value is None for r in source.records for c in r.cells):
        warnings.append('Some Excel formulas have no cached result; formulas were not evaluated.')
    warnings.append('Stored CSR Standard TAT is used provisionally; official distance-based policy is not validated.')
    provisional = bool(exceptions) or status_counts.get('Unclassified', 0) > 0 or not source.records
    return ProcessingResult(
        {'source_filename': source.filename, 'file_type': source.file_type, 'sha256': source.sha256,
         'worksheet': source.worksheet, 'worksheet_names': source.worksheet_names,
         'epoch': source.epoch, 'encoding': source.encoding, 'columns': source.columns,
         'analysis_date': analysis_date, 'header_row': source.header_row,
         'rows_after_header': source.rows_after_header,
         'row_count_unit': 'worksheet_rows' if source.file_type == 'xlsx' else 'csv_logical_records',
         'contract_version': 'phase-1-v1'}, source.records, tuple(processed), tuple(exceptions),
        tuple(corrections), counts, tuple(warnings),
        {'provisional': provisional,
         'empty_dataset': not source.records,
         'quantity_results_provisional': counts['invalid_quantity_records'] > 0 or status_counts.get('Unclassified', 0) > 0
                                         or any(e['error_category'] == 'suspected_duplicate_record' for e in exceptions),
         'status_results_provisional': status_counts.get('Unclassified', 0) > 0,
         'standard_tat_policy_verified': False,
         'record_aggregation_basis': 'all_valid_material_or_delivery_rows',
         'source_records_deleted': 0})


def process_file(path, *, analysis_date, config=None):
    return process_source(ingest_file(path, config), analysis_date=analysis_date)
