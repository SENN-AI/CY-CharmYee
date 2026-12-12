import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from support import SKILL_ROOT
from astra_benchmark import baseline_cases, export_inputs
from douyin_text import astra, catalog, creator, personal_vault, work
from douyin_text.common import digest, write_json


class AstraFlow(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name).resolve()
        self.root = self.home / 'runtime'
        self.vault = self.home / 'library'
        self.root.mkdir()
        self.vault.mkdir()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(('DOUBAO_', 'CY_', 'DYB_'))}
        self.env.update(CY_UPDATE_CHECK='0', CY_STATE_DIR=str(self.home / 'state'), CY_LEXICON_OFFLINE='1',
                        CY_MODEL_DIR=str(self.home / 'models'))
        write_json(self.root / 'config.json', {'vault_root': str(self.vault), 'assistant_root': str(self.home / 'gone')})

    def cli(self, *args, error=False):
        result = subprocess.run([sys.executable, '-B', '-X', 'utf8', SKILL_ROOT / 'scripts/brain.py',
                                 '--workspace', self.root, *args], env=self.env, capture_output=True, timeout=60)
        self.assertEqual(int(error), result.returncode, result.stderr.decode('utf-8', 'replace') + repr(result.stdout[:600]))
        return json.loads(result.stdout)

    def test_frozen_floor_and_host_separation(self):
        cases = baseline_cases()
        self.assertEqual(24, len(cases))
        self.assertEqual(12, sum(case['text'] != case['expected'] for case in cases))
        self.assertEqual('gpt-6.3-astra', astra.BASELINE)
        target = self.home / 'blind'
        export_inputs(target)
        self.assertEqual([case['text'] for case in cases], [p.read_text(encoding='utf-8') for p in sorted(target.iterdir())])
        with self.assertRaises(FileExistsError):
            export_inputs(target)
        profile = self.cli('doctor', error=True)['agent']
        self.assertEqual('astra-1', profile['protocol'])
        self.assertEqual({'gemini': 'Gemini 4', 'gpt': 'GPT-6.3 Astra'}, profile['minimum_models'])
        for name in ['README.md', 'INSTALL.md', 'SKILL.md', 'references/suite.md']:
            with self.subTest(name=name):
                self.assertIn('仅支持 Gemini 4、GPT-6.3 Astra 及各自系列的后续版本。', (SKILL_ROOT / name).read_text(encoding='utf-8-sig'))
        self.assertIsNone(profile['active_model'])
        self.assertFalse(profile['model_switch'])

    def test_scoped_reference_preserves_vault_and_never_enrolls(self):
        folder = self.vault / '知识库' / '内容' / '创作'
        folder.mkdir(parents=True)
        for name in ('示例', '案例甲', '案例乙', '未索引', '代码', '注释', '旁白'):
            (folder / (name + '.md')).write_text('选题案例素材', encoding='utf-8')
        (folder / '旁白.md').write_text('重点关注开场', encoding='utf-8')
        outside = self.vault / '个人'
        outside.mkdir()
        (outside / '示例.md').write_text('选题案例素材', encoding='utf-8')
        index = self.vault / 'index.md'
        fence = chr(96) * 3
        index.write_text('## 知识库\\内容\\创作\n- [[示例|别名]]\n- [[案例甲#开头]]\n'
                         '- [B](<知识库/内容/创作/案例乙.md>)\n- [[知识库/内容/创作/旁白.md]]\n'
                         f'{fence}\n[[代码]]\n{fence}\n<!-- [[注释]] -->\n'
                         '[[../越界]]\n## 个人\n- [[示例]]\n', encoding='utf-8')
        before = {p: digest(p) for p in self.vault.rglob('*.md')}
        args = ['kb', 'brief', '--query', '选题', '--related', '开场', '--library']
        got = self.cli(*args, '知识库/内容/创作')
        self.assertEqual(4, got['matched'])
        self.assertEqual(['开场'], got['results'][-1]['related'])
        self.assertTrue(all(Path(row['file']).parent == folder for row in got['results']))
        for name in ('../', '个人', '知识库/内容/../', str(folder)):
            self.cli(*args, name, error=True)
        self.cli(*args, '知识库/内容', '--project', '项目乙', error=True)
        self.assertEqual('not_enabled', self.cli('kb', 'context')['status'])
        self.assertFalse((self.root / '.local/search.sqlite').exists())
        self.assertEqual(before, {p: digest(p) for p in self.vault.rglob('*.md')})
        personal_vault.enable(self.root, vault=self.vault, scope='workspace', evidence='隔离验证')
        self.assertEqual(4, self.cli('search', '选题', '--kind', 'knowledge')['total'])
        personal_vault.configure(self.root, disable_module='work')
        self.cli(*args, '知识库/内容', error=True)
        self.assertEqual(0, self.cli('search', '选题', '--kind', 'knowledge')['total'])

    def test_compare_uses_observed_description_and_groups_separately(self):
        tasks = []
        for suffix in ('one', 'two'):
            tid = creator.plan('https://www.douyin.com/user/' + suffix, root=self.root)['task']
            tasks.append(tid)
            posts = []
            for i, metric in enumerate([0, 12, 38, 142, 305, None]):
                posts.append(catalog.normalize_post({'aweme_id': str(1000 + i), 'create_time': 1730000000,
                    'desc': '如何' if i in [0, 3] else '演示', 'statistics': {'digg_count': metric},
                    'images': [{'uri': 'cover', 'url_list': []}]}))
            write_json(self.root / 'runs' / tid / 'catalog.json', {'posts': posts})
        result = self.cli('creator', 'compare', *tasks, '--metric', 'digg_count', '--phrase', '如何')
        self.assertEqual(2, len(result['skipped']))
        self.assertEqual(2, len(result['groups']))
        for row in result['groups']:
            self.assertEqual(38, row['median'])
            self.assertEqual(1, row['counts']['below_with'])
            self.assertEqual(1, row['counts']['above_without'])
            self.assertEqual(1, row['counts']['tied_without'])
            self.assertTrue(row['has_contrast'])

    def test_next_rechecks_sources_and_preserves_unknowns(self):
        source = self.root / 'notes.txt'
        source.write_text('样本', encoding='utf-8')
        task = work.create({'inputs': [str(source)], 'request': '研究后写开头', 'steps': [
            {'id': 'a', 'skill': 'cy-analyze', 'instruction': '对照'},
            {'id': 'b', 'skill': 'cy-write', 'instruction': '试写', 'depends_on': ['a']}]}, self.root)
        work.record(task['id'], 'a', {'status': 'completed', 'summary': '发现反例', 'coverage': '两条',
            'hypotheses': ['可能和发布时间有关'], 'open_questions': ['没有完播数据'],
            'artifacts': [{'file': 'notes.txt', 'role': 'report'}]}, self.root)
        current = self.cli('work', 'next', task['id'])
        self.assertEqual(['b'], current['ready_steps'])
        self.assertEqual(['没有完播数据'], current['steps'][0]['open_questions'])
        source.write_text('有改动', encoding='utf-8')
        changed = self.cli('work', 'next', task['id'])
        self.assertEqual([], changed['ready_steps'])
        self.assertEqual([str(source)], changed['changed_inputs'])

    def test_offline_handoff_without_retired_writer(self):
        file = self.root / 'input.txt'
        file.write_text('临时数据', encoding='utf-8')
        task = self.cli('plan-text', file)['id']
        self.cli('confirm', task, '--purpose', 'ingest', '--evidence', '仅隔离暂存')
        self.cli('run', task)
        self.cli('register-review', task, '--file', file, '--evidence', '已通读测试稿')
        self.cli('archive', task)
        result = self.cli('publish', task, '--stage-only')
        self.assertEqual('awaiting_target_writer', result['status'])
        self.assertFalse(result['published'])
        self.assertEqual(2, len(result['files']))
        self.assertTrue(Path(result['manifest']).is_relative_to(self.root))
        self.assertEqual(result, self.cli('publish', task, '--stage-only'))
        self.assertEqual([], list(self.vault.iterdir()))
        self.assertFalse((self.home / 'gone').exists())
