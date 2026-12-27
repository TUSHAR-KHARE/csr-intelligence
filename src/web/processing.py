"""Short-lived private spools and bounded child-process processing; no session persistence."""
from dataclasses import replace
import multiprocessing
from pathlib import Path
import pickle
import shutil
import tempfile
import threading
import time
import warnings

from ..ingestion import ingest_file
from ..ingestion import IngestionConfig
from ..validation import process_source
from ..analytics import AnalyticsEngine
from .uploads import filename, preflight
from .presentation import project_table
from .streams import LimitedStream


def load_engine(path, name, analysis_date, limits, encoding=None):
    preflight(path.read_bytes(), filename(name), limits, encoding)
    source = replace(ingest_file(path, IngestionConfig(csv_encoding=encoding)), filename=name)
    processed = process_source(source, analysis_date=analysis_date)
    engine = AnalyticsEngine(processed)
    # Web-only sidecar preserves the processed row fields without changing the
    # protected analytics class or deriving table measures independently.
    engine._web_table = project_table(processed, engine)
    return engine


def _worker(directory, name, analysis_date, limits, encoding):
    directory = Path(directory)
    try:
        with warnings.catch_warnings(record=True) as reader_warnings:
            warnings.simplefilter('always')
            engine = load_engine(directory / ('input' + filename(name)), name, analysis_date, limits, encoding)
        if reader_warnings:
            engine._source_warnings += ('Workbook reader warnings require source-feature review.',)
        # Publish only a complete, bounded trusted result, without a second
        # full serialized engine buffer in the worker.
        with LimitedStream((directory / 'result.tmp').open('wb'), limits['ENGINE_BYTES']) as output:
            pickle.dump(engine, output, protocol=pickle.HIGHEST_PROTOCOL)
        (directory / 'result.tmp').replace(directory / 'result')
    except Exception:
        # Never emit a traceback, parser message, filename or original value from this worker.
        pass  # A missing result is a sanitized failure; writing an error artifact is unnecessary.


class Processor:
    def __init__(self, root, limits, timeout=30):
        self.root = Path(root)
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.limits, self.timeout = limits, timeout
        self.gate = threading.BoundedSemaphore(1)
        self.active = set()
        self.lock = threading.Lock()
        self.sweep()

    def _remove(self, path):
        target, root = path.resolve(), self.root.resolve()
        if path.is_symlink() or target.parent != root or not path.name.startswith('job-'):
            raise ValueError('unsafe_cleanup_target')
        shutil.rmtree(target)

    def sweep(self):
        # Only server-generated orphan spool directories; never source/report directories.
        with self.lock:
            for p in self.root.glob('job-*'):
                if (p not in self.active and p.is_dir() and not p.is_symlink()
                        and p.resolve().parent == self.root.resolve()
                        and time.time() - p.stat().st_mtime > max(120, self.timeout * 2 + 60)):
                    self._remove(p)

    def run(self, payload, name, analysis_date, encoding=None):
        if not self.gate.acquire(blocking=False):
            raise RuntimeError('processing_busy')
        job = None
        process = None
        try:
            self.sweep()
            job = Path(tempfile.mkdtemp(prefix='job-', dir=self.root))
            with self.lock:
                self.active.add(job)
            with (job / ('input' + filename(name))).open('wb') as output:
                if isinstance(payload, (bytes, bytearray)):
                    if not payload or len(payload) > self.limits['UPLOAD_BYTES']:
                        raise ValueError('upload_size')
                    output.write(payload)
                else:
                    total = 0
                    while chunk := payload.read(64*1024):
                        total += len(chunk)
                        if total > self.limits['UPLOAD_BYTES']:
                            raise ValueError('upload_size')
                        output.write(chunk)
                    if not total:
                        raise ValueError('upload_size')
            process = multiprocessing.get_context('spawn').Process(
                target=_worker, args=(str(job), name, analysis_date, self.limits, encoding), daemon=True)
            process.start()
            process.join(self.timeout)
            if process.is_alive():
                process.terminate()
                process.join(3)
                if process.is_alive():
                    process.kill()
                    process.join()
                raise RuntimeError('processing_failed')
            result = job / 'result'
            if process.exitcode != 0 or not result.exists() or result.stat().st_size > self.limits['ENGINE_BYTES']:
                raise ValueError('invalid_file')
            # Trusted object produced by our child, never an uploaded pickle/archive member.
            size = result.stat().st_size
            with result.open('rb') as source:
                engine = pickle.load(source)
            # Trusted web-only transport metadata, like the existing table
            # sidecar. Preserve the engine return contract and avoid re-pickling
            # solely to rediscover the child's bounded serialized byte count.
            engine._web_serialized_bytes = size
            return engine
        finally:
            if process is not None:
                if process.is_alive():
                    process.terminate()
                    process.join()
                if process.pid is not None:
                    process.close()
            if job is not None:
                try:
                    self._remove(job)
                finally:
                    with self.lock:
                        self.active.discard(job)
                    self.gate.release()
            else:
                self.gate.release()
