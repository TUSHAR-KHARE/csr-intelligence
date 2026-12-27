from concurrent.futures import ThreadPoolExecutor
from datetime import date
from io import BytesIO
import json
import logging
from pathlib import Path
import subprocess
import time
from zipfile import ZipFile

import pytest

from src import process_file
from src.analytics import AnalyticsEngine
from src.web import create_app, LIMITS
from src.web.processing import Processor
from src.web.store import AnalysisCache
from src.web.synthetic import demo_csv, DEMO_DATE
from src.web.uploads import UploadRejected, filename, preflight


@pytest.fixture
def app(tmp_path):
    result = create_app({'TESTING': True, 'MAINTENANCE': False, 'TEMP_ROOT': str(tmp_path/'spools')})
    yield result
    result.extensions['csr']['close']()


def context(client):
    boot = client.get('/api/bootstrap').json
    return boot, {'Origin': 'http://localhost', 'X-Tab-Key': boot['tab'], 'X-CSRF-Token': boot['csrf']}


def upload(client, headers, payload, name='sample.csv', params=None):
    return client.post('/api/upload', headers=headers, data={
        'file': (BytesIO(payload), name), 'parameters': json.dumps(params or {'analysis_date': '2026-01-31'})})


def test_root_and_bootstrap_are_welcome_only_and_never_set_cookies(app):
    client = app.test_client()
    page = client.get('/')
    first, second = client.get('/api/bootstrap'), client.get('/api/bootstrap')
    assert page.status_code == 200 and b'Welcome to CSR Intelligence' in page.data
    assert first.json['tab'] != second.json['tab']
    assert first.json['mode'] == 'welcome' and 'demo' not in first.json
    assert first.json['capabilities'] == {'kpis': 12, 'charts': 7, 'filters': 7}
    assert app.extensions['csr']['demo'] is None
    assert not page.headers.get('Set-Cookie') and not first.headers.get('Set-Cookie')
    assert first.headers['Cache-Control'] == 'no-store'
    assert 'nosniff' == first.headers['X-Content-Type-Options']
    assert client.get('/static/session.mjs').mimetype in {'application/javascript', 'text/javascript'}


def test_csv_engine_integration_isolation_and_explicit_clear(app, make_csv, analytics_rows):
    path = make_csv(analytics_rows)
    payload = path.read_bytes()
    client = app.test_client()
    _, headers = context(client)
    response = upload(client, headers, payload)
    assert response.status_code == 200
    handle = response.json['handle']
    engine = AnalyticsEngine(process_file(path, analysis_date=date(2026, 1, 31)))
    assert response.json['analysis']['kpis'] == engine.analyze().to_dict()['kpis']
    assert response.json['analysis']['reporting_period']['start'] == '2026-01-01'
    assert not list(Path(app.config['TEMP_ROOT']).iterdir())
    _, other_headers = context(client)
    wrong = client.post('/api/analyze', json={'handle': handle}, headers=other_headers)
    assert wrong.status_code == 409
    selected = client.post('/api/analyze', json={'handle': handle, 'filters': {'status': ['Pending']}}, headers=headers)
    assert selected.status_code == 200 and selected.json['analysis']['kpis']['total_mt']['value'] == '5'
    assert selected.json['analysis']['reporting_period']['start'] == '2026-01-04'
    assert client.get('/api/bootstrap').json['mode'] == 'welcome'
    assert client.post('/api/clear', json={'handle': handle}, headers=other_headers).status_code == 204
    assert client.post('/api/analyze', json={'handle': handle}, headers=headers).status_code == 200
    assert client.post('/api/clear', json={'handle': handle}, headers=headers).status_code == 204
    assert client.post('/api/analyze', json={'handle': handle}, headers=headers).status_code == 409


def test_xlsx_passes_protected_pipeline(app, make_xlsx, row):
    client = app.test_client()
    _, headers = context(client)
    result = upload(client, headers, make_xlsx([row]).read_bytes(), 'safe.xlsx')
    assert result.status_code == 200
    assert result.json['analysis']['kpis']['total_mt']['value'] == '1.25'


