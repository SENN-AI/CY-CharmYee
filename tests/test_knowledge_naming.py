"""Real Markdown, local vaults and the external-writer handoff, all in temporary directories."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from support import SKILL_ROOT, write_json
from douyin_text import content, creative, personal_vault as kb, vault, workflow
from douyin_text.common import digest
from douyin_text.knowledge_naming import page_title, prepare_page


class NamingTests(unittest.TestCase):
    def test_subject_and_topic_are_specific_and_not_repeated(self):
        for kind, subject, topic, expected in [
            ('project', '星环计划', '排班表', '星环计划：排班表'),
            ('project', '星环计划', '星环计划 调度：排班表', '星环计划 调度：排班表'),
            ('tool', '画板工具', '画板工具: 批量导出图标', '画板工具：批量导出图标'),
            ('method', '图片失真', '校准导出分辨率', '图片失真：校准导出分辨率'),
            ('sop', '设备巡检 SOP', '设备巡检 SOP：夜班交接', '设备巡检 SOP：夜班交接'),
            ('sop', '设备巡检', '夜班交接', '设备巡检 SOP：夜班交接'),
        ]:
            with self.subTest(kind=kind, topic=topic):
                naming = dict(kind=kind, subject=subject)
                self.assertEqual(expected, page_title(topic, naming))
                self.assertEqual(expected, page_title(expected, naming))

    def test_fixed_pages_and_existing_clear_titles(self):
        for title in ('2025-03-01 晨会', '实验日记', '00 项目导航', '历史原稿', '总目录', '索引'):
            self.assertEqual(title, page_title(title, project='临时项目'))
        self.assertEqual('三种设置', page_title('三种设置', {'kind': 'preserve'}, project='工具名'))
        self.assertEqual('面板：重置布局', page_title('  面板 :  重置布局  '))
        self.assertEqual('重置布局', page_title('重置布局.md'))

    def test_portable_names_and_missing_context(self):
        self.assertEqual('材料-CON', page_title('CON'))
        self.assertEqual('材料-aux.txt', page_title('aux.txt'))
        self.assertNotRegex(page_title('甲/乙:*?"<>|[示例]'), r'[\\/:*?"<>|\[\]]')
        self.assertLessEqual(len((page_title('🔧' * 100) + '.md').encode()), 255)
        for title in ('', '未命名', '笔记', 'https://example.org/page', '/home/example/doc', 'D:\\example\\notes'):
            with self.assertRaises(ValueError):
                page_title(title)
        with self.assertRaises(ValueError):
            page_title('流程', {'kind': 'sop'})

    def test_body_code_blocks_and_metadata_are_not_headings(self):
        prefix = '\ufeff---\r\ntags: [one]\r\n---\r\n'
        body = '```sh\r\n# 保留示例\r\n```\r\n'
        name, copy = prepare_page((prefix + body).encode(), fallback='示例说明')
        self.assertEqual('示例说明', name)
        self.assertEqual(prefix + '# 示例说明\r\n\r\n' + body, copy.decode())
        with self.assertRaisesRegex(ValueError, '元数据'):
            prepare_page(b'---\nkey: 1\n# heading')

    def test_explicit_leading_pairs_do_not_override_clear_headings(self):
        for key, detail, expected in [
            ('项目', '主题', '实验室：夜间巡检'),
            ('工具', '用途', '实验室：夜间巡检'),
            ('流程', '适用场景', '实验室 SOP：夜间巡检'),
            ('问题', '解决方法', '实验室：夜间巡检'),
        ]:
            body = f'\n\n{key}：实验室\n{detail}: 夜间巡检\n其他正文'
            title, data = prepare_page(('# 笔记' + body).encode())
            self.assertEqual(expected, title)
            self.assertEqual('# ' + title + body, data.decode())
            self.assertEqual('原本清晰的标题', prepare_page(('# 原本清晰的标题' + body).encode())[0])


class NamingFlowTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.root, self.vault = base / 'workspace', base / 'vault'
        self.root.mkdir()
        previous = os.environ.copy()
        for key, value in [('CY_LEXICON_OFFLINE', '1'), ('CY_MODEL_DIR', str(base / 'models')),
                           ('CY_STATE_DIR', str(base / 'state'))]:
            if key in previous:
                self.addCleanup(os.environ.__setitem__, key, previous[key])
            else:
                self.addCleanup(os.environ.pop, key, None)
            os.environ[key] = value
        self.source = self.root / 'page.md'
        self.body = '\ufeff---\r\ntags: [lab]\r\n---\r\n# 笔记\r\n\r\n图标导出步骤。\r\n'.encode()
        self.source.write_bytes(self.body)
        self.row = dict(source='page.md', target='学习/实验室/', role='learning', sources=['原始讲义'],
                        naming=dict(kind='tool', subject='画板工具', topic='批量导出图标'))
        self.manifest = dict(task='lab', module='learning', files=[self.row])
        self.target = self.vault / '学习/实验室/画板工具：批量导出图标.md'

    def enable(self):
        kb.enable(self.root, vault=self.vault, create=True, evidence='启用隔离测试库')

    def cli(self, *args):
        run = subprocess.run([sys.executable, '-B', '-X', 'utf8', str(SKILL_ROOT / 'scripts/brain.py'),
                              '--workspace', str(self.root), *args], capture_output=True, timeout=30)
        self.assertEqual(0, run.returncode, run.stdout.decode() + run.stderr.decode())
        return json.loads(run.stdout.decode('utf-8-sig'))

    def test_name_preview_does_not_enroll_or_refresh_library(self):
        before = list(self.root.rglob('*'))
        result = self.cli('kb', 'name', '--subject', '设备巡检', '--kind', 'sop', '--topic', '交接')
        self.assertEqual('设备巡检 SOP：交接', result['title'])
        self.assertEqual(result['title'] + '.md', result['filename'])
        self.assertEqual(before, list(self.root.rglob('*')))

    def test_stage_snapshot_index_repeat_and_conflict(self):
        self.enable()
        write_json(self.root / 'manifest.json', self.manifest)
        pending = self.cli('kb', 'stage', '--manifest', 'manifest.json', '--prepare-only')
        self.assertEqual(self.body, self.source.read_bytes())
        self.assertFalse(self.target.exists())
        self.assertEqual(self.target.name, Path(pending['files'][0]['target']).name)
        self.source.write_text('后续编辑', encoding='utf-8')
        result = self.cli('kb', 'apply', pending['id'])
        self.assertEqual('saved', result['status'])
        expected = self.body.replace('笔记'.encode(), self.target.stem.encode())
        self.assertEqual(expected, self.target.read_bytes())
        self.assertIn(self.target, kb.indexed_files(self.vault))
        for query in (self.target.stem, '画板工具 导出图标'):
            hits = self.cli('search', query, '--read-only')
            self.assertEqual(self.target, Path(hits['results'][0]['file']))
        self.source.write_bytes(self.body)
        self.assertTrue(kb.stage(self.manifest, self.root)['reused'])
        self.source.write_text('# 新材料\n正文不同', encoding='utf-8')
        changed = kb.stage(self.manifest, self.root)
        self.assertEqual('pending', kb.apply(changed['id'], self.root)['status'])
        self.assertEqual(expected, self.target.read_bytes())

    def test_verified_pre_upgrade_page_is_reused_without_renaming(self):
        self.enable()
        legacy = '学习/旧名.md'
        saved = kb.stage({**self.manifest, 'files': [{**self.row, 'target': legacy}]}, self.root)
        self.assertEqual('saved', kb.apply(saved['id'], self.root)['status'])
        repeated = kb.stage(self.manifest, self.root)
        self.assertTrue(repeated['reused'])
        self.assertEqual(legacy, repeated['current_files'][0]['target'])
        self.assertEqual(self.body, (self.vault / legacy).read_bytes())
        self.assertFalse(self.target.exists())

    def test_explicit_target_and_update_keep_path_and_original_bytes(self):
        self.enable()
        self.row.update(target='学习/手册.md')
        saved = kb.stage(self.manifest, self.root)
        self.assertEqual('saved', kb.apply(saved['id'], self.root)['status'])
        path = self.vault / self.row['target']
        self.assertEqual(self.body, path.read_bytes())
        self.row.update(expected_sha256=digest(path))
        self.source.write_text('# 另一标题\n新内容', encoding='utf-8')
        updated = kb.stage(self.manifest, self.root)
        self.assertEqual('saved', kb.apply(updated['id'], self.root)['status'])
        self.assertEqual(self.source.read_bytes(), path.read_bytes())
        self.assertFalse(self.target.exists())

    def test_reject_scope_violations_before_writing(self):
        self.enable()
        for change in (dict(role='source'), dict(target='../'), dict(target='工作/'), dict(target='个人/档案/'),
                       dict(target='生活/个人档案/'), dict(expected_sha256='a' * 64)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                kb.stage({**self.manifest, 'files': [{**self.row, **change}]}, self.root)
        with self.assertRaisesRegex(ValueError, '重复'):
            kb.stage({**self.manifest, 'files': [self.row, self.row]}, self.root)
        kb.configure(self.root, pause='collection')
        with self.assertRaisesRegex(ValueError, '暂停'):
            kb.stage(self.manifest, self.root)
        self.assertEqual([], kb.transactions(self.root))

    def test_no_placeholder_when_topic_is_missing(self):
        self.enable()
        self.row.pop('naming')
        with self.assertRaisesRegex(ValueError, '具体主题'):
            kb.stage(self.manifest, self.root)
        self.assertFalse(kb.transactions(self.root))
        self.row.update(title='图标导出', project='实验画板')
        entry = kb.stage(self.manifest, self.root)
        self.assertEqual('学习/实验室/实验画板：图标导出.md', entry['files'][0]['target'])

    def test_custom_external_library_gets_proposal_only(self):
        self.vault.mkdir()
        (self.vault / 'index.md').write_text('# 文档', encoding='utf-8')
        kb.enable(self.root, vault=self.vault, evidence='接入隔离库')
        self.row.update(target='自选区域/新目录/')
        staged = kb.stage(self.manifest, self.root)
        self.assertEqual('自选区域/新目录/' + self.target.name, staged['files'][0]['target'])
        self.assertEqual('awaiting_target_writer', kb.apply(staged['id'], self.root)['status'])
        self.assertFalse((self.vault / '自选区域').exists())

    def task(self, purpose):
        self.enable()
        source = self.root.parent / '字幕布局.txt'
        source.write_text('先检查字幕间距。', encoding='utf-8')
        task_id = content.plan_text(source, self.root)['id']
        workflow.confirm(task_id, purpose, '处理讲义', instruction='提炼做法', root=self.root)
        workflow.run(task_id, self.root)
        review = self.root / 'review.txt'
        review.write_bytes(source.read_bytes())
        content.register_content(task_id, [review], 'review', self.root)
        return task_id

    def test_collection_and_creative_notes_use_readable_names(self):
        task = self.task('analyze')
        self.source.write_text('# 分析\n先检查字幕间距。', encoding='utf-8')
        workflow.finish_analysis(task, self.source, self.root)
        record = kb.collect(task, 'work', self.root)
        self.assertEqual('saved', record['status'])
        self.assertEqual(['原文留底.md', '校对逐字稿.md', '字幕布局：内容分析.md'],
                         [Path(row['target']).name for row in record['files']])
        self.assertEqual('# 分析\n先检查字幕间距。', self.source.read_text(encoding='utf-8'))
        self.assertTrue(kb.collect(task, 'work', self.root)['reused'])
        write_json(self.root / 'notes.json', dict(task=task, project='星环计划', title='字幕排版', notes=[
            dict(kind='method', source='review:1', quote='字幕间距', text='检查间距')]))
        result = creative.save('notes.json', False, self.root)
        page = self.vault / result['files'][0]['target']
        self.assertEqual('星环计划：字幕排版.md', page.name)
        self.assertEqual('# ' + page.stem, page.read_text(encoding='utf-8').splitlines()[0])
        self.assertTrue(creative.save('notes.json', False, self.root)['reused'])

    def test_compile_directory_uses_heading_and_keeps_frozen_handoff(self):
        task = self.task('compile')
        content.archive(task, self.root)
        self.source.write_text('# 字幕布局: 间距检查\n步骤。', encoding='utf-8')
        args = ('publish', task, '--stage-only', '--page', 'page.md', '--target', '学习/讲义/', '--expected-sha256', '-')
        result = self.cli(*args)
        self.assertEqual('awaiting_target_writer', result['status'])
        page = result['files'][-1]
        self.assertEqual('学习/讲义/字幕布局：间距检查.md', page['target'])
        self.assertEqual('# 字幕布局：间距检查\n步骤。', (Path(result['manifest']).parent / page['source']).read_text(encoding='utf-8'))
        self.assertFalse((self.vault / page['target']).exists())
        self.assertEqual(result['manifest_sha256'], self.cli(*args)['manifest_sha256'])
