"""Synthetic-only deployment boundary, isolation and affected workflow checks."""
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
from pathlib import Path
import runpy

import openpyxl
from PIL import Image
import pytest

import src.web
from src.web.synthetic import DEMO_DATE, demo_csv
from tests.test_exports import selection

ROOT = Path(__file__).resolve().parents[1]
HOST = 'csr-intelligence.onrender.com'
ORIGIN = 'https://' + HOST
PROXY = {'REMOTE_ADDR': '10.20.30.40'}


@pytest.fixture
def entrypoint(monkeypatch, tmp_path):
    factory = src.web.create_app
    opened = []

    def create(config):
        app = factory({'TESTING': True, 'MAINTENANCE': False,
                       'TEMP_ROOT': str(tmp_path/'spools'), 'DEBUG': True, **config})
        opened.append(app)
        return app

    monkeypatch.setattr(src.web, 'create_app', create)
    monkeypatch.setenv('CSR_PUBLIC_MODE', '1')
    monkeypatch.setenv('RENDER_EXTERNAL_HOSTNAME', HOST)
    yield lambda: runpy.run_path(str(ROOT/'render_wsgi.py'))['app']
    for app in opened:
        app.extensions['csr']['close']()


@pytest.fixture
def public_app(entrypoint):
    return entrypoint()


def get(client, path, **kwargs):
    # Render terminates TLS; Gunicorn receives HTTP with the actual public Host.
    return client.get(path, base_url='http://' + HOST, environ_overrides=PROXY, **kwargs)


def post(client, path, headers, **kwargs):
    return client.post(path, base_url='http://' + HOST, environ_overrides=PROXY,
                       headers=headers, **kwargs)


def context(client):
    boot = get(client, '/api/bootstrap').json
    return {'Origin': ORIGIN, 'X-Tab-Key': boot['tab'], 'X-CSRF-Token': boot['csrf']}


@pytest.mark.parametrize('enabled', [None, '', '0', 'true'])
def test_public_mode_requires_exact_environment_opt_in(entrypoint, monkeypatch, enabled):
    if enabled is None:
        monkeypatch.delenv('CSR_PUBLIC_MODE')
    else:
        monkeypatch.setenv('CSR_PUBLIC_MODE', enabled)
    with pytest.raises(RuntimeError, match='explicit CSR_PUBLIC_MODE=1'):
        entrypoint()


@pytest.mark.parametrize('host', ['', '*', '.onrender.com', 'localhost',
                                 'https://' + HOST, HOST + ':443', HOST + '/',
                                 HOST + '.evil.example', 'a\n.onrender.com',
                                 '-a.onrender.com', 'a'*64 + '.onrender.com'])
def test_invalid_host_fails_before_app_creation(entrypoint, monkeypatch, host):
    monkeypatch.setenv('RENDER_EXTERNAL_HOSTNAME', host)
    with pytest.raises(RuntimeError, match='exact Render-managed public hostname'):
        entrypoint()


def test_public_startup_assets_and_security_headers(public_app):
    assert public_app.debug is False
    assert public_app.config['TRUSTED_HOSTS'] == [HOST]
    assert public_app.config['PUBLIC_ORIGIN'] == ORIGIN
    assert public_app.config['WORKER_TIMEOUT'] == 30
    client = public_app.test_client()
    for path in ('/', '/api/bootstrap', '/static/dashboard.css',
                 '/static/CSR-Intelligence-logo.png', '/static/CSR-Intelligence-favicon.ico'):
        response = get(client, path)
        assert response.status_code == 200
        assert response.headers['Cache-Control'] == 'no-store'
        assert response.headers['X-Content-Type-Options'] == 'nosniff'
        assert 'Set-Cookie' not in response.headers
    assert get(client, '/api/bootstrap').json['mode'] == 'welcome'
    assert public_app.extensions['csr']['demo'] is None


@pytest.mark.parametrize('host', ['localhost', 'evil.example', 'other.onrender.com'])
def test_other_hosts_rejected_despite_forwarded_headers(public_app, host):
    response = public_app.test_client().get('/', base_url='http://' + host,
        environ_overrides=PROXY, headers={'X-Forwarded-Host': HOST, 'X-Forwarded-Proto': 'https'})
    assert response.status_code == 400


@pytest.mark.parametrize('origin', [None, 'null', 'http://' + HOST, 'https://evil.example',
                                   'https://other.onrender.com'])
def test_fixed_origin_required_over_internal_http(public_app, origin):
    client = public_app.test_client()
    headers = context(client)
    headers.update({'X-Forwarded-Host': HOST, 'X-Forwarded-Proto': 'https'})
    if origin is None:
        headers.pop('Origin')
    else:
        headers['Origin'] = origin
    response = post(client, '/api/demo', headers, json={})
    assert response.status_code == 403 and response.json['error'] == 'origin_rejected'


@pytest.mark.parametrize('change', ['missing', 'wrong_tab', 'tampered'])
def test_signed_tab_and_csrf_required(public_app, change):
    client = public_app.test_client()
    headers = context(client)
    if change == 'missing':
        headers.pop('X-CSRF-Token')
    elif change == 'wrong_tab':
        headers['X-Tab-Key'] = context(client)['X-Tab-Key']
    else:
        headers['X-CSRF-Token'] += 'x'
    response = post(client, '/api/demo', headers, json={})
    assert response.status_code == 403 and response.json['error'] == 'security_context_reset'