def test_explicit_legacy_csv_encoding_reuses_phase1_contract(app, make_csv, row):
    row['Ship to Party Name'] = 'SYNTHETIC Caf\u00e9'
    path = make_csv([row], encoding='cp1252')
    client = app.test_client()
    _, headers = context(client)
    response = upload(client, headers, path.read_bytes(), params={'analysis_date': '2026-01-31', 'encoding': 'cp1252'})
    assert response.status_code == 200
    assert response.json['analysis']['source_metadata']['encoding'] == 'cp1252'
    assert response.json['analysis']['kpis']['total_distributors']['value'] == 1


def test_rebuild_after_backend_reclamation_preserves_input_analysis(app, make_csv, analytics_rows):
    client = app.test_client()
    _, headers = context(client)
    payload = make_csv(analytics_rows).read_bytes()
    initial = upload(client, headers, payload)
    cache = app.extensions['csr']['cache']
    cache.clock = lambda: 10**20
    cache.sweep()
    assert not cache.entries
    assert client.post('/api/analyze', json={'handle': initial.json['handle']}, headers=headers).json['error'] == 'rebuild_required'
    rebuilt = upload(client, headers, payload)
    assert rebuilt.status_code == 200
    assert rebuilt.json['analysis'] == initial.json['analysis']
    _, fresh_headers = context(client)
    assert client.post('/api/analyze', json={'handle': rebuilt.json['handle']}, headers=fresh_headers).status_code == 409


def test_cache_reclamation_does_not_destroy_inflight_reference():
    now = [0]
    cache = AnalysisCache(max_entries=1, max_bytes=10, residency=5, clock=lambda: now[0])
    key = cache.put('tab1', {'kept': True}, 4)
    pinned = cache.get('tab1', key)
    now[0] = 10**12
    cache.sweep()
    assert cache.get('tab1', key) is None and pinned.engine == {'kept': True}
    cache.put('tab2', object(), 6)
    assert len(cache.entries) == 1
    with pytest.raises(ValueError):
        cache.put('tab3', object(), 11)


def test_concurrent_cache_owners_do_not_leak():
    cache = AnalysisCache(max_entries=50)
    def request(i):
        key = cache.put(str(i), i, 1)
        assert cache.get(str(i), key).engine == i
        assert cache.get(str(i+1), key) is None
        cache.remove(str(i+1), key)
        assert cache.get(str(i), key).engine == i
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(request, range(20)))


@pytest.mark.parametrize('name', ['../secret.csv', 'C:\\file.xlsx', 'bad\x00.csv', '<file>.csv', 'bad.exe', 'x.xlsm', 'x.csv '])
def test_unsafe_filenames_rejected(name):
    with pytest.raises(UploadRejected):
        filename(name)


@pytest.mark.parametrize('payload,name', [(b'not a zip', 'x.xlsx'), (b'"unfinished', 'x.csv'),
                                          (b'Wrong,Schema\n1,2', 'x.csv'), (b'\xff\xff', 'x.csv')])
def test_malformed_files_are_sanitized_and_cleaned(app, payload, name):
    client = app.test_client()
    _, headers = context(client)
    result = upload(client, headers, payload, name)
    assert result.status_code == 400
    assert set(result.json) == {'error'}
    assert not list(Path(app.config['TEMP_ROOT']).iterdir())
    assert not app.extensions['csr']['cache'].entries


@pytest.mark.parametrize('xml', [b'<!DOCTYPE x [<!ENTITY a "b">]><x/>',
                                b'<Relationships><Relationship TargetMode="External"/></Relationships>'])
def test_dtd_external_relationships_rejected(xml):
    stream = BytesIO()
    with ZipFile(stream, 'w') as archive:
        archive.writestr('xl/workbook.xml', xml)
    with pytest.raises(UploadRejected):
        preflight(stream.getvalue(), '.xlsx', LIMITS)


def test_workbook_dimensions_and_archive_expansion_limits(make_xlsx, row):
    path = make_xlsx([row], formatting_row=10001)
    with pytest.raises(UploadRejected):
        preflight(path.read_bytes(), '.xlsx', LIMITS)
    with pytest.raises(UploadRejected):
        preflight(path.read_bytes(), '.xlsx', {**LIMITS, 'EXPANDED_BYTES': 1})


