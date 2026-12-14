"""Observable scheduling and equivalent-frame behavior; no network or paid API."""
from __future__ import annotations

from unittest.mock import patch

from support import WorkspaceCase
from douyin_text import acquisition_worker, media
from douyin_text.common import artifact_lock
from douyin_text.processes import Worker


class PipelineTests(WorkspaceCase):
    def test_worker_reports_media_lock_contention_with_resolved_identity(self):
        job = {'id': 'douyin-456', 'media': str(self.wav), 'number': 1}
        with artifact_lock(self.root / '.cache/douyin-456/test'), \
                patch.object(media, 'discover', return_value=media.Discovery([job])), \
                patch.object(media, 'materialize', side_effect=AssertionError('locked source acquired')):
            result = acquisition_worker.acquire({'root': str(self.root), 'folder': str(self.root / 'run'),
                'value': 'https://v.douyin.com/alias/', 'audio': True, 'version': 'test'})
        self.assertEqual('media_busy', result['failures'][0]['reason'])
        self.assertEqual('douyin-456', result['failures'][0]['id'])

    def test_unmatched_media_contention_remains_a_reported_gap(self):
        with patch.object(Worker, 'run', return_value={'jobs': [], 'failures': [
                {'id': 'douyin-456', 'reason': 'media_busy', 'stage': 'audio'}]}):
            result = media.acquire_batch(['https://v.douyin.com/alias/'], {}, self.root / 'run',
                                         self.root, version='test')
        self.assertEqual([], result)
        self.assertEqual('media_busy', result.failures[0]['reason'])
