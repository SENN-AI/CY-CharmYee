from __future__ import annotations

from contextlib import contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import threading
import unittest

from support import SKILL_ROOT


def checksum(data):
    return hashlib.sha256(data).hexdigest()


@contextmanager
def server(routes, requests):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            requests.append((self.path, self.headers.get('Range')))
            body = routes.get(self.path)
            if body is None:
                self.send_error(503)
                return
            if callable(body):
                body(self)
                return
            offset = int(self.headers.get('Range', 'bytes=0-')[6:-1])
            self.send_response(206 if offset else 200)
            if offset:
                self.send_header('Content-Range', f'bytes {offset}-{len(body) - 1}/{len(body)}')
            self.send_header('Content-Length', str(len(body) - offset))
            self.end_headers()
            try:
                self.wfile.write(body[offset:])
            except (BrokenPipeError, ConnectionResetError):
                pass

    httpd = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=lambda: httpd.serve_forever(poll_interval=0.01), daemon=True)
    thread.start()
    try:
        yield f'http://127.0.0.1:{httpd.server_port}'
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=2)

class DistributionTests(unittest.TestCase):
    def test_no_inference_payload_or_speech_clients(self):
        from package import collect
        payload = collect(SKILL_ROOT)
        for name in ('models.json', 'silero_vad.onnx', 'local_asr.py', 'local_asr_worker.py', 'asr.py',
                     'credentials.py', 'credential_dialog.py', 'hotwords.py'):
            self.assertNotIn(name, {Path(p).name for p in payload})
        self.assertFalse(any(key.endswith('.onnx') for key in payload))
        self.assertFalse(any(b'openspeech.bytedance.com' in v for k,v in payload.items() if k.endswith('.py')))
        self.assertIn('scripts/runtime/douyin_text/listen.py', payload)
