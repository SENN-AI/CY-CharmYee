"""Offline acceptance of the host audio route, including the real CLI and FFmpeg."""
import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from support import SKILL_ROOT, read_json, write_json
from douyin_text.common import digest


class HostAudio(unittest.TestCase):
    def setUp(self):
        area = tempfile.TemporaryDirectory()
        self.addCleanup(area.cleanup)
        self.home = Path(area.name).resolve()
        self.root = self.home / 'workspace'
        self.root.mkdir()
        self.video = self.home / "听 ' test.mp4"
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(('DOUBAO_', 'CY_', 'DYB_'))}
        self.env.update(CY_UPDATE_CHECK='0', CY_STATE_DIR=str(self.home / 'state'), CY_LEXICON_OFFLINE='1')
        write_json(self.root / 'config.json', {'asr_engine': 'doubao'})

    def cli(self, *args, error=False):
        proc = subprocess.run([sys.executable, '-B', '-X', 'utf8', SKILL_ROOT / 'scripts/brain.py',
                               '--workspace', self.root, *args], capture_output=True, timeout=35, env=self.env)
        self.assertEqual(int(error), proc.returncode, (proc.stderr[:600], proc.stdout[:350]))
        return json.loads(proc.stdout)

    def make_video(self, seconds=1.25, sound=True):
        inputs = ['-f', 'lavfi', '-i', f'sine=frequency=625:duration={seconds}'] if sound else []
        subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-f', 'lavfi', '-i',
                        f'color=s=64x64:r=5:d={seconds+1}', *inputs, '-c:v', 'mpeg4', self.video],
                       check=True, timeout=25)

    def test_host_receives_bounded_decodable_voice_until_audio_end(self):
        self.make_video(56.5)
        before = digest(self.video)
        info = self.cli('listen', self.video)
        self.assertNotIn('audio', info)
        self.assertLess(info['audio_duration'], info['duration'])
        first = self.cli('listen', self.video, '--emit')
        self.assertEqual(55, first['next_start'])
        last = self.cli('listen', first['file'], '--start', str(first['next_start']), '--emit')
        self.assertIsNone(last['next_start'])
        self.assertEqual(last['end'], info['audio_duration'])
        for part in (first, last):
            self.assertEqual('audio_ready', part['status'])
            self.assertFalse(part['transcribed'])
            clip = part['audio']
            self.assertEqual(('audio', 'audio/mpeg'), (clip['type'], clip['mimeType']))
            decoded = subprocess.run(['ffmpeg', '-v', 'error', '-i', 'pipe:0', '-f', 's16le', 'pipe:1'],
                                     input=base64.b64decode(clip['data'], validate=True),
                                     capture_output=True, check=True, timeout=15).stdout
            self.assertAlmostEqual(part['end']-part['start'], len(decoded)/48000, delta=.1)
            self.assertTrue(any(decoded))
        self.assertEqual(before, digest(self.video))
        self.assertEqual(['config.json'], [f.name for f in self.root.iterdir()])

    def test_silent_and_invalid_requests_cannot_produce_audio(self):
        self.make_video(sound=False)
        for args in ((self.video,), (self.video, '--start', 'nan'), (self.video, '--seconds', '56'),
                     (r'https\://www.douyin.com/video/1234567890', '--cached-only')):
            with self.subTest(args=args):
                response = self.cli('listen', *args, '--emit', error=True)
                self.assertNotIn('audio', response)
                self.assertNotEqual('audio_ready', response['status'])

    def test_existing_config_cannot_activate_a_service_or_a_local_model(self):
        for old in ('local', 'doubao'):
            write_json(self.root / 'config.json', {'asr_engine': old})
            result = self.cli('doctor', error=True)
            self.assertEqual('environment_incomplete', result['status'])
            self.assertFalse(result['checks']['chromium'])
            self.assertEqual('current_host', result['transcription'])
            self.assertFalse(result['execution_route']['external_speech_service'])
            self.assertEqual('host_listening', self.cli('welcome')['readiness']['new_speech'])
        for action in ('configure', 'models', 'preflight'):
            self.cli(action, error=True)

    def test_batch_materializes_each_available_source_and_keeps_failed_position(self):
        self.make_video()
        first = self.video
        self.video = self.home / 'another.mp4'
        self.make_video(2)
        # A non-video Douyin path exercises the URL acquisition route and fails before networking.
        bad = 'https://www.douyin.com/not-a-video/'
        task = self.cli('plan', first, bad, self.video)['id']
        self.cli('confirm', task, '--purpose', 'transcribe', '--evidence', '逐条转写')
        run = self.cli('run', task, '--anonymous-only')
        self.assertEqual('needs_listening', run['status'])
        self.assertNotIn(run['question'], run['tell_user'])
        self.assertIn('2 条原片待听写', run['tell_user'])
        self.assertIn('失败记录', run['tell_user'])
        self.assertEqual([1, 3], [item['number'] for item in run['listening']])
        self.assertEqual([digest(first), digest(self.video)], [r['source_sha256'] for r in run['listening']])
        self.assertEqual([2], [f['input_number'] for f in run['failures']])
        self.assertFalse(list(self.root.rglob('*.wav')))
        self.assertFalse(list(self.root.rglob('chunks.json')))

    def test_restored_source_resumes_by_planned_identity_not_replacement_cache(self):
        self.start()
        write_json(self.file, self.data)
        self.cli(*self.args)
        replacement = self.video
        self.video = self.home / '待恢复.mp4'
        self.make_video(2)
        original = self.video.read_bytes()
        expected = 'local-' + digest(self.video)
        task = self.cli('plan', self.video)['id']
        self.cli('confirm', task, '--purpose', 'transcribe', '--evidence', '只转写原来的文件')
        self.video.write_bytes(replacement.read_bytes())
        changed = self.cli('run', task, error=True)
        self.assertEqual([], changed['results'])
        self.assertEqual(expected, changed['failures'][0]['id'])
        self.video.write_bytes(original)
        restored = self.cli('run', task, '--saved-scope')
        self.assertEqual([], restored['failures'])
        self.assertEqual([expected], [row['id'] for row in restored['listening']])

    def test_partial_delivery_still_accepts_the_remaining_verified_audio(self):
        self.make_video()
        first = self.video
        self.video = self.home / '第二条.mp4'
        self.make_video(2)
        task = self.cli('plan', first, self.video)['id']
        self.cli('confirm', task, '--purpose', 'transcribe', '--evidence', '分批交付原文')
        one, two = self.cli('run', task)['listening']

        def attach(row, *, error=False):
            file = self.home / (row['id'] + '.json')
            write_json(file, dict(text='第%d条。' % row['number'], source_sha256=row['source_sha256'],
                                  heard_until=row['audio_duration']))
            return self.cli('attach', task, '--item', row['id'], '--file', file, error=error)

        attach(one)
        partial = self.cli('deliver', task, '--kind', 'raw', error=True)['delivery']
        self.assertFalse(partial['complete'])
        self.assertEqual([1], partial['numbers'])
        before = digest(self.root / partial['file'])
        resume = self.cli('resume', '--task', task)['recovery']
        actions = {a['action']: a for a in resume['next_actions']}
        self.assertNotIn('resume_saved_items', actions)
        self.assertEqual([two['id']], actions['listen']['item_ids'])
        attach(one, error=True)
        self.assertEqual('awaiting_review', attach(two)['status'])
        final = self.cli('deliver', task, '--kind', 'raw')
        self.assertTrue(final['delivery']['complete'])
        self.assertEqual([1, 2], final['delivery']['numbers'])
        self.assertEqual(before, digest(self.root / partial['file']))
        self.assertTrue(self.cli('resume', '--task', task)['recovery']['finished'])

    def test_completed_raw_only_task_resumes_with_integrity_check(self):
        self.start()
        write_json(self.file, self.data)
        self.cli(*self.args)
        delivery = self.cli('deliver', self.task, '--kind', 'raw')['delivery']
        resume = self.cli('resume', '--task', self.task)['recovery']
        self.assertTrue(resume['finished'])
        self.assertEqual([], resume['next_actions'])
        (self.root / delivery['file']).write_text('手改版本', encoding='utf-8')
        resume = self.cli('resume', '--task', self.task)['recovery']
        self.assertFalse(resume['finished'])
        self.assertEqual(['inspect_delivery'], [a['action'] for a in resume['next_actions']])
        self.assertEqual('手改版本', (self.root / delivery['file']).read_text(encoding='utf-8'))

    def test_saved_scope_without_jobs_preserves_initial_failure_and_status(self):
        task = self.cli('plan', 'https://www.douyin.com/not-a-video/')['id']
        self.cli('confirm', task, '--purpose', 'transcribe', '--evidence', '只转写')
        failed = self.cli('run', task, '--anonymous-only', error=True)
        self.assertTrue(failed['failures'])
        path = self.root / 'runs' / task / 'task.json'
        before = path.read_bytes()
        retry = self.cli('run', task, '--saved-scope', error=True)
        self.assertEqual(before, path.read_bytes())
        self.assertIn('尚无已保存', retry['error'])

    def test_resume_keeps_download_gap_for_unavailable_work_in_same_profile(self):
        self.start()
        directory = self.root / 'runs' / self.task
        task = read_json(directory / 'task.json')
        failure = {'input_number': 1, 'id': 'douyin-9876543', 'stage': 'video',
                   'reason': 'media_unavailable', 'error': '原片获取失败'}
        task.update(inputs=['https://www.douyin.com/user/selected'], failures=[failure])
        write_json(directory / 'task.json', task)
        resumed = self.cli('run', self.task, '--saved-scope')
        self.assertEqual([failure], resumed['acquisition_gaps'])
        self.assertEqual(self.row['id'], resumed['listening'][0]['id'])

    def test_mkv_end_is_measured_from_audio_not_longer_picture(self):
        src = self.home / '有尾画面.mkv'
        subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-f', 'lavfi', '-i',
                        'color=s=64x64:r=5:d=4', '-f', 'lavfi', '-i', 'sine=duration=1.25',
                        '-c:v', 'mpeg4', '-c:a', 'pcm_s16le', src], check=True, timeout=25)
        task = self.cli('quick', src)
        row, = task['listening']
        self.assertIsNone(row['audio_duration'])
        self.assertGreater(row['duration'], 3.9)
        clip = self.cli('listen', src, '--emit')
        self.assertAlmostEqual(1.25, clip['end'], places=2)
        self.assertIsNone(clip['next_start'])
        file = self.home / '稿.json'
        args = ('attach', task['id'], '--item', row['id'], '--file', file)
        data = {'text': '测试。', 'source_sha256': digest(src)}
        for wrong in (.5, row['duration']):
            write_json(file, {**data, 'heard_until': wrong})
            self.cli(*args, error=True)
        write_json(file, {**data, 'heard_until': clip['end']})
        result = self.cli(*args)
        self.assertEqual('awaiting_review', result['status'])
        self.assertAlmostEqual(1.25, read_json(self.root / result['results'][0]['result'])['duration'], places=2)
        exact = self.cli('listen', src, '--seconds', '1.25', '--emit')
        self.assertIsNone(exact['next_start'])

    def start(self):
        self.make_video()
        reply = self.cli('quick', self.video)
        self.assertEqual('needs_listening', reply['status'])
        self.assertFalse(reply['text'])
        self.task = reply['id']
        self.row, = reply['listening']
        self.file = self.home / '听稿.json'
        self.args = ('attach', self.task, '--item', self.row['id'], '--file', self.file)
        self.data = dict(text='测试。', source_sha256=digest(self.video), heard_until=self.row['audio_duration'])

    def test_preview_reads_verified_archives_without_publishing(self):
        src = self.home / '原稿.txt'
        src.write_text('留底原稿。', encoding='utf-8')
        task = self.cli('plan-text', src)['id']
        self.cli('confirm', task, '--purpose', 'ingest', '--evidence', '校对并归档')
        self.cli('run', task)
        self.assertIn('archive', self.cli('preview', task, error=True)['error'])
        review = self.root / '校对.txt'
        review.write_text('留底原稿。', encoding='utf-8')
        self.cli('register-review', task, '--file', review)
        self.cli('archive', task)
        original = self.root / 'runs' / task / 'task.json'
        before = digest(original)
        sources = self.cli('preview', task)['sources']
        self.assertEqual(['source_archive', 'reviewed_source'], [s['role'] for s in sources])
        self.assertEqual(before, digest(original))
        (self.root / sources[0]['file']).write_text('changed', encoding='utf-8')
        self.cli('preview', task, error=True)

    def test_delayed_audio_exports_both_timebases_on_video_timeline(self):
        for base, start in ((None, 2), ('video', 4)):
            with self.subTest(base=base):
                src = self.home / f'delay-{base}.mkv'
                subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-f', 'lavfi', '-i',
                                'color=s=64x64:r=5:d=5', '-itsoffset', '2', '-f', 'lavfi', '-i',
                                f'sine=duration=3:sample_rate=24000:frequency={400+start}', '-c:v', 'mpeg4',
                                '-af', 'asetnsamples=n=960:p=0',
                                '-c:a', 'pcm_s16le', src], check=True, timeout=25)
                task = self.cli('quick', src)
                row, = task['listening']
                self.assertEqual(2, row['audio_offset'])
                heard = self.cli('listen', src, '--emit')['end']
                self.assertEqual(3, heard)
                file = self.home / '稿.json'
                data = dict(text='测试。', source_sha256=digest(src), heard_until=heard, timing_source='原片')
                args = ('attach', task['id'], '--item', row['id'], '--file', file)
                for invalid in (dict(timebase='video', start=1), dict(timebase='audio', start=3),
                                dict(timebase='unknown', start=2)):
                    t = invalid['start']
                    write_json(file, dict(data, timebase=invalid['timebase'],
                                          segments=[dict(start=t, end=t+1, text=data['text'])]))
                    self.cli(*args, error=True)
                if base:
                    data['timebase'] = base
                write_json(file, dict(data, segments=[dict(start=start, end=start+1, text=data['text'])]))
                attached = self.cli(*args)
                result = read_json(self.root / attached['results'][0]['result'])
                self.assertEqual(('video', 2, 3), (result['timebase'], result['audio_offset'], result['duration']))
                for options in ((), ('--max-chars', '20')):
                    path, = self.cli('export-srt', task['id'], *options)['files']
                    self.assertIn('00:00:04,000 --> 00:00:05,000', Path(path).read_text(encoding='utf-8'))

    def test_verified_instrumental_creator_video_advances_to_visual_review(self):
        from douyin_text import creator, creator_review
        from test_creator import post

        self.video = self.root / '纯音.mp4'
        self.make_video()
        task = creator.plan('https://www.douyin.com/user/MS4test', images=True, root=self.root)['task']

        def feed(url, profile, callback, **kwargs):
            callback({'aweme_list': [post()], 'has_more': False}, {'complete': True, 'pages': 1})
            return {'complete': True, 'pages': 1}

        def local_video(value, job, root, timeout):
            asset = dict(file=self.video.name, sha256=digest(self.video), bytes=self.video.stat().st_size,
                         width=64, height=64, duration=2.25, has_audio=True)
            return dict(kind='video', complete=True, asset=asset, quality=job['quality'])

        creator.discover(task, root=self.root, scanner=feed)
        creator.run(task, root=self.root, fetcher=local_video)
        saved = creator.load(task, self.root)
        ident, = saved['items']
        row = saved['items'][ident]['speech']
        self.assertEqual('needs_listening', row['status'])
        file = self.home / '无口播.json'
        args = ('attach', task, '--item', ident, '--file', file)
        data = dict(no_speech=True, source_sha256=digest(self.video), heard_until=row['audio_duration'])
        for change in (dict(text='假口播'), dict(heard_until=.2), dict(source_sha256='0'*64), dict(no_speech='true')):
            write_json(file, dict(data, **change))
            self.cli(*args, error=True)
        write_json(file, data)
        self.cli(*args)
        creator.run(task, root=self.root, fetcher=local_video)
        speech = creator.load(task, self.root)['items'][ident]['speech']
        self.assertEqual('no_speech_detected', speech['status'])
        self.assertEqual(digest(self.video), speech['source_media_sha256'])
        self.assertNotIn('result', speech)
        ready = creator_review.prepare(task, root=self.root, cached_only=True, max_frames=2)
        self.assertFalse(ready['preparation']['waiting_materials_or_speech'])
        self.assertFalse(ready['preparation']['errors'])
        self.assertTrue(ready['packets'])
        self.assertFalse(ready['preparation']['review_completed'])
        self.video = self.root / '新原片.mp4'
        self.make_video(2)
        creator.run(task, root=self.root, fetcher=local_video)
        self.assertEqual('needs_listening', creator.load(task, self.root)['items'][ident]['speech']['status'])

    def test_incomplete_or_wrong_source_never_saves_a_transcript(self):
        self.start()
        cue = dict(start=0, end=1, text='测试。')
        for change in (dict(heard_until=.2), dict(source_sha256='0'*64), dict(text=' '),
                       dict(no_speech=True, text=''),
                       dict(segments=[cue]), dict(segments=[cue], timing_source='   '),
                       dict(segments=[cue, cue], timing_source='test'),
                       dict(segments=[dict(cue, end=5)], timing_source='test'),
                       dict(segments=[dict(cue, text='错')], timing_source='test')):
            write_json(self.file, {**self.data, **change})
            self.cli(*self.args, error=True)
        write_json(self.file, self.data)
        with self.video.open('ab') as source:
            source.write(b'changed')
        self.cli(*self.args, error=True)
        self.assertEqual([], self.cli('show', self.task)['results'])
        self.assertFalse(list(self.root.rglob('result.json')))

    def test_registered_text_reused_without_generated_timecodes_or_extra_media(self):
        self.start()
        actions = self.cli('resume', '--task', self.task)['recovery']['next_actions']
        self.assertIn('listen', {a['action'] for a in actions})
        self.assertNotIn('resume_saved_items', {a['action'] for a in actions})
        write_json(self.file, self.data)
        result = self.cli(*self.args)
        self.assertEqual('awaiting_review', result['status'])
        original = self.root / result['results'][0]['result']
        before = digest(original)
        self.assertEqual('host', read_json(original)['engine'])
        self.cli(*self.args, error=True)
        self.cli('export-srt', self.task, error=True)
        self.assertFalse(list(self.root.rglob('*.srt')))
        self.assertTrue(self.cli('quick', self.video)['reused'])
        prep = self.cli('prepare', '--astra', '--task', self.task, '--cached-only', '--audio')
        self.assertEqual('prepared_with_gaps', prep['status'])  # Offline dictionary not installed.
        first = self.root / prep['first']
        entry = read_json(first)
        entry['items'][0].update(read=True, questions=[], windows=[[0, 1]])
        write_json(first, entry)
        checked = self.cli('crosscheck', self.task, '--file', first)
        self.assertTrue(checked['items'][0]['notices'])
        self.assertEqual([], checked['items'][0]['gaps'])
        media = read_json(self.root / checked['media'])
        self.assertEqual('prepared', media['status'])
        track, = media['items'][0]['audio']
        self.assertTrue(track['original'])
        self.assertEqual(self.video, Path(track['file']))
        self.assertFalse(track['listened'])
        self.assertFalse(list(self.root.rglob('*.wav')))
        form = self.root / checked['form']
        data = read_json(form)
        data['items'][0].update(checked=True, listened=[[0, 1]])
        write_json(form, data)
        saved = self.cli('finish', self.task, '--file', form)
        self.assertEqual([[0, 1]], saved['summary'][0]['checked']['listened'])
        self.cli('deliver', self.task, '--kind', 'raw')
        self.assertEqual(before, digest(original))
