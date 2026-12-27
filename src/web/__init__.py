"""Flask adapter; local-only by default, with an explicit public WSGI entry point."""
import atexit
from datetime import date, datetime, timedelta, timezone
from io import BytesIO
import json
import logging
from pathlib import Path
import secrets
import tempfile
import threading

from flask import Flask, Request, current_app, g, jsonify, render_template, request, send_file, abort
from itsdangerous import Signer, BadSignature
from werkzeug.exceptions import HTTPException, RequestEntityTooLarge

from ..analytics import Filters, ChartOptions
from ..analytics.filters import validate_filters
from .processing import Processor, load_engine
from .store import AnalysisCache
from .synthetic import demo_csv, DEMO_DATE
from .uploads import filename
from .presentation import TABLE_COLUMNS
from .streams import ByteBudget, LimitedStream
from .csv_encoding import detect_csv_encoding, EncodingChoiceRequired
from .billing_dates import parse_billing_date, validate_billing_range, BillingDateRejected
from ..analytics.models import KPI_LABELS
from ..analytics.filters import DIMENSIONS
from ..exports import build_export_context, ExportUnavailable, build_sample_report

ROOT = Path(__file__).resolve().parents[2]
LIMITS = {'UPLOAD_BYTES': 5*1024*1024, 'EXPANDED_BYTES': 20*1024*1024,
          'MAX_ROWS': 10000, 'MAX_COLUMNS': 64, 'MAX_CELLS': 250000, 'ENGINE_BYTES': 16*1024*1024}


def current_analysis_date():
    # India has a fixed UTC+05:30 offset; this also works on Windows without tzdata.
    return datetime.now(timezone(timedelta(hours=5, minutes=30))).date()


class UploadRequest(Request):
    def _get_file_stream(self, total_content_length, content_type, filename=None, content_length=None):
        settings = current_app.extensions['csr']
        stream = LimitedStream(tempfile.TemporaryFile(dir=current_app.config['TEMP_ROOT'], prefix='intake-'),
                               settings['upload_bytes'], settings['intake'], RequestEntityTooLarge)
        # Track even streams the multipart parser has not yet registered in
        # request.files when malformed/oversize input interrupts parsing.
        self.__dict__.setdefault('_intake_streams', []).append(stream)
        return stream

    def close(self):
        failure = None
        try:
            super().close()
        except Exception as exc:
            failure = exc
        for stream in self.__dict__.get('_intake_streams', ()):
            try:
                stream.close()
            except Exception as exc:
                if failure is None:
                    failure = exc
        if failure is not None:
            raise failure


class SafeAccessLog(logging.Filter):
    def filter(self, record):
        record.msg, record.args, record.exc_info, record.stack_info = 'Local HTTP request completed', (), None, None
        return True


def parameters(data):
    if not isinstance(data, dict) or set(data) - {'analysis_date', 'filters', 'charts', 'handle', 'encoding'}:
        raise ValueError('invalid_parameters')
    f = data.get('filters', {})
    c = data.get('charts', {})
    if not isinstance(f, dict) or not isinstance(c, dict):
        raise ValueError('invalid_parameters')
    normalized = dict(f)
    for key, value in list(normalized.items()):
        if key in {'billing_start', 'billing_end'}:
            normalized[key] = parse_billing_date(value)
        elif value is not None:
            if not isinstance(value, list) or len(value) > 1000:
                raise ValueError('invalid_parameters')
            normalized[key] = tuple(value)
    filters = Filters(**normalized)
    validate_filters(filters)
    charts = ChartOptions(**c)
    charts.validate()
    return filters, charts


