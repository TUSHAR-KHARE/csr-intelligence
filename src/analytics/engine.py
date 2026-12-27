"""Prepare a Phase 1 snapshot once; reuse it for independent filtered analyses."""
from collections import defaultdict
from copy import deepcopy
from datetime import date, datetime

from .charts import calculate_charts
from .filters import DIMENSIONS, filter_options, select_rows
from .kpis import calculate_kpis
from .models import (AnalyticsResult, AnalyticsRow, ChartOptions, Filters, STATUSES, TIMELINESS,
                     distributor_identity, finite_decimal, text_value)


class AnalyticsEngine:
    def __init__(self, processing_result):
        if processing_result.source_metadata.get('contract_version') != 'phase-1-v1':
            raise ValueError('Expected the approved Phase 1 processing-result contract.')
        self._source = deepcopy(processing_result.source_metadata)
        self._source_quality = deepcopy(processing_result.data_quality)
        available = {c.field for c in self._source['columns'] if c.field}
        self._availability = {d: field is None or field in available for d, field in DIMENSIONS.items()}
        self._exceptions = deepcopy(processing_result.validation_exceptions)
        self._corrections = deepcopy(processing_result.correction_history)
        self._source_warnings = tuple(processing_result.warnings)
        rows, variants = [], defaultdict(set)
        for record in processing_result.processed_records:
            norm = record['normalized']
            status = record['operational_status']
            if status is not None and status not in STATUSES:
                raise ValueError('Unknown Phase 1 operational status; no analytics reclassification applied.')
            completed = status == 'Delivered' and record['tat_applicability'] == 'applicable'
            timely = record['timeliness'] if completed and record['delivery_delay_valid'] else None
            if timely is not None and timely not in TIMELINESS:
                raise ValueError('Unknown validated Phase 1 timeliness.')
            qty = finite_decimal(record['quantity_for_kpi']) if record['quantity_valid'] else None
            if qty is not None and qty <= 0:
                raise ValueError('Phase 1 quantity eligibility is inconsistent; no replacement was made.')
            standard = finite_decimal(norm['standard_tat']) if completed and record['standard_tat_valid'] else None
            actual = finite_decimal(record['derived']['actual_tat']) if completed and record['actual_tat_valid'] else None
            if standard is not None and standard < 0 or actual is not None and actual < 0:
                raise ValueError('Phase 1 completed TAT validity is inconsistent.')
            billing = norm.get('billing_date')
            billing = billing.date() if isinstance(billing, datetime) else billing if type(billing) is date else None
            name = norm.get('ship_to_party_name')
            key = distributor_identity(name)
            display = ' '.join(name.split()) if key is not None else None
            if key is not None:
                variants[key].add(display)
            code = norm.get('ship_to_party')
            # Codes are audit evidence, not name identities; impose no new format/placeholder rule.
            code = code if isinstance(code, str) and code else None
            rows.append(AnalyticsRow(
                record['record_id'], qty, record['quantity_exclusion_reason'], status, timely, standard, actual,
                billing, key, display, code,
                text_value(norm.get('ship_to_party_city')), text_value(norm.get('forwarding_agent_name')),
                text_value(norm.get('vehicle_number')), record['provisional']))
        self._rows = tuple(rows)
        if len({r.record_id for r in rows}) != len(rows):
            raise ValueError('Phase 1 source record IDs must be unique; no candidate was deduplicated.')
        self._labels = {key: min(values) for key, values in variants.items()}
        self._options = filter_options(self._rows, self._availability, self._labels)

    def analyze(self, filters=None, chart_options=None):
        filters = Filters() if filters is None else filters
        chart_options = ChartOptions() if chart_options is None else chart_options
        if not isinstance(chart_options, ChartOptions):
            raise ValueError('chart_options must be a ChartOptions instance.')
        chart_options.validate()
        rows, filter_warnings = select_rows(self._rows, filters, self._availability)
        ids = {r.record_id for r in rows}
        exceptions = tuple(deepcopy(e) for e in self._exceptions if e['record_id'] in ids)
        corrections = tuple(deepcopy(c) for c in self._corrections if c['record_id'] in ids)
        duplicates = any(e['error_category'] == 'suspected_duplicate_record' for e in exceptions)
        kpis, coverage = calculate_kpis(rows, self._availability, suspected_duplicates=duplicates)
        charts = calculate_charts(rows, kpis, coverage, self._availability, self._labels, chart_options)
        trace = []
        groups = defaultdict(list)
        for row in rows:
            if row.distributor is not None:
                groups[row.distributor].append(row)
        for key, group in sorted(groups.items()):
            trace.append({'identity': key, 'label': self._labels[key],
                          'ship_to_party_codes': sorted({r.ship_to_party_code for r in group if r.ship_to_party_code}),
                          'record_ids': [r.record_id for r in group]})
        coverage['input_records'] = len(self._rows)
        coverage['filtered_out_records'] = len(self._rows) - len(rows)
        coverage['unavailable_dimensions'] = [d for d, available in self._availability.items() if not available]
        warnings = list(filter_warnings)
        warnings.extend(f'Optional source dimension is unavailable: {d}.' for d in coverage['unavailable_dimensions'])
        if coverage['invalid_quantity_records']:
            warnings.append('Invalid quantities are excluded from MT calculations; source records are retained.')
        if coverage['unclassified_operational_records']:
            warnings.append('Unresolved operational records remain unclassified; affected eligible MT is disclosed separately.')
        if coverage['unclassified_delivered_timeliness_records']:
            warnings.append('Completed records without valid timeliness are excluded from the on-time-rate denominator.')
        if coverage['unidentified_distributor_records']:
            warnings.append('Missing or invalid distributor names remain unidentified; they are not distinct distributors.')
        if coverage['unidentified_vehicle_records']:
            warnings.append('Missing or invalid vehicle identifiers are excluded from the distinct count.')
        provisional = any(r.provisional for r in rows) or any(m.provisional for m in kpis.values())
        return AnalyticsResult(deepcopy(self._source), deepcopy(self._source_quality), kpis, charts, deepcopy(self._options), filters,
                               tuple(r.record_id for r in rows), coverage, tuple(trace), exceptions, corrections,
                               tuple(warnings), self._source_warnings, provisional)
