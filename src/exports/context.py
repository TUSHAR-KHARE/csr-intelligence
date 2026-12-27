"""Presentation snapshot from a trusted, already selected analytics view."""
from copy import deepcopy
from datetime import datetime, timezone


class ExportUnavailable(ValueError):
    """Sanitized foundation errors for future authenticated export routes."""
    def __init__(self, code, status=409):
        self.code, self.status = code, status
        super().__init__(code)


def build_export_context(analysis, *, generated_at=None):
    """Consume the server view, never client-supplied KPI/chart/record values."""
    if analysis is None:
        raise ExportUnavailable('no_active_dataset', 400)
    timestamp = generated_at if generated_at is not None else datetime.now(timezone.utc)
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ValueError('Export generation time must include a timezone.')
    source = analysis['source_metadata']
    context = {
        'contract_version': 'csr-export-v1',
        'metadata': {
            'source_mode': analysis['mode'], 'source_filename': source['source_filename'],
            'source_sha256': source['sha256'], 'analysis_date': source['analysis_date'],
            'generated_at': timestamp.astimezone(timezone.utc).isoformat(),
            'reporting_period': analysis['reporting_period'],
            'billing_date_bounds': analysis['billing_date_bounds'],
            'applied_filters': analysis['active_filters'],
            'chart_options': {key: analysis['charts'][chart]['limit'] for key, chart in (
                ('distributor_top', 'distributor_analysis'), ('city_top', 'city_analysis'),
                ('transporter_top', 'transporter_performance'))},
            'selected_records': analysis['coverage']['selected_records'],
            'provisional': analysis['provisional'],
            'numeric_presentation': 'half-even-max-2dp-grouped-trimmed',
        },
        'kpis': analysis['kpis'], 'charts': analysis['charts'],
        'records': analysis['table'], 'record_ids': analysis['record_ids'],
        'coverage': analysis['coverage'], 'warnings': analysis['warnings'],
        'source_warnings': analysis['source_warnings'],
    }
    # Freeze by ownership: callers can format their private copy without mutating
    # the live dashboard result. Exact decimal strings stay untouched.
    return deepcopy(context)
