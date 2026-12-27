"""Synthetic sample round-trips and the shared, session-scoped export foundation."""
from copy import deepcopy
from datetime import date, datetime, timezone
from io import BytesIO, StringIO
from pathlib import Path
import csv
import json

import openpyxl
import pytest

from src import process_file
from src.analytics import AnalyticsEngine
from src.exports import ExportUnavailable, build_export_context
from src.web import create_app
from src.web.synthetic import demo_csv, DEMO_DATE
from src.ingestion.schema import LABELS


@pytest.fixture
def app(tmp_path):
    app = create_app({'TESTING': True, 'MAINTENANCE': False, 'TEMP_ROOT': str(tmp_path/'spools')})
    yield app
    app.extensions['csr']['close']()


def context(client):
    boot = client.get('/api/bootstrap').json
    return boot, {'Origin': 'http://localhost', 'X-Tab-Key': boot['tab'], 'X-CSRF-Token': boot['csrf']}


def selection(analysis, handle=None):
    return {'mode': analysis['mode'], 'handle': handle,
        'source_sha256': analysis['source_metadata']['sha256'],
        'analysis_date': analysis['source_metadata']['analysis_date'],
        'filters': analysis['active_filters'], 'charts': {
            'distributor_top': analysis['charts']['distributor_analysis']['limit'],
            'city_top': analysis['charts']['city_analysis']['limit'],
            'transporter_top': analysis['charts']['transporter_performance']['limit']}}


