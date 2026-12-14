import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

from support import SKILL_ROOT
from douyin_text import acquisition_worker, media
from douyin_text.common import digest, read_json


class DirectVideo(unittest.TestCase):
    def setUp(self):
        area = tempfile.TemporaryDirectory()
        self.addCleanup(area.cleanup)
        self.home = Path(area.name).resolve()
        self.root = self.home / 'workspace'
        self.root.mkdir()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(('DOUBAO_', 'CY_', 'DYB_'))}
        self.env.update(CY_UPDATE_CHECK='0', CY_STATE_DIR=str(self.home / 'state'), CY_LEXICON_OFFLINE='1')

    def cli(self, *args, error=False):
        proc = subprocess.run([sys.executable, '-B', '-X', 'utf8', SKILL_ROOT / 'scripts/brain.py',
                               '--workspace', self.root, 'direct', *args], capture_output=True, timeout=25, env=self.env)
        self.assertEqual(int(error), proc.returncode, proc.stderr.decode('utf-8', 'replace') + repr(proc.stdout[:600]))
        return json.loads(proc.stdout)

    def video(self, *, audio):
        src = self.home / '原片 with spaces.mp4'
        extra = ['-f', 'lavfi', '-i', 'sine=duration=0.5'] if audio else []
        subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-f', 'lavfi', '-i',
                        'color=c=blue:s=80x60:d=1', *extra, '-c:v', 'mpeg4', src], check=True, timeout=15)
        return src

    def test_video_only_never_runs_asr_or_writes_chunks(self):
        src = self.video(audio=True)
        before = digest(src)
        ready = self.cli(src)
        self.assertEqual('video_ready', ready['status'])
        self.assertTrue(ready['has_audio'])
        self.assertLess(float(ready['audio_duration']), float(ready['duration']))
        self.assertEqual(src, Path(ready['file']))
        self.assertFalse(ready['audio_extracted'] or ready['cloud_asr_called'] or ready['transcribed'])
        self.assertEqual([], list(self.root.iterdir()))
        jobs = media.acquire_batch([str(src)], {}, self.root / 'logs', self.root,
                                   version='direct', audio=False, source_only=True)
        self.assertEqual(1, len(jobs), jobs.failures)
        self.assertFalse(jobs[0].get('audio_verified'))
        self.assertFalse(list(self.root.rglob('*.wav')))
        self.assertEqual(before, digest(src))

    def test_silent_video_is_viewable_without_claiming_speech(self):
        ready = self.cli(self.video(audio=False), '--cached-only')
        self.assertFalse(ready['has_audio'])
        self.assertIsNone(ready['audio_duration'])
        self.assertFalse(ready['transcribed'])

    def test_download_and_reuse_original_without_audio_export(self):
        src = self.video(audio=True)
        server = ThreadingHTTPServer(('127.0.0.1', 0), partial(SimpleHTTPRequestHandler, directory=str(self.home)))
        self.addCleanup(server.server_close)
        serving = Thread(target=server.serve_forever, daemon=True)
        serving.start()
        try:
            link = 'https://www.douyin.com/video/1234567'
            job = {'id': 'douyin-1234567', 'source': link,
                   'media': f'http://127.0.0.1:{server.server_port}/' + src.as_uri().rsplit('/', 1)[1]}
            stored = media.materialize(job, self.root, require_audio=False)
        finally:
            server.shutdown()
            serving.join(timeout=3)
        self.assertEqual(digest(src), digest(stored))
        got = self.cli('复制打开 ' + link + '?from=share')
        self.assertTrue(got['cached'])
        self.assertEqual(stored, Path(got['file']))
        self.assertFalse('media' in read_json(stored.parent / 'source.json')['job'])
        self.assertFalse(list(self.root.rglob('*.wav')))
        self.assertFalse((self.root / 'runs').exists())
        stored.write_bytes(b'changed')
        self.assertIn('变化', self.cli(link, '--cached-only', error=True)['error'])
        self.assertEqual(b'changed', stored.read_bytes())

    def test_selected_works_from_one_profile_keep_independent_sources(self):
        src = self.video(audio=True)
        server = ThreadingHTTPServer(('127.0.0.1', 0), partial(SimpleHTTPRequestHandler, directory=str(self.home)))
        self.addCleanup(server.server_close)
        serving = Thread(target=server.serve_forever, daemon=True)
        serving.start()
        try:
            url = f'http://127.0.0.1:{server.server_port}/' + src.as_uri().rsplit('/', 1)[1]
            jobs = media.Discovery([{'id': f'douyin-{n}', 'source': f'https://www.douyin.com/video/{n}',
                                     'media': url, 'number': i} for i, n in enumerate((1234567, 2345678), 1)])
            result = acquisition_worker.prepare_jobs(jobs, self.root, {'source_only': True}, 0.)
        finally:
            server.shutdown()
            serving.join(timeout=3)
        self.assertEqual([], result['failures'])
        self.assertEqual([job['id'] for job in jobs], [job['id'] for job in result['jobs']])
        files = [media.local_source(job, self.root) for job in jobs]
        self.assertNotEqual(*files)
        self.assertEqual([digest(src)] * 2, [digest(file) for file in files])
        self.assertFalse(list(self.root.rglob('chunks.json')))

    def test_reject_ambiguous_inputs_and_offline_cache_misses(self):
        for value in ['https://www.douyin.com/user/1234', 'https://www.douyin.com/video/123',
                      'https://v.douyin.com/short/', 'https://example.org/video/1',
                      'https://www.douyin.com/video/1 https://www.douyin.com/video/2']:
            with self.subTest(value=value):
                self.assertEqual('error', self.cli(value, '--cached-only', error=True)['status'])
        self.assertFalse((self.root / '.scratch').exists())
        self.assertFalse((self.root / 'runs').exists())