def create_app(config=None):
    # A spawned parsing worker imports this package but never creates an app.
    # Keep plotting/report dependencies out of that worker's import graph.
    from ..exports.excel import build_excel_report, MIME as EXCEL_MIME
    from ..exports.pdf import build_pdf_report
    from ..exports.png import build_png_report
    app = Flask(__name__)
    app.request_class = UploadRequest
    # Multipart parser buffers need room beyond a 64 KiB chunk, independently of file size.
    app.config.update(MAX_CONTENT_LENGTH=6*1024*1024, MAX_FORM_MEMORY_SIZE=256*1024, MAX_FORM_PARTS=4,
                      TRUSTED_HOSTS=['localhost', '127.0.0.1', '[::1]'],
                      TEMP_ROOT=str(ROOT/'data/processed/web-temp'), WORKER_TIMEOUT=30,
                      CACHE_ENTRIES=4, CACHE_BYTES=32*1024*1024, CACHE_RESIDENCY=300,
                      RESPONSE_BYTES=24*1024*1024, MAINTENANCE=True)
    if config:
        app.config.update(config)
    app.config['DEBUG'] = False
    limits = {**LIMITS, **app.config.get('UPLOAD_LIMITS', {})}
    cache = AnalysisCache(app.config['CACHE_ENTRIES'], app.config['CACHE_BYTES'], app.config['CACHE_RESIDENCY'])
    processor = Processor(app.config['TEMP_ROOT'], limits, app.config['WORKER_TIMEOUT'])
    signer = Signer(secrets.token_bytes(32))  # No timestamp, max_age, or inactivity policy.
    demo_lock = threading.Lock()
    stopped = threading.Event()
    requests = threading.BoundedSemaphore(4)

    def maintenance():
        while not stopped.wait(15):
            try:
                cache.sweep()
                processor.sweep()
            except OSError:
                pass  # Retry cleanup; never log private paths or delete pinned live work.

    thread = threading.Thread(target=maintenance, name='csr-cleanup', daemon=True)
    if app.config['MAINTENANCE']:
        thread.start()

    def close():
        stopped.set()
        if thread.is_alive():
            thread.join(2)
        with cache.lock:
            cache.entries.clear()
        processor.sweep()

    atexit.register(close)
    app.extensions['csr'] = {'cache': cache, 'processor': processor, 'close': close, 'demo': None, 'requests': requests}
    app.extensions['csr'].update(intake=ByteBudget(4*app.config['MAX_CONTENT_LENGTH']), upload_bytes=limits['UPLOAD_BYTES'])
    logger = logging.getLogger('werkzeug')
    if not any(isinstance(f, SafeAccessLog) for f in logger.filters):
        logger.addFilter(SafeAccessLog())

    def bootstrap():
        tab = secrets.token_urlsafe(32)
        return {'tab': tab, 'csrf': signer.sign(tab.encode()).decode(), 'analysis_date': current_analysis_date().isoformat(),
                'upload_bytes': limits['UPLOAD_BYTES'], 'mode': 'welcome',
                'capabilities': {'kpis': len(KPI_LABELS), 'charts': 7, 'filters': len(DIMENSIONS)}}

    def get_demo():
        # Only explicit demo requests prepare sample analytics; fresh visits carry no dataset.
        with demo_lock:
            if app.extensions['csr']['demo'] is None:
                with tempfile.TemporaryDirectory(prefix='csr-demo-') as demo_dir:
                    path = Path(demo_dir)/'demo.csv'
                    path.write_bytes(demo_csv())
                    app.extensions['csr']['demo'] = load_engine(path, 'synthetic-demo.csv', DEMO_DATE, limits)
            return app.extensions['csr']['demo']

    def view(engine, filters, charts, mode):
        bounds = validate_billing_range(engine, filters)
        result = engine.analyze(filters, charts)
        dto = result.to_dict()
        # Period belongs to the filtered population, including invalid-quantity rows with valid dates.
        ids = set(result.record_ids)
        dates = [r.billing_date for r in engine._rows if r.record_id in ids and r.billing_date is not None]
        dto['reporting_period'] = {'basis': 'filtered_billing_dates',
                                   'start': min(dates).isoformat() if dates else None,
                                   'end': max(dates).isoformat() if dates else None}
        dto['mode'] = mode
        dto['billing_date_bounds'] = bounds
        dto['table'] = {'columns': TABLE_COLUMNS,
                        'rows': [engine._web_table[key] for key in result.record_ids]}
        return dto

    def response(data, status=200):
        encoded = json.dumps(data, allow_nan=False)
        if len(encoded.encode()) > app.config['RESPONSE_BYTES']:
            return jsonify(error='result_size'), 413
        return app.response_class(encoded, status=status, mimetype='application/json')

    def resolve_export_context(tab, selection, *, generated_at=None):
        # Internal foundation only: future POST routes must first pass the same
        # local/Origin/CSRF guard as analysis. No analytical export route exists yet.
        if selection is None:
            raise ExportUnavailable('no_active_dataset', 400)
        expected = {'mode', 'handle', 'source_sha256', 'analysis_date', 'filters', 'charts'}
        if not isinstance(selection, dict) or set(selection) != expected or not isinstance(tab, str) or not tab:
            raise ExportUnavailable('invalid_export_context', 400)
        mode, handle = selection['mode'], selection['handle']
        if mode == 'uploaded':
            if not isinstance(handle, str) or not handle or len(handle) > 128:
                raise ExportUnavailable('invalid_export_context', 400)
            entry = cache.get(tab, handle)
            if entry is None:
                # Wrong-tab and reclaimed handles are deliberately indistinguishable.
                raise ExportUnavailable('rebuild_required')
            engine = entry.engine # Request-scoped reference survives concurrent eviction.
        elif mode == 'synthetic' and handle is None:
            engine = get_demo()
        else:
            raise ExportUnavailable('invalid_export_context', 400)
        filters, charts = parameters({'filters': selection['filters'], 'charts': selection['charts']})
        selected = view(engine, filters, charts, mode)
        source = selected['source_metadata']
        if source['sha256'] != selection['source_sha256'] or source['analysis_date'] != selection['analysis_date']:
            raise ExportUnavailable('analysis_changed')
        return build_export_context(selected, generated_at=generated_at)

    app.extensions['csr']['export_context'] = resolve_export_context

    @app.before_request
    def guard():
        public_origin = app.config.get('PUBLIC_ORIGIN')
        if not public_origin and request.remote_addr not in {'127.0.0.1', '::1'}:
            return jsonify(error='local_only'), 403
        if request.method == 'POST':
            if request.headers.get('Origin') != (public_origin or request.host_url.rstrip('/')):
                return jsonify(error='origin_rejected'), 403
            tab, token = request.headers.get('X-Tab-Key', ''), request.headers.get('X-CSRF-Token', '')
            try:
                signed = signer.unsign(token).decode()
                if len(tab) > 128 or not tab or not secrets.compare_digest(tab, signed):
                    raise BadSignature('invalid')
            except (BadSignature, UnicodeError):
                return jsonify(error='security_context_reset'), 403
        if not requests.acquire(blocking=False):
            return jsonify(error='processing_unavailable'), 503
        g.request_slot = True

    @app.teardown_request
    def release_request(error=None):
        if getattr(g, 'request_slot', False):
            g.request_slot = False
            requests.release()

    @app.after_request
    def headers(res):
        res.headers.update({'Cache-Control': 'no-store', 'Pragma': 'no-cache', 'Expires': '0',
                            'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'no-referrer',
                            'Content-Security-Policy': "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"})
        return res

    @app.get('/')
    def index():
        return render_template('foundation.html', bootstrap=bootstrap())

    @app.get('/api/bootstrap')
    def start():
        return response(bootstrap())  # No dataset or previous-report lookup on a fresh visit.

    @app.get('/downloads/sample.<format_name>')
    def sample_report(format_name):
        if format_name not in {'csv', 'xlsx'}:
            abort(404)
        payload, name, content_type = build_sample_report(format_name, demo_csv())
        return send_file(BytesIO(payload), mimetype=content_type, download_name=name,
                         as_attachment=True, etag=False, conditional=False, max_age=0)

    @app.post('/api/upload')
    def upload():
        files = list(request.files.items(multi=True))
        if len(files) != 1 or files[0][0] != 'file' or set(request.form) - {'parameters'}:
            return jsonify(error='one_file_required'), 400
        file = files[0][1]
        suffix = filename(file.filename)
        raw = request.form.get('parameters', '{}')
        data = json.loads(raw, parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
        filters, charts = parameters(data)
        # New UI uploads use today's India cutoff; live-tab rebuilds pin the first cutoff.
        analysis_date = date.fromisoformat(data['analysis_date']) if data.get('analysis_date') else current_analysis_date()
        encoding = data.get('encoding')
        if encoding is not None and not isinstance(encoding, str):
            raise ValueError('invalid_encoding')
        if not file.stream.size:
            return jsonify(error='upload_size'), 413
        if suffix == '.csv':
            # Encoding detection still uses the unchanged conservative decoder.
            payload = file.read(limits['UPLOAD_BYTES'] + 1)
            encoding = detect_csv_encoding(payload, encoding)
            del payload
            file.seek(0)
        else:
            encoding = None
        engine = processor.run(file.stream, file.filename, analysis_date, encoding)
        dto = view(engine, filters, charts, 'uploaded')
        size = engine._web_serialized_bytes
        # Mint the server capability before serialization, but do not register
        # it or replace the prior dataset until the one final response fits.
        handle = secrets.token_urlsafe(32)
        final = response({'analysis': dto, 'handle': handle})
        if isinstance(final, tuple):
            return final
        cache.put(request.headers['X-Tab-Key'], engine, size, handle=handle)
        return final

    @app.post('/api/export/excel')
    def export_excel():
        context = resolve_export_context(request.headers['X-Tab-Key'], request.get_json())
        payload, name = build_excel_report(context)
        if len(payload) > app.config['RESPONSE_BYTES']:
            return jsonify(error='result_size'), 413
        return send_file(BytesIO(payload), mimetype=EXCEL_MIME, download_name=name,
                         as_attachment=True, etag=False, conditional=False, max_age=0)

    @app.post('/api/export/pdf')
    def export_pdf():
        context = resolve_export_context(request.headers['X-Tab-Key'], request.get_json())
        payload, name = build_pdf_report(context)
        if len(payload) > app.config['RESPONSE_BYTES']:
            return jsonify(error='result_size'), 413
        return send_file(BytesIO(payload), mimetype='application/pdf', download_name=name,
                         as_attachment=True, etag=False, conditional=False, max_age=0)

    @app.post('/api/export/png')
    def export_png():
        context = resolve_export_context(request.headers['X-Tab-Key'], request.get_json())
        payload, name = build_png_report(context)
        if len(payload) > app.config['RESPONSE_BYTES']:
            return jsonify(error='result_size'), 413
        return send_file(BytesIO(payload), mimetype='image/png', download_name=name,
                         as_attachment=True, etag=False, conditional=False, max_age=0)

    @app.post('/api/analyze')
    def analyze():
        data = request.get_json()
        filters, charts = parameters(data)
        handle = data.get('handle')
        if not isinstance(handle, str) or len(handle) > 128:
            raise ValueError('invalid_handle')
        entry = cache.get(request.headers['X-Tab-Key'], handle)
        if entry is None:
            return jsonify(error='rebuild_required'), 409
        return response({'handle': handle, 'analysis': view(entry.engine, filters, charts, 'uploaded')})

    @app.post('/api/demo')
    def analyze_demo():
        filters, charts = parameters(request.get_json())
        return response({'analysis': view(get_demo(), filters, charts, 'synthetic')})

    @app.post('/api/clear')
    def clear():
        data = request.get_json()
        if not isinstance(data, dict) or set(data) != {'handle'} or not isinstance(data['handle'], str):
            raise ValueError('invalid_handle')
        cache.remove(request.headers['X-Tab-Key'], data['handle'])
        return '', 204

    @app.errorhandler(Exception)
    def safe_error(error):
        if isinstance(error, ExportUnavailable):
            return jsonify(error=error.code), error.status
        if isinstance(error, BillingDateRejected):
            return jsonify(error='billing_date_range'), 400
        if isinstance(error, EncodingChoiceRequired):
            return jsonify(error='csv_encoding_required'), 422
        if isinstance(error, HTTPException):
            return jsonify(error='upload_size' if error.code == 413 else 'request_rejected'), error.code
        if isinstance(error, RuntimeError):
            return jsonify(error='processing_unavailable'), 503
        if isinstance(error, (ValueError, TypeError, KeyError)):
            return jsonify(error='invalid_file_or_parameters'), 400
        return jsonify(error='processing_failed'), 500

    return app
