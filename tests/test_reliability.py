"""Regression scenarios: mixed batches, offline resume and actual cached evidence."""
from unittest.mock import patch

import support  # noqa: F401
from support import WorkspaceCase
from test_douyin_browser import video
from douyin_text import acquisition, douyin_browser, media, workflow
from douyin_text.processes import Worker
from douyin_text.common import digest, read_json, write_json


class ReliabilityTests(WorkspaceCase):
    def test_profile_resume_keeps_failed_identity_until_its_acquisition_succeeds(self):
        url = 'https://www.douyin.com/user/MS4test'
        task = workflow.plan([url], self.root)
        workflow.confirm(task['id'], 'transcribe', '转写主页全部作品', scope={'all': True}, root=self.root)
        jobs = [{**douyin_browser.normalize(video(ident)), 'input': url, 'media': str(self.wav),
                 'audio_verified': True} for ident in ('123', '456')]
        failure = {'id': 'douyin-456', 'stage': 'audio', 'reason': 'media_unavailable'}
        outcomes = [
            {'jobs': jobs[:1], 'failures': [failure]},
            {'jobs': jobs[:1], 'failures': [failure]},
            {'jobs': jobs[:1], 'failures': []},
            {'jobs': jobs, 'failures': []},
        ]
        for job in jobs:
            write_json(self.root / '.cache' / job['id'] / 'source/source.json',
                       {'file': 'source.wav', 'media_id': job['id'], 'sha256': digest(self.wav)})
        (self.root / 'source.wav').write_bytes(self.wav.read_bytes())
        with patch.object(Worker, 'run', side_effect=outcomes) as acquired:
            for attempt in range(3):
                result = self.recognize_run(task)
                self.assertEqual('incomplete', result['status'])
                self.assertEqual('douyin-456', result['failures'][0]['id'])
                self.assertEqual(attempt + 1, acquired.call_count)
                self.assertEqual(1, len(result['results']))
            result = self.recognize_run(task)
        self.assertEqual('awaiting_review', result['status'])
        self.assertEqual(2, len(result['results']))
        self.assertEqual([], result['failures'])

    def test_middle_metadata_failure_keeps_both_successes_and_original_numbers(self):
        urls = ['https://www.douyin.com/video/' + n for n in ('123', '456', '789')]
        visited = []
        def metadata(values, profile, report, **kwargs):
            ident = acquisition.video_id(values[0])
            visited.append(ident)
            if ident == '456':
                return [], [{'input_url': values[0], 'reason': 'metadata_unavailable'}]
            return [douyin_browser.normalize(video(ident))], []
        with patch.object(media, 'metadata', side_effect=metadata):
            jobs = media.discover(urls, {}, self.root / 'check', self.root, keep_going=True)
        self.assertEqual(['123', '456', '789'], visited)
        self.assertEqual(['douyin-123', 'douyin-789'], [x['id'] for x in jobs])
        self.assertEqual([1, 3], [x['number'] for x in jobs])
        self.assertEqual(2, jobs.failures[0]['number'])

    def test_words_in_video_title_do_not_become_a_verification_wall(self):
        for text in ('视频标题：千万别把验证码告诉别人。', '安全验证是什么？今天来聊聊。',
                     '作者说：登录后才能观看，这是什么道理？', '视频已删除该怎么办？'):
            self.assertIsNone(acquisition.visible_blocker(text))
        self.assertEqual('verification_required', acquisition.visible_blocker('请完成安全验证'))

    def test_resume_reads_valid_completed_result_before_going_online(self):
        task = self.recognize_run(self.task())
        # A previous attempt completed this item before another item failed.
        url = 'https://www.douyin.com/video/123'
        task['inputs'].append(url)
        task['status'] = 'incomplete'
        workflow.save(task, self.root)
        prior = task['results'][0]
        def discover(values, *args, **kwargs):
            self.assertEqual([url], values)
            raise acquisition.AcquisitionError([{'input_url': url, 'reason': 'metadata_unavailable'}])
        with patch.object(media, 'acquire_batch', side_effect=discover):
            again = workflow.run(task['id'], self.root)
        self.assertEqual(prior['id'], again['results'][0]['id'])
        self.assertEqual('incomplete', again['status'])
        self.assertTrue(self.path(prior['result']).is_file())

    def test_new_task_uses_canonical_video_cache_without_metadata(self):
        task = self.recognize_run(self.task())
        item = task['results'][0]
        old = self.path(item['result']).parent
        target = self.root / 'outputs/douyin-123' / old.name
        import shutil
        shutil.copytree(old, target)
        result = read_json(target / 'result.json')
        result['source'].update(id='douyin-123', source='https://www.douyin.com/video/123')
        write_json(target / 'result.json', result)
        new = workflow.plan(['https://www.douyin.com/video/123'], self.root)
        workflow.confirm(new['id'], 'transcribe', '转写这个链接', root=self.root)
        with patch.object(media, 'discover', side_effect=AssertionError('must stay offline')):
            done = workflow.run(new['id'], self.root)
        self.assertEqual('awaiting_review', done['status'])
        self.assertEqual('reused', done['results'][0]['status'])