def test_passive_printer_settings_allowed_but_macro_binary_rejected(make_xlsx, row):
    path = make_xlsx([row])
    with ZipFile(path, 'a') as archive:
        archive.writestr('xl/printerSettings/printerSettings1.bin', b'passive synthetic printer settings')
    preflight(path.read_bytes(), '.xlsx', LIMITS)
    with ZipFile(path, 'a') as archive:
        archive.writestr('xl/vbaProject.bin', b'not permitted')
    with pytest.raises(UploadRejected):
        preflight(path.read_bytes(), '.xlsx', LIMITS)


def test_macro_relationship_rejected_even_under_printer_name():
    stream = BytesIO()
    with ZipFile(stream, 'w') as archive:
        archive.writestr('xl/_rels/workbook.xml.rels', '<Relationships><Relationship Type="vbaProject" Target="printerSettings/a.bin"/></Relationships>')
    with pytest.raises(UploadRejected):
        preflight(stream.getvalue(), '.xlsx', LIMITS)


@pytest.mark.parametrize('xml,allowed', [('<workbook/>', True), ('<!DOCTYPE x [<!ENTITY a "b">]><x/>', False)])
def test_utf16_xml_is_checked_after_decoding(xml, allowed):
    stream = BytesIO()
    with ZipFile(stream, 'w') as archive:
        archive.writestr('xl/workbook.xml', xml.encode('utf-16'))
    if allowed:
        preflight(stream.getvalue(), '.xlsx', LIMITS)
    else:
        with pytest.raises(UploadRejected):
            preflight(stream.getvalue(), '.xlsx', LIMITS)


def test_multiple_and_oversized_uploads_rejected(app):
    client = app.test_client()
    _, headers = context(client)
    multiple = client.post('/api/upload', headers=headers, data={'file': [(BytesIO(b'a'), 'a.csv'), (BytesIO(b'b'), 'b.csv')]})
    assert multiple.status_code == 400
    app.config['MAX_CONTENT_LENGTH'] = 128
    assert upload(client, headers, b'x'*129).status_code == 413


def test_response_bound_does_not_leave_cached_private_data(app, make_csv, row):
    client = app.test_client()
    _, headers = context(client)
    app.config['RESPONSE_BYTES'] = 100
    assert upload(client, headers, make_csv([row]).read_bytes()).status_code == 413
    assert not app.extensions['csr']['cache'].entries
    assert not list(Path(app.config['TEMP_ROOT']).iterdir())


def test_csrf_origin_remote_and_host_guards(app):
    client = app.test_client()
    boot, headers = context(client)
    assert client.post('/api/demo', json={}).status_code == 403
    assert client.post('/api/demo', json={}, headers={**headers, 'Origin': 'http://other.test'}).status_code == 403
    assert client.post('/api/demo', json={}, headers={**headers, 'X-Tab-Key': 'wrong'}).status_code == 403
    assert client.get('/', environ_overrides={'REMOTE_ADDR': '203.0.113.1'}).status_code == 403
    assert client.get('/', headers={'Host': 'attacker.example'}).status_code == 400


def test_request_admission_is_bounded_and_recovers(app):
    gate = app.extensions['csr']['requests']
    for _ in range(4):
        assert gate.acquire(blocking=False)
    try:
        assert app.test_client().get('/api/bootstrap').status_code == 503
    finally:
        for _ in range(4):
            gate.release()
    assert app.test_client().get('/api/bootstrap').status_code == 200


def test_invalid_api_parameters_and_synthetic_filtering(app):
    client = app.test_client()
    _, headers = context(client)
    for data in [{'filters': {'status': ['invented']}}, {'filters': {'billing_start': 'wrong'}},
                 {'filters': {'CFA': ['X']}}, {'charts': {'transporter_top': 5}}]:
        result = client.post('/api/demo', json=data, headers=headers)
        assert result.status_code == 400
    result = client.post('/api/demo', json={'filters': {'status': ['Pending']}}, headers=headers)
    assert result.status_code == 200 and result.json['analysis']['mode'] == 'synthetic'
    assert result.json['analysis']['kpis']['delivered_mt']['value'] == '0'


