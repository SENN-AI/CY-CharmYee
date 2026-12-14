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
        self.assertEqual([1, 3], [item['number'] for item in run['listening']])
        self.assertEqual([digest(first), digest(self.video)], [r['source_sha256'] for r in run['listening']])
        self.assertEqual([2], [f['input_number'] for f in run['failures']])
        self.assertFalse(list(self.root.rglob('*.wav')))
        self.assertFalse(list(self.root.rglob('chunks.json')))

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

    def test_incomplete_or_wrong_source_never_saves_a_transcript(self):
        self.start()
        cue = dict(start=0, end=1, text='测试。')
        for change in (dict(heard_until=.2), dict(source_sha256='0'*64), dict(text=' '),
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