def test_default_local_factory_stays_local_with_public_environment(monkeypatch, tmp_path):
    monkeypatch.setenv('CSR_PUBLIC_MODE', '1')
    monkeypatch.setenv('RENDER_EXTERNAL_HOSTNAME', HOST)
    app = src.web.create_app({'TESTING': True, 'MAINTENANCE': False,
                              'TEMP_ROOT': str(tmp_path/'local')})
    try:
        client = app.test_client()
        assert client.get('/').status_code == 200
        assert client.get('/', base_url=ORIGIN).status_code == 400
        response = client.get('/', environ_overrides=PROXY, headers={
            'X-Forwarded-For': '127.0.0.1', 'X-Forwarded-Host': 'localhost',
            'X-Forwarded-Proto': 'http'})
        assert response.status_code == 403 and response.json['error'] == 'local_only'
    finally:
        app.extensions['csr']['close']()


def test_gunicorn_does_not_trust_forwarding_headers():
    settings = runpy.run_path(str(ROOT/'gunicorn.conf.py'))
    assert settings['forwarded_allow_ips'] == ''
    # Gunicorn accepts comma-separated strings here, not Python lists.
    assert settings['forwarder_headers'] == ''


@pytest.mark.parametrize('extension', ['csv', 'xlsx'])
def test_public_samples_upload_replacement_filters_and_isolation(public_app, extension):
    client = public_app.test_client()
    headers = context(client)
    sample = get(client, '/downloads/sample.' + extension)
    assert sample.status_code == 200 and f'CSR_Sample_Report.{extension}' in sample.headers['Content-Disposition']
    assert public_app.extensions['csr']['demo'] is None
    assert not public_app.extensions['csr']['cache'].entries
    demo = post(client, '/api/demo', headers, json={}).json['analysis']

    def upload(payload):
        return post(client, '/api/upload', headers, data={
            'file': (BytesIO(payload), 'synthetic.' + extension),
            'parameters': json.dumps({'analysis_date': DEMO_DATE.isoformat()})})

    response = upload(sample.data)
    assert response.status_code == 200
    data = response.json
    assert data['analysis']['kpis'] == demo['kpis']
    assert data['analysis']['charts'] == demo['charts']
    assert len(data['analysis']['kpis']) == 12 and len(data['analysis']['charts']) == 7
    handle = data['handle']
    other = context(client)
    assert post(client, '/api/analyze', other, json={'handle': handle}).status_code == 409
    selected = selection(data['analysis'], handle)
    for format_name in ('pdf', 'excel', 'png'):
        assert post(client, '/api/export/' + format_name, other, json=selected).status_code == 409
    assert upload(b'invalid input').status_code == 400
    assert post(client, '/api/analyze', headers, json={'handle': handle}).json['analysis']['kpis'] == demo['kpis']
    filtered = post(client, '/api/analyze', headers, json={'handle': handle, 'filters': {'status': ['Pending']}})
    assert filtered.status_code == 200
    demo_filtered = post(client, '/api/demo', headers, json={'filters': {'status': ['Pending']}})
    assert filtered.json['analysis']['charts'] == demo_filtered.json['analysis']['charts']
    assert upload(sample.data).status_code == 200
    assert post(client, '/api/analyze', headers, json={'handle': handle}).status_code == 409
    assert not list(Path(public_app.config['TEMP_ROOT']).iterdir())


def test_public_all_exports_keep_the_same_selection_and_formats(public_app):
    client = public_app.test_client()
    headers = context(client)
    initial = post(client, '/api/demo', headers, json={'filters': {'status': ['Pending']}}).json['analysis']
    selected = selection(initial, None)
    for format_name, suffix, mime in (
        ('pdf', '.pdf', 'application/pdf'),
        ('excel', '.xlsx', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'),
        ('png', '.png', 'image/png'),
    ):
        response = post(client, '/api/export/' + format_name, headers, json=selected)
        assert response.status_code == 200 and response.mimetype == mime
        assert suffix in response.headers['Content-Disposition']
        stream = BytesIO(response.data)
        if format_name == 'pdf':
            from pypdf import PdfReader
            assert len(PdfReader(stream).pages) > 0
        elif format_name == 'excel':
            workbook = openpyxl.load_workbook(stream)
            assert workbook.sheetnames == ['Summary', 'Chart Analysis', 'Records', 'Report Info']
            assert sum(len(sheet._charts) for sheet in workbook) == 7
            workbook.close()
        else:
            with Image.open(stream) as image:
                assert image.width == 3200
                image.verify()
    assert post(client, '/api/demo', headers, json={'filters': {'status': ['Pending']}}).json['analysis'] == initial
    assert not list(Path(public_app.config['TEMP_ROOT']).iterdir())


def test_two_http_threads_share_owner_checked_cache(public_app):
    clients = [public_app.test_client(), public_app.test_client()]
    headers = [context(client) for client in clients]
    handles = []
    for client, owner_headers in zip(clients, headers):
        response = post(client, '/api/upload', owner_headers, data={
            'file': (BytesIO(demo_csv()), 'synthetic.csv'),
            'parameters': json.dumps({'analysis_date': DEMO_DATE.isoformat()})})
        assert response.status_code == 200
        handles.append(response.json['handle'])

    def analyze(index):
        client = clients[index]
        mine = post(client, '/api/analyze', headers[index], json={'handle': handles[index]})
        other = post(client, '/api/analyze', headers[index], json={'handle': handles[1-index]})
        return mine.status_code, other.status_code, mine.json['analysis']['kpis']

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(analyze, (0, 1)))
    assert all(result[:2] == (200, 409) for result in results)
    assert results[0][2] == results[1][2]
    processor = public_app.extensions['csr']['processor']
    assert processor.gate.acquire(blocking=False)
    try:
        assert not processor.gate.acquire(blocking=False)
    finally:
        processor.gate.release()