def test_worker_deadline_busy_and_orphan_cleanup(tmp_path):
    processor = Processor(tmp_path, LIMITS, timeout=0.01)
    with pytest.raises(RuntimeError):
        processor.run(demo_csv(), 'demo.csv', DEMO_DATE)
    assert not list(tmp_path.iterdir())
    processor.gate.acquire()
    with pytest.raises(RuntimeError, match='busy'):
        processor.run(demo_csv(), 'demo.csv', DEMO_DATE)
    processor.gate.release()
    orphan = tmp_path/'job-orphan'
    orphan.mkdir()
    (orphan/'input.csv').write_text('private temporary input')
    import os
    os.utime(orphan, (0, 0))
    processor.sweep()
    assert not orphan.exists()
    with pytest.raises(ValueError, match='unsafe_cleanup_target'):
        processor._remove(tmp_path)
    assert tmp_path.exists()


def test_logs_do_not_echo_filename_or_parser_values(app, caplog):
    client = app.test_client()
    _, headers = context(client)
    with caplog.at_level(logging.DEBUG):
        result = upload(client, headers, b'bad\xffprivate-value', 'PRIVATE-NAME.csv')
        logging.getLogger('werkzeug').info('PRIVATE-NAME.csv private-value')
    assert result.status_code == 400
    assert 'PRIVATE-NAME' not in result.text and 'private-value' not in result.text
    assert 'PRIVATE-NAME' not in caplog.text and 'private-value' not in caplog.text


def test_internal_failure_is_sanitized_and_request_capacity_is_released(app, monkeypatch):
    client = app.test_client()
    _, headers = context(client)
    def failure(*args):
        raise OSError('PRIVATE-LOCAL-PATH')
    monkeypatch.setattr(app.extensions['csr']['processor'], 'run', failure)
    response = upload(client, headers, b'bad input')
    assert response.status_code == 500
    assert response.json == {'error': 'processing_failed'}
    assert 'PRIVATE' not in response.text
    assert client.get('/api/bootstrap').status_code == 200


def test_child_parser_warnings_never_expose_source_metadata(app, make_xlsx, row, capfd):
    import xml.etree.ElementTree as ET
    path = make_xlsx([row])
    output = BytesIO()
    namespace = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
    with ZipFile(path) as archive, ZipFile(output, 'w') as target:
        for name in archive.namelist():
            data = archive.read(name)
            if name == 'xl/workbook.xml':
                root = ET.fromstring(data)
                names = root.find(namespace+'definedNames')
                if names is None:
                    names = ET.SubElement(root, namespace+'definedNames')
                ET.SubElement(names, namespace+'definedName', name='_xlnm.Print_Area', localSheetId='0').text = 'PRIVATE_WARNING_MARKER'
                data = ET.tostring(root)
            target.writestr(name, data)
    client = app.test_client()
    _, headers = context(client)
    response = upload(client, headers, output.getvalue(), 'safe.xlsx')
    assert response.status_code == 200
    assert 'Workbook reader warnings require source-feature review.' in response.json['analysis']['source_warnings']
    assert 'PRIVATE_WARNING_MARKER' not in response.text
    captured = capfd.readouterr()
    assert 'PRIVATE_WARNING_MARKER' not in captured.err + captured.out


def test_synthetic_generator_reproducible_and_complete(app):
    assert demo_csv() == demo_csv()
    client = app.test_client()
    _, headers = context(client)
    assert client.post('/api/demo', json={}, headers=headers).status_code == 200
    result = app.extensions['csr']['demo'].analyze()
    assert len(result.kpis) == 12 and len(result.charts) == 7
    assert all(result.kpis[k].value > 0 for k in ('delivered_mt', 'pending_mt', 'in_transit_mt', 'delayed_delivery_records', 'on_time_delivery_records'))
    assert any(len(r['ship_to_party_codes']) > 1 for r in result.distributor_traceability)
    assert result.coverage['invalid_quantity_records'] and result.coverage['unidentified_distributor_records']


def test_real_client_lifecycle_module_with_node():
    completed = subprocess.run(['node', '--test', 'tests/web_session.test.mjs'], capture_output=True, text=True)
    assert completed.returncode == 0, completed.stdout + completed.stderr