@pytest.mark.parametrize('format_name', ['csv', 'xlsx'])
def test_download_headers_and_no_dataset_activation(app, format_name):
    client = app.test_client()
    result = client.get('/downloads/sample.'+format_name)
    assert result.status_code == 200
    assert f'filename=CSR_Sample_Report.{format_name}' in result.headers['Content-Disposition']
    assert result.mimetype == ('text/csv' if format_name == 'csv' else
        'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    assert result.headers['Cache-Control'] == 'no-store' and not result.headers.get('Set-Cookie')
    assert app.extensions['csr']['demo'] is None and not app.extensions['csr']['cache'].entries
    assert client.get('/api/bootstrap').json['mode'] == 'welcome'


def test_csv_identical_and_xlsx_business_cells_equivalent(app):
    client = app.test_client()
    canonical = demo_csv()
    assert client.get('/downloads/sample.csv').data == canonical
    reader = csv.DictReader(StringIO(canonical.decode()))
    rows = list(reader)
    workbook = openpyxl.load_workbook(BytesIO(client.get('/downloads/sample.xlsx').data), data_only=False)
    try:
        assert workbook.sheetnames == ['CSR']
        sheet = workbook['CSR']
        assert sheet.max_row == 73 and sheet.max_column == len(reader.fieldnames)
        assert [cell.value for cell in sheet[1]] == reader.fieldnames
        for source, actual in zip(rows, sheet.iter_rows(min_row=2), strict=True):
            for name, cell in zip(reader.fieldnames, actual, strict=True):
                expected = source[name]
                assert cell.data_type != 'f' and not cell.hyperlink
                if not expected:
                    assert cell.value is None
                elif name in {LABELS['billing_date'], LABELS['db_delivery_date']}:
                    assert cell.value.strftime('%d-%m-%Y') == expected
                    assert cell.number_format == 'DD-MM-YYYY'
                elif name in {LABELS['qty_mt'], LABELS['standard_tat']}:
                    from decimal import Decimal
                    assert cell.data_type == 'n'
                    assert Decimal(str(cell.value)) == Decimal(expected)
                else:
                    assert cell.value == expected and cell.data_type == 's'
        assert workbook.properties.creator == 'CSR Intelligence'
    finally:
        workbook.close()


@pytest.mark.parametrize('format_name', ['csv', 'xlsx'])
def test_download_reuploads_match_canonical_analytics(app, tmp_path, format_name):
    client = app.test_client()
    download = client.get('/downloads/sample.'+format_name)
    boot, headers = context(client)
    result = client.post('/api/upload', headers=headers, data={
        'file': (BytesIO(download.data), 'CSR_Sample_Report.'+format_name),
        'parameters': json.dumps({'analysis_date': DEMO_DATE.isoformat()})})
    assert result.status_code == 200
    path = tmp_path/'canonical.csv'
    path.write_bytes(demo_csv())
    expected = AnalyticsEngine(process_file(path, analysis_date=DEMO_DATE)).analyze().to_dict()
    actual = result.json['analysis']
    assert actual['kpis'] == expected['kpis'] and actual['charts'] == expected['charts']
    assert actual['coverage'] == expected['coverage'] and actual['warnings'] == expected['warnings']
    assert actual['active_filters'] == expected['active_filters'] and len(actual['record_ids']) == 72
    assert actual['source_metadata']['analysis_date'] == DEMO_DATE.isoformat()
    assert not list(Path(app.config['TEMP_ROOT']).iterdir())


def test_download_does_not_replace_existing_filtered_analysis(app):
    client = app.test_client()
    _, headers = context(client)
    uploaded = client.post('/api/upload', headers=headers, data={
        'file': (BytesIO(demo_csv()), 'synthetic.csv'),
        'parameters': json.dumps({'analysis_date': '2026-02-01', 'filters': {'status': ['Pending']}})}).json
    handle = uploaded['handle']
    before = client.post('/api/analyze', headers=headers, json={'handle': handle, 'filters': {'status': ['Pending']}}).json
    for format_name in ['csv', 'xlsx']:
        assert client.get('/downloads/sample.'+format_name).status_code == 200
    after = client.post('/api/analyze', headers=headers, json={'handle': handle, 'filters': {'status': ['Pending']}}).json
    assert before == after


def test_export_context_resolves_accepted_sample_selection_and_exact_values(app):
    client = app.test_client()
    boot, headers = context(client)
    analysis = client.post('/api/demo', headers=headers, json={
        'filters': {'status': ['Delivered']}, 'charts': {'distributor_top': 5}}).json['analysis']
    before = deepcopy(analysis)
    timestamp = datetime(2026, 12, 26, 12, tzinfo=timezone.utc)
    result = app.extensions['csr']['export_context'](boot['tab'], selection(analysis), generated_at=timestamp)
    assert result['contract_version'] == 'csr-export-v1'
    assert result['kpis'] == analysis['kpis'] and result['charts'] == analysis['charts']
    assert result['records'] == analysis['table'] and result['record_ids'] == analysis['record_ids']
    assert result['metadata']['applied_filters'] == analysis['active_filters']
    assert result['metadata']['analysis_date'] == DEMO_DATE.isoformat()
    assert result['metadata']['chart_options']['distributor_top'] == 5
    assert result['metadata']['generated_at'] == timestamp.isoformat()
    assert 'filter_options' not in result and 'validation_exceptions' not in result
    result['kpis'].clear()
    assert analysis == before # Formatting a private snapshot cannot mutate the live DTO.
    json.dumps(result, allow_nan=False)


def test_uploaded_context_isolation_cache_miss_and_rebuild(app):
    client = app.test_client()
    boot, headers = context(client)
    def upload():
        return client.post('/api/upload', headers=headers, data={
            'file': (BytesIO(demo_csv()), 'synthetic.csv'),
            'parameters': json.dumps({'analysis_date': '2026-02-01', 'filters': {'status': ['Pending']}})}).json
    uploaded = upload()
    active = selection(uploaded['analysis'], uploaded['handle'])
    resolve = app.extensions['csr']['export_context']
    first = resolve(boot['tab'], active)
    assert first['metadata']['analysis_date'] == '2026-02-01'
    other, _ = context(client)
    with pytest.raises(ExportUnavailable, match='rebuild_required'):
        resolve(other['tab'], active)
    app.extensions['csr']['cache'].entries.clear()
    with pytest.raises(ExportUnavailable, match='rebuild_required'):
        resolve(boot['tab'], active)
    rebuilt = upload()
    second = resolve(boot['tab'], selection(rebuilt['analysis'], rebuilt['handle']))
    assert first['kpis'] == second['kpis'] and first['charts'] == second['charts']
    assert first['metadata']['applied_filters'] == second['metadata']['applied_filters']
    assert first['metadata']['analysis_date'] == second['metadata']['analysis_date']


@pytest.mark.parametrize('mutate', [lambda value: value.update(source_sha256='wrong'),
    lambda value: value.update(analysis_date='2030-01-01')])
def test_export_context_rejects_mismatched_source_or_cutoff(app, mutate):
    client = app.test_client()
    boot, headers = context(client)
    analysis = client.post('/api/demo', headers=headers, json={}).json['analysis']
    active = selection(analysis)
    mutate(active)
    with pytest.raises(ExportUnavailable, match='analysis_changed'):
        app.extensions['csr']['export_context'](boot['tab'], active)


@pytest.mark.parametrize('value', [None, {}, {'mode': 'uploaded'}])
def test_missing_or_incomplete_export_context_fails_safely(app, value):
    with pytest.raises(ExportUnavailable):
        app.extensions['csr']['export_context']('tab', value)


def test_unknown_sample_format_and_no_get_analytical_export(app):
    client = app.test_client()
    assert client.get('/downloads/sample.pdf').status_code == 404
    assert client.get('/api/export/pdf').status_code == 405
    assert client.application.extensions['csr']['demo'] is None
    with pytest.raises(ExportUnavailable, match='no_active_dataset'):
        build_export_context(None)
