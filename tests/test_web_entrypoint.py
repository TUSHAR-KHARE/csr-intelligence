"""Real HTTP/spawn regression for the supported local launcher; synthetic only."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import pytest

ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def live_app():
    with socket.socket() as socket_:
        socket_.bind(('127.0.0.1', 0))
        port = socket_.getsockname()[1]
    origin = f'http://127.0.0.1:{port}'
    process = subprocess.Popen([sys.executable, '-m', 'src.web', '--port', str(port)], cwd=ROOT,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
    try:
        deadline = time.monotonic()+45
        while True:
            if process.poll() is not None:
                pytest.fail('Local launcher exited before bootstrap')
            try:
                with urlopen(origin+'/api/bootstrap', timeout=1):
                    break
            except (URLError, TimeoutError):
                if time.monotonic()>deadline:
                    pytest.fail('Local launcher did not start on the selected port')
                time.sleep(.1)
        yield origin
    finally:
        process.terminate()
        try:
            process.wait(5)
        except subprocess.TimeoutExpired:
            process.kill(); process.wait(5)


def request(origin, path, boot=None, payload=None, name=None, raw=None):
    headers = {}
    if boot:
        headers = {'Origin':origin, 'X-Tab-Key':boot['tab'], 'X-CSRF-Token':boot['csrf']}
    if name:
        boundary = 'CSR-SYNTHETIC-ENTRYPOINT-TEST'
        body = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode()+raw+
            f'\r\n--{boundary}\r\nContent-Disposition: form-data; name="parameters"\r\n\r\n{{}}\r\n--{boundary}--\r\n'.encode())
        headers['Content-Type'] = 'multipart/form-data; boundary='+boundary
    else:
        body = json.dumps(payload).encode() if payload is not None else None
        if body is not None:
            headers['Content-Type'] = 'application/json'
    try:
        response = urlopen(Request(origin+path, data=body, headers=headers), timeout=60)
    except HTTPError as error:
        response = error
    with response:
        data = response.read()
        return response.status, data, response.headers


def test_cli_module_is_safe_when_imported_by_spawn():
    result = subprocess.run([sys.executable, '-c',
        "import runpy; runpy.run_module('src.web',run_name='__mp_main__')"], cwd=ROOT,
        capture_output=True, timeout=30)
    assert result.returncode == 0 and b'Serving Flask' not in result.stdout


def test_real_launcher_uploads_from_welcome_demo_and_replacements():
    with live_app() as origin:
        _, data, _ = request(origin, '/api/bootstrap')
        boot = json.loads(data)
        assert boot['mode'] == 'welcome'
        status, data, _ = request(origin, '/api/demo', boot, {})
        assert status == 200
        canonical = json.loads(data)['analysis']
        from tests.test_exports import selection
        for demo_first in (False, True):
            _, raw_boot, _ = request(origin, '/api/bootstrap')
            tab = json.loads(raw_boot)
            if demo_first:
                assert request(origin, '/api/demo', tab, {})[0] == 200
            for suffix in ('csv', 'xlsx'):
                status, fixture, _ = request(origin, '/downloads/sample.'+suffix)
                assert status == 200
                status, uploaded, _ = request(origin, '/api/upload', tab, name='synthetic.'+suffix, raw=fixture)
                assert status == 200, uploaded
                accepted = json.loads(uploaded)
                for key in ('kpis', 'charts', 'coverage'):
                    assert accepted['analysis'][key] == canonical[key]
            # Invalid replacement must leave the accepted source and cache usable.
            assert request(origin, '/api/upload', tab, name='invalid.csv', raw=b'invalid')[0] == 400
            current = selection(accepted['analysis'], accepted['handle'])
            status, after, _ = request(origin, '/api/analyze', tab, {'handle':accepted['handle']})
            assert status == 200 and json.loads(after)['analysis'] == accepted['analysis']
            for kind, signature in (('excel', b'PK'), ('pdf', b'%PDF')):
                status, report, headers = request(origin, '/api/export/'+kind, tab, current)
                assert status == 200 and report.startswith(signature) and headers['Cache-Control'] == 'no-store'
