from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import wave

from support import SKILL_ROOT
from douyin_text import workflow
from douyin_text.common import digest, read_json, write_json


class ProofFlow(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.env = {**os.environ, 'CY_WORKSPACE': str(self.root), 'CY_LEXICON_OFFLINE': '1', 'CY_UPDATE_CHECK': '0',
                    'CY_STATE_DIR': str(self.root / 'state'), 'CY_MODEL_DIR': str(self.root / 'models')}
        for key in list(self.env):
            if key.startswith('DOUBAO_'):
                del self.env[key]

    def cli(self, *args, success=True):
        cmd = [sys.executable, '-B', '-X', 'utf8', SKILL_ROOT / 'scripts/brain.py', '--workspace', self.root, *args]
        proc = subprocess.run(cmd, env=self.env, capture_output=True, timeout=35)
        self.assertEqual(success, proc.returncode == 0, proc.stderr.decode('utf-8', 'replace') + repr(proc.stdout[:400]))
        return json.loads(proc.stdout)

    def saved_result(self, media, text, title):
        job = {'id': 'local-' + digest(media), 'source': str(media), 'title': title}
        folder = self.root / 'outputs' / job['id'] / workflow.LEGACY_ASR_PROFILE
        workflow.write_result({'created': '2026-01-01T00:00:00+08:00', 'engine': 'doubao-auc-turbo',
            'parameters': {"model_name": "bigmodel", "enable_ddc": False, "enable_punc": True,
                           "enable_itn": False, "show_utterances": True}, 'source': job, 'source_media_sha256': digest(media),
            'segments': [{'text': text, 'start': 0.3, 'end': 1.6}], 'text': text, 'duration': 3}, folder, self.root)
        return folder

    def wav(self):
        audio = self.root / 'existing.wav'
        with wave.open(str(audio), 'wb') as stream:
            stream.setparams((1, 2, 16000, 0, 'NONE', ''))
            stream.writeframes(bytes(96000))
        return audio

    def test_doubao_result_automatically_gets_hints_without_dictionary_or_new_requests(self):
        audio = self.wav()
        folder = self.saved_result(audio, '今天请看新的节目。', '节目')
        hashes = {p: digest(p) for p in folder.iterdir()}
        result = self.cli('quick', audio)
        self.assertTrue(result['reused'])
        self.assertEqual(0, result['suspects']['missing'])
        report = read_json(folder / 'suspects.json')
        self.assertFalse(report['lexicon']['general']['ready'])
        self.assertTrue(report['notices'])
        self.assertEqual('awaiting_review', result['status'])
        (folder / 'suspects.md').write_text('意外变化', encoding='utf-8')
        self.assertEqual(1, self.cli('show', result['id'])['suspects']['missing'])
        self.assertEqual(0, self.cli('quick', audio)['suspects']['missing'])
        self.assertEqual(hashes, {p: digest(p) for p in hashes})
        self.assertFalse(list(self.root.rglob('chunk-*.json')))

    def text(self, name, text):
        path = self.root / name
        path.write_text(text, encoding='utf-8')
        return path

    def save_form(self, prepared, *, basis='', **values):
        path = self.root / prepared['form']
        form = read_json(path)
        for entry in form['items']:
            entry.update(checked=True, basis=basis, **values)
        write_json(path, form)
        return path

    def finish(self, prepared, *args, success=True):
        return self.cli('finish', prepared['id'], '--file', prepared['form'], *args, success=success)

    def add_project(self, name, keywords, terms):
        file = self.root / 'terms.json'
        write_json(file, {'name': name, 'keywords': keywords, 'terms': terms})
        return self.cli('lexicon', 'project', '--file', file)

    def test_astra_independent_then_checked_delivery(self):
        raw = self.text('示例.txt', '先检查按建布局。')
        p = self.cli('prepare', '--astra', '--text', raw, '--no-save')
        self.assertEqual('gpt-6.3-astra', p['agent']['baseline'])
        self.assertIsNone(p['agent']['active_model'])
        self.assertEqual('先检查按建布局。', p['items'][0]['text'])
        self.assertNotIn('suspects', json.dumps(p))
        args = ('crosscheck', p['id'], '--file', p['first'])
        ticket = self.root / p['first']
        form = read_json(ticket)
        self.cli(*args, success=False)
        self.cli('finish', p['id'], '--file', ticket.with_name('review.json'), success=False)
        form['items'][0].update(read=True, questions=['并不存在'])
        write_json(ticket, form)
        self.cli(*args, success=False)
        form['items'][0]['questions'] = ['按建']
        write_json(ticket, form)
        second = self.cli(*args)
        self.assertEqual(second['items'], self.cli(*args)['items'])
        self.assertIn('suspects', second['items'][0])
        self.save_form(second, basis='布局指按键')
        (self.root / second['items'][0]['draft']).write_text('先检查按键布局。', encoding='utf-8')
        result = self.finish(second)
        self.assertTrue(result['review_completed'])
        self.assertEqual(1, result['summary'][0]['changes'])
        self.assertTrue(self.finish(second)['reused'])
        form['items'][0]['questions'] = []
        write_json(ticket, form)
        self.finish(second, success=False)
        self.assertEqual('先检查按建布局。', raw.read_text(encoding='utf-8'))

    def test_text_diff_evidence_delivery_replay_and_revision(self):
        raw = '她提到 SnowTree，价格 20 元'
        path = self.text('a.txt', raw)
        prepared = self.cli('prepare', '--text', path)
        self.assertFalse(prepared['review_completed'])
        self.assertIn('checked', self.finish(prepared, success=False)['error'])
        draft = self.root / prepared['items'][0]['draft']
        draft.write_text(raw + '。', encoding='utf-8')
        self.save_form(prepared)
        self.assertIn('basis', self.finish(prepared, success=False)['error'])
        self.save_form(prepared, basis='末句补句号', unresolved=['名称未回听'])
        done = self.finish(prepared)
        self.assertTrue(done['review_completed'])
        self.assertEqual('completed', done['status'])
        self.assertEqual(['名称未回听'], done['summary'][0]['unresolved'])
        check = read_json(self.root / done['checks']['data'])['items'][0]
        self.assertEqual('。', check['changes'][0]['replacement'])
        self.assertEqual('1.' + raw + '。', (self.root / done['delivery']['file']).read_text(encoding='utf-8-sig').strip())
        self.assertEqual(raw, path.read_text(encoding='utf-8'))
        again = self.finish(prepared)
        self.assertTrue(again['reused'])
        self.assertEqual(done['delivery'], again['delivery'])
        self.assertEqual('review_exists', self.cli('prepare', '--task', prepared['id'])['status'])
        revised = self.cli('prepare', '--task', prepared['id'], '--revise')
        self.assertEqual(raw + '。', (self.root / revised['items'][0]['draft']).read_text(encoding='utf-8'))
        self.save_form(revised, basis='保留已核对的句末标点')
        self.assertNotEqual(done['checks']['file'], self.finish(revised)['checks']['file'])
        self.assertIn('过期', self.finish(prepared, success=False)['error'])

    def test_no_save_skips_memory_and_rejects_unearned_evidence(self):
        source = self.text('links.txt', 'https://www.douyin.com/video/123123123123')
        result = self.cli('prepare', '--text', source, '--no-save')
        self.assertEqual('not_enabled', result['knowledge']['status'])
        self.save_form(result, frames=[17])
        self.assertIn('帧号', self.finish(result, success=False)['error'])
        self.save_form(result, frames=[], listened=[[0, 3]])
        self.assertIn('听音', self.finish(result, success=False)['error'])
        self.save_form(result, listened=[])
        done = self.finish(result, '--collect', 'work')
        self.assertEqual('skipped', done['learning']['status'])
        self.assertEqual('not_saved', done['saving']['status'])
        self.assertFalse((self.root / '.local/lexicon/state.json').exists())

    def test_project_boundaries_candidates_and_numeric_conflict(self):
        terms = [{'word': '天际云', 'aliases': ['天气云'], 'provenance': 'user', 'evidence': '由用户提供'},
                 {'word': 'OrchidBox', 'provenance': 'candidate', 'evidence': '尚待核实'}]
        self.assertEqual('saved', self.add_project('创作', ['云端软件', '订阅方案'], terms)['status'])
        file = self.text('云端软件.txt', '天气云和 OrchydBox。售价 28 元，售价 29 元。')
        prepared = self.cli('prepare', '--text', file)
        entry = prepared['items'][0]
        self.assertEqual('创作', entry['project']['name'])
        report = read_json((self.root / entry['suspects']).with_suffix('.json'))
        hints = {r['original']: r for r in report['items']}
        self.assertEqual('high', hints['天气云']['priority'])
        self.assertEqual('low', hints['OrchydBox']['priority'])
        self.assertEqual('number', hints['29 元']['type'])
        other = self.text('天气.txt', '天气云和 OrchydBox。')
        unrelated = self.cli('prepare', '--text', other)
        self.assertEqual(0, unrelated['items'][0]['hint_count'])
        selected = self.cli('prepare', '--text', other, '--project', '创作')
        self.assertEqual(2, selected['items'][0]['hint_count'])
        self.assertEqual('unchanged', self.add_project('创作', ['云端软件', '订阅方案'], terms)['status'])
        self.add_project('产品', ['云端软件'], [])
        ambiguous = self.cli('prepare', '--text', file)
        self.assertEqual('ambiguous', ambiguous['items'][0]['project']['mode'])

    def test_real_video_overview_and_audio_clips_do_not_claim_review(self):
        movie = self.root / '测试.mp4'
        subprocess.run(['ffmpeg', '-nostdin', '-loglevel', 'error', '-f', 'lavfi', '-i',
                        'testsrc2=size=320x240:rate=12:duration=3', '-f', 'lavfi', '-i',
                        'sine=frequency=350:duration=3', '-codec:v', 'mpeg4', '-codec:a', 'aac', movie],
                       check=True, timeout=20)
        folder = self.saved_result(movie, '注意售价 48 元。', '产品演示')
        audio = self.root / '.cache' / folder.parent.name / folder.name / 'audio'
        audio.mkdir(parents=True)
        segment = audio / 'sample.wav'
        subprocess.run(['ffmpeg', '-nostdin', '-loglevel', 'error', '-i', movie, '-ac', '1',
                        '-ar', '16000', segment], check=True, timeout=20)
        write_json(audio / 'chunks.json', [{'file': segment.name, 'offset': 0, 'duration': 3,
                                             'sha256': digest(segment)}])
        independent = self.cli('prepare', movie, '--images', '--audio', '--mode', 'product', '--astra')
        first = self.root / independent['first']
        form = read_json(first)
        form['items'][0].update(read=True, questions=['48 元'], windows=[[1, 2]])
        write_json(first, form)
        check = self.cli('crosscheck', independent['id'], '--file', first)
        extra = read_json(self.root / check['items'][0]['extra'][0]['file'])['items'][0]
        self.assertTrue(extra['visual']['frames'])
        self.assertTrue(extra['target_audio']['clips'])
        self.assertFalse(extra['target_audio']['clips'][0]['listened'])
        self.save_form(check)
        checked = self.finish(check)
        self.assertEqual([], checked['summary'][0]['checked']['frames'])
        self.assertEqual([], checked['summary'][0]['checked']['listened'])
        prep = self.cli('prepare', movie, '--images', '--audio', '--mode', 'product', '--max-frames', '6')
        media = read_json(self.root / prep['media'])['items'][0]
        self.assertEqual([], media['gaps'])
        self.assertTrue((self.root / media['overview']['file']).is_file())
        self.assertFalse(media['overview']['reviewed'])
        self.assertFalse(media['target_audio']['clips'][0]['listened'])
        self.assertGreater(len(media['visual']['focus_frames']), 0)
        self.assertLessEqual(media['visual']['selected_count'], 6)
        clip = self.root / media['target_audio']['clips'][0]['file']
        with wave.open(str(clip)) as stream:
            self.assertGreater(stream.getnframes(), 0)
        self.save_form(prep, listened=[[1, 5]])
        self.assertIn('听音', self.finish(prep, success=False)['error'])
        self.save_form(prep, listened=[[0.5, 1.3]])
        original = clip.read_bytes()
        clip.write_bytes(original[:-30])
        self.assertIn('依据已变化', self.finish(prep, success=False)['error'])
        clip.write_bytes(original)
        self.save_form(prep, listened=[], overview=False, frames=[])
        self.assertFalse(self.finish(prep)['summary'][0]['checked']['overview'])

    def test_authorized_reuse_feedback_and_pause(self):
        self.root = self.root / 'work'
        self.root.mkdir()
        vault = self.root.parent / 'isolated-vault'
        src = self.text('input.txt', '只练速度有用吗？先数一数自己的失误。')
        self.assertEqual('not_enabled', self.cli('kb', 'brief', '--query', '速度')['status'])
        self.cli('kb', 'enable', '--scope', 'workspace', '--create', '--vault', vault,
                 '--focus', 'work', '--evidence', '在隔离环境验证工作资料积累')
        prepared = self.cli('prepare', '--text', src)
        self.save_form(prepared)
        done = self.finish(prepared, '--collect', 'work')
        self.assertEqual('saved', done['saving']['status'])
        notes = self.root / 'notes.json'
        note = {'task': done['id'], 'title': '训练方法的开头', 'project': '教学号', 'notes': [
            {'kind': 'opening', 'source': 'review:1', 'quote': '只练速度有用吗？', 'text': '从反问开始'},
            {'kind': 'approved', 'source': 'review:1', 'quote': '只练速度有用吗？', 'text': '保留反问',
             'user_evidence': '我喜欢先提问题'},
            {'kind': 'rejected', 'source': 'review:1', 'quote': '自己的失误', 'text': '少做空洞总结',
             'user_evidence': '别给我讲大道理'}]}
        write_json(notes, note)
        saved = self.cli('kb', 'insight', '--file', notes)
        self.assertEqual('saved', saved['status'])
        self.assertTrue(self.cli('kb', 'insight', '--file', notes)['reused'])
        results = self.cli('kb', 'brief', '--project', '教学号', '--query', '速度 开头')
        self.assertEqual(1, len(results['results']))
        self.assertEqual({'approved', 'rejected'}, {x['kind'] for x in results['feedback']})
        style = self.cli('kb', 'style', '--project', '教学号')
        self.assertEqual({'保留反问', '少做空洞总结'}, {row['point'] for row in style['items']})
        self.assertFalse(self.cli('kb', 'style', '--project', '其他项目')['items'])
        self.assertFalse(self.cli('kb', 'style', '--project', '教学号', '--task', done['id'])['items'])
        self.assertEqual([], self.cli('kb', 'brief', '--project', '其他项目', '--query', '速度')['results'])
        self.assertFalse(self.cli('kb', 'brief', '--task', done['id'], '--project', '教学号', '--query', '速度')['results'])
        followup = self.cli('prepare', '--text', self.text('next.txt', '第二集讲精度'), '--query', '速度')
        self.assertGreaterEqual(len(followup['brief']['results']), 1)
        self.assertEqual(2, len(followup['brief']['feedback']))
        note['notes'][0]['quote'] = '原文没有这句话'
        write_json(notes, note)
        self.assertIn('摘录', self.cli('kb', 'insight', '--file', notes, success=False)['error'])
        self.cli('kb', 'pause', 'collection')
        self.assertIn('暂停', self.cli('kb', 'insight', '--file', notes, success=False)['error'])
        self.cli('kb', 'module', 'work', '--off')
        self.assertEqual('work_disabled', self.cli('kb', 'brief', '--query', '速度')['status'])

    def test_partial_batch_keeps_order_and_rejects_stale_evidence(self):
        paths = [self.text('one.txt', '先看正文。'), self.text('two.txt', '再看结尾。')]
        first = self.cli('prepare', '--text', *paths)
        run = self.root / 'runs' / first['id']
        task = read_json(run / 'task.json')
        task.update(status='incomplete', failures=[{'number': 2, 'stage': 'acquisition', 'error': '缺少中段'}])
        task['results'][1]['number'] = 3
        write_json(run / 'task.json', task)
        self.save_form(first)
        self.assertIn('改变', self.finish(first, success=False)['error'])
        revision = self.cli('prepare', '--task', first['id'], '--cached-only')
        self.assertEqual('prepared_with_gaps', revision['status'])
        form = self.save_form(revision)
        changed = read_json(form)
        changed['items'].reverse()
        write_json(form, changed)
        self.assertIn('原始顺序', self.finish(revision, success=False)['error'])
        changed['items'].reverse()
        write_json(form, changed)
        done = self.finish(revision, success=False)
        self.assertEqual([1, 3], done['coverage']['numbers'])
        self.assertFalse(done['review_completed'])
        self.assertEqual(2, done['coverage']['gaps'][0]['number'])
        data = (self.root / done['delivery']['file']).read_text(encoding='utf-8-sig').strip()
        self.assertEqual('1.先看正文。\n\n3.再看结尾。', data)
        self.assertEqual([digest(p) for p in paths], [digest(self.root / r['source']) for r in revision['items']])

    def test_late_finish_does_not_replace_newer_spoken_delivery(self):
        prepared = self.cli('prepare', '--text', self.text('input.txt', '原文保留。'))
        self.save_form(prepared)
        first = self.finish(prepared)
        spoken = self.text('spoken.txt', '这是口播成稿。')
        self.cli('register-spoken', first['id'], '--file', spoken, '--evidence', '把这段文字改成口播')
        published = self.cli('deliver', first['id'], '--kind', 'spoken')
        again = self.finish(prepared)
        self.assertEqual(first['delivery'], again['delivery'])
        self.assertEqual(published['delivery'], workflow.load(first['id'], self.root)['delivery'])

    def test_no_save_persists_across_resumption_and_projects_check_revision(self):
        project = [{'word': 'Lunaria', 'aliases': ['Lunaro'], 'provenance': 'user', 'evidence': '名称表已确认'}]
        created = self.add_project('实验', ['项目样例'], project)
        update = self.root / 'terms.json'
        data = read_json(update)
        data['keywords'].append('软件演示')
        write_json(update, data)
        self.assertIn('expected_revision', self.cli('lexicon', 'project', '--file', update, success=False)['error'])
        data['expected_revision'] = created['revision']
        write_json(update, data)
        self.assertEqual('saved', self.cli('lexicon', 'project', '--file', update)['status'])
        first = self.cli('prepare', '--text', self.text('source.txt', '软件演示，项目样例 Lunaro。'), '--no-save')
        again = self.cli('prepare', '--task', first['id'], '--cached-only')
        self.assertEqual('实验', again['items'][0]['project']['name'])
        self.assertTrue(again['no_save'])
        self.assertEqual(1, again['items'][0]['priorities']['high'])
        self.save_form(again)
        done = self.finish(again)
        self.assertEqual('skipped', done['learning']['status'])
        self.assertFalse((self.root / '.local/lexicon/state.json').exists())

    def test_project_learning_needs_multiple_independent_items_and_does_not_escape(self):
        self.add_project('设计', ['软件演示'], [])
        for index in range(3):
            sample = self.text(str(index) + '.txt', f'今天用 CloudLesss 做第 {index} 次演示。')
            prepared = self.cli('prepare', '--text', sample, '--project', '设计')
            if index:
                report = read_json((self.root / prepared['items'][0]['suspects']).with_suffix('.json'))
                self.assertEqual('low' if index == 1 else 'high', report['items'][0]['priority'])
                self.assertEqual(index, report['items'][0]['candidates'][0]['independent_items'])
            draft = self.root / prepared['items'][0]['draft']
            draft.write_text(draft.read_text(encoding='utf-8').replace('CloudLesss', 'CloudLess'), encoding='utf-8')
            self.save_form(prepared, basis='对照用户提供的产品拼写。')
            self.assertEqual('saved', self.finish(prepared)['learning']['status'])
        other = self.cli('prepare', '--text', self.text('outside.txt', '另一个人提到了 CloudLesss。'))
        self.assertEqual(0, other['items'][0]['hint_count'])
        self.assertEqual({}, read_json(self.root / '.local/lexicon/state.json')['words'])

    def test_authorized_spoken_retrieval_excludes_current_task_and_protected_materials(self):
        self.root = self.root / 'workspace'
        self.root.mkdir()
        vault = self.root.parent / 'knowledge'
        self.cli('kb', 'enable', '--scope', 'workspace', '--create', '--vault', vault,
                 '--focus', 'work', '--evidence', '隔离测试已授权工作方向')
        prep = self.cli('prepare', '--text', self.text('original.txt', '今天的练习开始了。'))
        self.save_form(prep)
        self.finish(prep)
        new_file = self.text('spoken.txt', '把刚才卡住的地方拆开，再试一次。')
        self.cli('register-spoken', prep['id'], '--file', new_file, '--evidence', '剪短口播')
        self.cli('deliver', prep['id'], '--kind', 'spoken')
        receipt = self.cli('kb', 'collect', prep['id'], '--module', 'work')
        self.assertEqual('saved', receipt['status'])
        brief = self.cli('kb', 'brief', '--query', '卡住的地方')
        self.assertEqual('draft', brief['results'][0]['role'])
        self.assertEqual(prep['id'], brief['results'][0]['source_task'])
        self.assertEqual([], self.cli('kb', 'brief', '--query', '卡住的地方', '--task', prep['id'])['results'])
        before = digest(vault / 'index.md')
        private = self.cli('prepare', '--text', self.text('skip.txt', '这是未授权的片段。'), '--no-save')
        self.save_form(private)
        self.assertEqual('not_saved', self.finish(private, '--collect', 'work')['saving']['status'])
        self.cli('kb', 'collect', private['id'], '--module', 'work', success=False)
        self.assertEqual(before, digest(vault / 'index.md'))
        self.assertFalse(self.cli('kb', 'brief', '--query', '未授权的片段')['results'])

    def test_image_post_to_research_and_measured_metrics(self):
        from douyin_text import catalog, creator, creator_review
        self.root = self.root / 'workspace'
        self.root.mkdir()
        vault = self.root.parent / 'knowledge'
        self.cli('kb', 'enable', '--scope', 'workspace', '--create', '--vault', vault,
                 '--focus', 'work', '--evidence', '测试环境的研究笔记')
        task_id = creator.plan('https://www.douyin.com/user/testfixture', images=True, root=self.root)['task']
        item = catalog.normalize_post({'aweme_id': '1001', 'create_time': 1722000000,
            'author': {'nickname': '练习册'}, 'desc': '平静蓝色练习',
            'statistics': {'digg_count': 38}, 'images': [{'uri': 'blue', 'url_list': []}]})
        task = creator.load(task_id, self.root)
        run = self.root / 'runs' / task_id
        picture = self.root / 'blue.ppm'
        picture.write_bytes(b'P6\n16 16\n255\n' + bytes([0, 0, 255])*256)
        write_json(run / 'catalog.json', {'posts': [item]})
        task.update(status='awaiting_visual_analysis', discovery={'complete': False, 'pages': 1})
        task['items'][item['id']] = {'speech': {'status': 'not_applicable'}, 'media': {'complete': True,
            'kind': 'images', 'images': [{'index': 1, 'file': picture.name, 'sha256': digest(picture)}]}}
        creator.save(task, self.root)
        ready = creator_review.prepare(task_id, cached_only=True, root=self.root)
        self.assertFalse(ready['preparation']['cloud_asr_called'])
        claimed = creator_review.claim(task_id, 'fixture', root=self.root)['packet']
        packet = read_json(self.root / claimed['file'])
        source = packet['items'][0]
        self.assertEqual('images', source['kind'])
        self.assertEqual('', source['transcript'])
        path = self.root / source['images'][0]['file']
        self.assertEqual(bytes([0, 0, 255])*256, path.read_bytes().split(b'\n', 3)[-1])
        answer = run / 'blue-check.json'
        write_json(answer, {'packet': packet['id'], 'items': [{'id': source['id'],
            'basis_sha256': source['basis_sha256'], 'review': {'read_full_transcript': True,
            'text': '', 'corrections': [], 'unresolved': [], 'viewed_images': [picture.name]},
            'analysis': {'category': '色彩', 'topic': '单色', 'angle': '练习', 'summary': '整张图以蓝色呈现',
                         'opening': '直接展示', 'format': '图文',
                         'evidence': [{'kind': 'frame', 'file': picture.name}]}}]})
        creator_review.record(task_id, answer, 'fixture', root=self.root)
        notes = self.root / 'notes.json'
        payload = {'task': task_id, 'project': '配色', 'title': '蓝色练习', 'notes': [
            {'kind': 'visual', 'source': item['id'], 'quote': '整张图以蓝色呈现', 'text': '纯色画面'},
            {'kind': 'performance', 'source': item['id'], 'quote': '单色', 'metric': 'play_count',
             'text': '记录这张图片的表现'}]}
        write_json(notes, payload)
        self.assertIn('统计', self.cli('kb', 'insight', '--file', notes, success=False)['error'])
        payload['notes'][1]['metric'] = 'digg_count'
        write_json(notes, payload)
        receipt = self.cli('kb', 'insight', '--file', notes)
        self.assertEqual('saved', receipt['status'])
        self.assertIn('样本', receipt['coverage'])
        found = self.cli('kb', 'brief', '--query', '纯色画面', '--project', '配色')
        body = Path(found['results'][0]['file']).read_text(encoding='utf-8-sig')
        self.assertIn('digg_count = 38', body)
        self.assertIn(item['observed_at'], body)
        picture.write_bytes(b'changed')
        self.cli('kb', 'insight', '--file', notes, success=False)

    def test_opt_out_after_preparation_and_existing_failed_task(self):
        self.root = self.root / 'workspace'
        self.root.mkdir()
        self.cli('kb', 'enable', '--scope', 'workspace', '--create', '--vault', self.root.parent / 'vault',
                 '--focus', 'work', '--evidence', '隔离工作资料')
        prep = self.cli('prepare', '--text', self.text('before.txt', '这段内容只用一次。'))
        self.cli('kb', 'skip-task', prep['id'])
        self.save_form(prep)
        receipt = self.finish(prep, '--collect', 'work')
        self.assertEqual('not_saved', receipt['saving']['status'])
        self.assertEqual('skipped', receipt['learning']['status'])
        self.assertFalse((self.root / '.local/lexicon/state.json').exists())
        task_id = prep['id']
        path = self.root / 'runs' / task_id / 'task.json'
        data = read_json(path)
        data.update(status='failed', failures=[{'number': 1, 'error': '无可用正文'}], results=[])
        write_json(path, data)
        failure = self.cli('prepare', '--task', task_id, '--cached-only', success=False)
        self.assertEqual('failed', failure['status'])
        self.assertEqual(data['failures'], failure['failures'])
        self.assertIn('show', failure['tell_user'])

    def test_revision_exposes_separate_manual_edits_and_preserves_prior_artifacts(self):
        prep = self.cli('prepare', '--text', self.text('old.txt', '先展示功能。'))
        self.save_form(prep)
        initial = self.finish(prep)
        draft = self.root / prep['items'][0]['draft']
        delivery = self.root / initial['delivery']['file']
        draft.write_text('先展示手改的功能。', encoding='utf-8')
        delivery.write_text('1.先演示我最常用的功能。', encoding='utf-8')
        status = self.cli('prepare', '--task', prep['id'])
        self.assertIsNone(status['delivery'])
        self.assertEqual('edited', status['working_content'][0]['state'])
        self.assertEqual(digest(delivery), status['edited_delivery']['sha256'])
        rev = self.cli('prepare', '--task', prep['id'], '--revise', '--cached-only', '--no-save')
        self.assertTrue(rev['no_save'])
        self.assertEqual(status['edited_delivery'], rev['edited_delivery'])
        revised = self.root / rev['items'][0]['draft']
        self.assertEqual(draft.read_bytes(), revised.read_bytes())
        self.assertEqual('先展示功能。', (self.root / rev['items'][0]['prior']['snapshot_file']).read_text(encoding='utf-8-sig'))
        revised.write_text('先演示我最常用的手改功能。', encoding='utf-8')
        self.save_form(rev, basis='核对两份手改')
        before = [digest(p) for p in (draft, delivery)]
        done = self.finish(rev)
        self.assertEqual('skipped', done['learning']['status'])
        self.assertEqual(before, [digest(p) for p in (draft, delivery)])
        self.assertNotEqual(initial['delivery']['file'], done['delivery']['file'])
