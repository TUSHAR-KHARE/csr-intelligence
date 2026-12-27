"""P1 resource limits and transactional behavior, synthetic material only."""
from io import BytesIO
from concurrent.futures import ThreadPoolExecutor
import json
import subprocess
import sys
import threading

import pytest

from src.web import create_app, LIMITS, UploadRequest
from src.web.processing import Processor
from src.web.streams import ByteBudget, LimitedStream
from src.web.store import AnalysisCache
from src.web.synthetic import demo_csv, DEMO_DATE
from tests.test_web import context, upload


def test_parser_import_does_not_load_export_renderers():
    code = "import src.web.processing,sys;assert 'matplotlib' not in sys.modules;assert 'reportlab' not in sys.modules"
    subprocess.run([sys.executable, '-c', code], check=True, timeout=30)


def test_stream_cap_rewrites_account_once_and_close_releases():
    budget = ByteBudget(10)
    stream = LimitedStream(BytesIO(), 8, budget)
    stream.write(b'12345678')
    stream.seek(0)
    stream.write(b'abc')
    assert budget.used == 8 and stream.size == 8
    stream.seek(0, 2)
    with pytest.raises(ValueError, match='stream_size'):
        stream.write(b'x')
    assert budget.used == 8
    stream.close(); stream.close()
    assert budget.used == 0 and budget.peak == 8


def test_shared_stream_budget_and_failed_reservation():
    budget = ByteBudget(10)
    a, b = LimitedStream(BytesIO(), 10, budget), LimitedStream(BytesIO(), 10, budget)
    a.write(b'123456')
    with pytest.raises(RuntimeError, match='intake_busy'):
        b.write(b'12345')
    assert b.size == 0 and budget.used == 6
    a.close(); b.write(b'12345'); b.close()
    assert budget.used == 0


def test_concurrent_stream_reservations_never_exceed_shared_budget():
    budget = ByteBudget(20)
    barrier = threading.Barrier(5)
    def write():
        stream = LimitedStream(BytesIO(), 5, budget)
        accepted = False
        try:
            try:
                stream.write(b'12345')
                accepted = True
            except RuntimeError as exc:
                assert str(exc) == 'intake_busy'
            barrier.wait(timeout=10)
            assert budget.used <= 20
            return accepted
        finally:
            stream.close()
    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(lambda _: write(), range(5)))
    assert sum(results) == 4 and budget.peak == 20 and budget.used == 0


def test_partial_write_stays_accounted_until_cleanup():
    class Partial(BytesIO):
        def write(self, data):
            return super().write(data[:2])
    budget = ByteBudget(10)
    stream = LimitedStream(Partial(), 10, budget)
    with pytest.raises(OSError):
        stream.write(b'123456')
    assert budget.used == 6
    stream.close()
    assert budget.used == 0


def test_failed_close_releases_accounting():
    class BadClose(BytesIO):
        def close(self):
            super().close()
            raise OSError('synthetic failure')
    budget = ByteBudget(10)
    stream = LimitedStream(BadClose(), 10, budget)
    stream.write(b'abc')
    with pytest.raises(OSError):
        stream.close()
    assert budget.used == 0


def test_request_cleanup_continues_after_one_stream_close_fails():
    class BadClose(BytesIO):
        def close(self):
            super().close()
            raise OSError('synthetic failure')
    budget = ByteBudget(20)
    streams = [LimitedStream(raw, 10, budget) for raw in (BadClose(), BytesIO())]
    for stream in streams:
        stream.write(b'abc')
    request = UploadRequest.from_values()
    request.__dict__['_intake_streams'] = streams
    with pytest.raises(OSError, match='synthetic failure'):
        request.close()
    assert budget.used == 0 and all(stream.raw.closed for stream in streams)


@pytest.fixture
def app(tmp_path):
    app = create_app({'TESTING': True, 'MAINTENANCE': False, 'TEMP_ROOT': str(tmp_path/'spool')})
    yield app
    app.extensions['csr']['close']()


def test_intake_file_limit_cleanup(app):
    app.extensions['csr']['upload_bytes'] = 16
    client = app.test_client(); _, headers = context(client)
    response = upload(client, headers, b'x'*17)
    assert response.status_code == 413
    assert app.extensions['csr']['intake'].used == 0
    assert not list(app.extensions['csr']['processor'].root.iterdir())


def test_unregistered_multipart_stream_cleanup(app):
    client = app.test_client(); _, headers = context(client)
    raw = b'--SYN\r\nContent-Disposition: form-data; name="file"; filename="sample.csv"\r\n\r\nsynthetic incomplete body'
    response = client.post('/api/upload', headers={**headers, 'Content-Type':'multipart/form-data; boundary=SYN'}, data=raw)
    assert response.status_code == 400
    assert app.extensions['csr']['intake'].used == 0
    assert not list(app.extensions['csr']['processor'].root.iterdir())


def test_oversize_response_preserves_previous_cache_slot(app):
    client = app.test_client(); boot, headers = context(client)
    first = upload(client, headers, demo_csv())
    assert first.status_code == 200
    handle = first.json['handle']
    old = app.extensions['csr']['cache'].get(boot['tab'], handle)
    app.config['RESPONSE_BYTES'] = 128
    rejected = upload(client, headers, demo_csv())
    assert rejected.status_code == 413
    assert app.extensions['csr']['cache'].get(boot['tab'], handle) is old
    assert app.extensions['csr']['intake'].used == 0
    assert not list(app.extensions['csr']['processor'].root.iterdir())


def test_prepared_capability_collision_does_not_remove_owner_data():
    cache = AnalysisCache()
    key = 'A'*43
    cache.put('owner', object(), 5, handle=key)
    old = cache.get('owner', key)
    with pytest.raises(ValueError):
        cache.put('other', object(), 5, handle=key)
    assert cache.get('owner', key) is old and cache.get('other', key) is None
    with pytest.raises(ValueError):
        cache.put('owner', object(), 5, handle='../untrusted')
    assert cache.get('owner', key) is old


def test_result_limit_has_no_published_partial_pickle(tmp_path):
    processor = Processor(tmp_path, {**LIMITS, 'ENGINE_BYTES': 16})
    with pytest.raises(ValueError, match='invalid_file'):
        processor.run(BytesIO(demo_csv()), 'synthetic.csv', DEMO_DATE)
    assert not list(tmp_path.iterdir())


def test_cancellation_during_stream_copy_removes_job_and_releases_parser(tmp_path):
    class Cancelled(BytesIO):
        def read(self, size=-1):
            if self.tell():
                raise KeyboardInterrupt()
            return super().read(size)
    processor = Processor(tmp_path, LIMITS)
    with pytest.raises(KeyboardInterrupt):
        processor.run(Cancelled(demo_csv()), 'synthetic.csv', DEMO_DATE)
    assert not list(tmp_path.iterdir()) and not processor.active
    assert processor.gate.acquire(blocking=False)
    processor.gate.release()
