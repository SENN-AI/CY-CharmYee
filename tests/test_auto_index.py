"""Exercise opt-in discovery through the real shared entrypoint in separate processes."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from support import SKILL_ROOT
from douyin_text import auto_index
from douyin_text import personal_vault as kb
from douyin_text.common import write_json


class AutoIndexTests(unittest.TestCase):
    def setUp(self):
        area = tempfile.TemporaryDirectory()
        self.addCleanup(area.cleanup)
        self.base = Path(area.name).resolve()
        self.root = self.base / '工作区'
        self.vault = self.base / '现有库'
        self.folder = self.vault / '技术 资料'
        self.folder.mkdir(parents=True)
        self.index = self.vault / 'index.md'
        self.header = '# 我的目录\n\n保留人工说明\n'
        self.index.write_bytes((self.header + '<!-- cy-search:' + hashlib.sha256(b'').hexdigest() + ' -->\n').encode())
        kb.enable(self.root, vault=self.vault, evidence='只查已有笔记')
        kb.configure(self.root, pause='collection')
        kb.configure(self.root, pause='interview')
        self.settings = kb.home(self.root) / 'auto-index.json'
        self.cache = kb.home(self.root) / 'auto-index-cache.json'
        self.options = {'vault_root': str(self.vault), 'folders': {'技术 资料': 'learning'},
                        'exclude_path': '私人|附件', 'exclude_text': '保密内容'}
        write_json(self.settings, self.options)

    def run_cli(self, *args, error=False):
        env = dict(os.environ, CY_STATE_DIR=str(self.base / '隔离状态'), CY_UPDATE_CHECK='0')
        result = subprocess.run([sys.executable, '-B', '-X', 'utf8', SKILL_ROOT / 'scripts/brain.py',
                                 '--workspace', self.root, *args], cwd=self.base, capture_output=True, env=env, timeout=20)
        self.assertEqual(int(error), result.returncode, result.stdout[:300] + result.stderr[:300])
        return json.loads(result.stdout)

    def cached(self):
        uri = (self.root / '.local/search.sqlite').as_uri() + '?mode=ro'
        with closing(sqlite3.connect(uri, uri=True)) as db:
            return {Path(path): text for path, text in db.execute("SELECT file, body FROM documents WHERE kind='knowledge'")}

    def test_edited_note_can_be_read_but_a_replacement_is_rejected(self):
        note = self.folder / '原笔记.md'
        note.write_text('初稿', encoding='utf-8')
        note.write_text('二稿', encoding='utf-8')
        info = note.lstat()
        stamp = auto_index._stamp(info)
        reject = re.compile('保密内容')
        self.assertTrue(auto_index._eligible(note, stamp, reject))
        other = self.folder / '替换.md'
        other.write_text('三稿', encoding='utf-8')
        os.utime(other, ns=(info.st_atime_ns, info.st_mtime_ns))
        other.replace(note)
        with self.assertRaisesRegex(ValueError, '笔记在检查时已变化'):
            auto_index._eligible(note, stamp, reject)

    def test_new_edit_rename_remove_and_noop_across_calls(self):
        state = (kb.home(self.root) / 'state.json').read_bytes()
        self.run_cli('kb', 'status')
        self.assertEqual({}, self.cached())
        folder = self.folder / '专题 [A]'
        folder.mkdir()
        file = folder / "测试 (1) %20#稿.md"
        file.write_text('新笔记甲', encoding='utf-8')
        self.run_cli('kb', 'status')
        self.assertEqual({file: '新笔记甲'}, self.cached())
        self.assertEqual({file}, kb.indexed_files(self.vault))
        self.assertTrue(self.index.read_text(encoding='utf-8').startswith(self.header))
        stamps = [p.stat().st_mtime_ns for p in (self.index, self.cache)]
        found = self.run_cli('search', '新笔记甲', '--kind', 'knowledge')
        self.assertEqual(1, found['total'])
        self.assertEqual(0, found['index']['updated'])
        self.assertEqual(stamps, [p.stat().st_mtime_ns for p in (self.index, self.cache)])
        file.write_text('新笔记乙', encoding='utf-8')
        ctx = self.run_cli('kb', 'context', '--query', '新笔记乙')
        self.assertFalse(ctx['save_this_task'])
        self.assertEqual(str(file), ctx['matches'][0]['file'])
        self.assertEqual(stamps[0], self.index.stat().st_mtime_ns)
        renamed = file.rename(self.folder / '另一个标题.md')
        self.run_cli('kb', 'status')
        self.assertEqual({renamed: '新笔记乙'}, self.cached())
        renamed.unlink()
        self.run_cli('kb', 'status')
        self.assertEqual({}, self.cached())
        self.assertEqual(set(), kb.indexed_files(self.vault))
        self.assertEqual(state, (kb.home(self.root) / 'state.json').read_bytes())
        self.assertEqual([], kb.transactions(self.root))

    def test_privacy_changes_and_disabled_direction(self):
        for name in ('私人/不查.md', '附件/资料.md', '.trash/旧文.md', '.隐藏.md', '测试.txt'):
            file = self.folder / name
            file.parent.mkdir(exist_ok=True)
            file.write_text('不可见', encoding='utf-8')
        outside = self.vault / '其他.md'
        outside.write_text('不可见', encoding='utf-8')
        (self.folder / '别名.md').hardlink_to(outside)
        if os.name != 'nt':
            (self.folder / '外链.md').symlink_to(outside)
            (self.folder / '循环').symlink_to(self.vault, target_is_directory=True)
        note = self.folder / '资料.md'
        note.write_text('普通内容', encoding='utf-8')
        self.run_cli('kb', 'status')
        self.assertEqual({note: '普通内容'}, self.cached())
        note.write_text('保密内容', encoding='utf-8')
        self.run_cli('kb', 'status')
        self.assertEqual({}, self.cached())
        self.assertEqual(set(), kb.indexed_files(self.vault))
        note.write_text('重新公开', encoding='utf-8')
        kb.configure(self.root, disable_module='learning')
        self.run_cli('kb', 'status')
        self.assertEqual({}, self.cached())
        self.assertEqual(set(), kb.indexed_files(self.vault))
        kb.configure(self.root, module='learning', evidence='恢复学习资料检索')
        self.run_cli('kb', 'status')
        self.assertEqual({note: '重新公开'}, self.cached())
        write_json(self.settings, {**self.options, 'exclude_text': '重新公开'})
        self.run_cli('kb', 'status')
        self.assertEqual({}, self.cached())

    def test_no_opt_in_foreign_root_traversal_and_manual_changes(self):
        initial = self.index.read_bytes()
        (self.folder / '新增.md').write_text('测试内容', encoding='utf-8')
        self.settings.unlink()
        self.run_cli('kb', 'status')
        self.assertFalse(self.cache.exists())
        self.assertEqual(initial, self.index.read_bytes())
        for changed in ({'vault_root': str(self.base)}, {'folders': {'../': 'learning'}}, {'exclude_text': '['}):
            write_json(self.settings, {**self.options, **changed})
            self.run_cli('kb', 'status', error=True)
            self.assertEqual(initial, self.index.read_bytes())
        write_json(self.settings, self.options)
        self.run_cli('kb', 'status')
        manual = self.index.read_bytes() + b'additional notes\n'
        self.index.write_bytes(manual)
        self.run_cli('kb', 'status', error=True)
        self.assertEqual(manual, self.index.read_bytes())

    def test_exact_title_and_filename_precede_limit_and_keep_ambiguity(self):
        for n in range(15):
            (self.folder / f'入口{n}.md').write_text('查找 搜索方法 方法原稿', encoding='utf-8')
        page = self.folder / '方法原稿.md'
        page.write_text('# 搜索方法\n' + '详细背景。' * 1500, encoding='utf-8')
        for query in ('搜索方法', '方法原稿', '方法原稿.md'):
            row = self.run_cli('search', query, '--limit', '1')['results'][0]
            self.assertEqual(str(page), row['file'])
            self.assertEqual('learning', row['source']['domain'])
        duplicate = self.folder / '另一页.md'
        duplicate.write_text('# 搜索方法\n其他内容。', encoding='utf-8')
        report = self.run_cli('search', '搜索方法', '--limit', '2')
        self.assertEqual({str(page), str(duplicate)}, {v['file'] for v in report['results']})
        self.assertEqual(2, report['results'][0]['exact_matches'])
        self.assertIn('同名', report['tell_user'])

    def test_all_terms_in_a_knowledge_title_rank_before_body_mentions(self):
        page = self.folder / 'Spring：缓存失效排查.md'
        page.write_text('# 缓存策略与性能诊断\n' + '分析步骤。' * 400, encoding='utf-8')
        (self.folder / 'Spring 指南.md').write_text('# Spring 指南\n' + 'Spring 缓存失效 性能诊断 缓存策略\n' * 30,
                                                   encoding='utf-8')
        for query in ('spring 缓存失效', '性能诊断 缓存策略', '缓存 Spring'):
            for flags in ((), ('--read-only',)):
                row = self.run_cli('search', query, '--limit', '1', *flags)['results'][0]
                self.assertEqual(str(page), row['file'])
                self.assertNotIn('exact_matches', row)
        exact = self.folder / 'Spring 缓存失效.md'
        exact.write_text('详细分析。' * 2000, encoding='utf-8')
        row = self.run_cli('search', 'spring 缓存失效', '--limit', '1')['results'][0]
        self.assertEqual(str(exact), row['file'])
        self.assertEqual(1, row['exact_matches'])

    def test_resume_never_indexes_notes_or_depends_on_a_healthy_index(self):
        (self.folder / '新增.md').write_text('待索引的记录', encoding='utf-8')
        before = self.index.read_bytes()
        self.assertEqual('not_found', self.run_cli('resume')['status'])
        self.assertEqual(before, self.index.read_bytes())
        self.assertFalse(self.cache.exists())
        self.assertFalse((self.root / '.local/search.sqlite').exists())
        self.index.write_bytes(b'hand edited')
        self.assertEqual('not_found', self.run_cli('resume')['status'])
        self.assertEqual(b'hand edited', self.index.read_bytes())

    def test_read_only_does_not_refresh_index_or_persistent_cache(self):
        def snapshot():
            return {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.base.rglob('*') if p.is_file()}

        page = self.folder / '方法.md'
        page.write_text('测试初稿', encoding='utf-8')
        before = snapshot()
        self.assertEqual(0, self.run_cli('search', '测试初稿', '--read-only')['total'])
        self.assertEqual(before, snapshot())
        self.run_cli('kb', 'status')
        page.write_text('手动修订的正文', encoding='utf-8')
        before = snapshot()
        result = self.run_cli('search', '修订', '--read-only')
        self.assertTrue(result['index']['read_only'])
        self.assertEqual(1, result['total'])
        self.run_cli('search', '修订', '--read-only', '--rebuild', error=True)
        self.run_cli('search', '修订', '--read-only', '--kind', 'reviewed', error=True)
        self.assertEqual(before, snapshot())
        self.assertEqual('测试初稿', self.cached()[page])
        page.write_text('保密内容', encoding='utf-8')
        self.assertEqual(0, self.run_cli('search', '保密', '--read-only')['total'])

    def test_current_entry_is_metadata_only_and_history_is_still_searchable(self):
        nav = self.vault / '00 资料入口.md'
        nav.write_text('# 总导航\n保密内容及未授权的分类名称', encoding='utf-8')
        intro = '原有目录见「00 资料入口」。\n'
        self.index.write_bytes(intro.encode() + self.index.read_bytes())
        old = self.folder / '历史目录.md'
        old.write_text('历史导航，之前的知识库总导航。', encoding='utf-8')
        for query in ('知识库总导航', '当前导航', '资料入口'):
            result = self.run_cli('search', query, '--limit', '1')
            self.assertEqual(str(nav), result['results'][0]['file'])
            self.assertEqual('current_navigation', result['results'][0]['source']['role'])
            self.assertNotIn('未授权', str(result))
        self.assertEqual({old}, set(self.cached()))
        self.assertEqual(0, self.run_cli('search', '未授权')['total'])
        historical = self.run_cli('search', '历史导航')['results'][0]
        self.assertEqual(str(old), historical['file'])
        self.assertEqual('historical_navigation', historical['source']['role'])
        self.assertEqual(str(nav), self.run_cli('kb', 'context', '--query', '当前导航')['matches'][0]['file'])
        self.assertEqual(0, self.run_cli('search', '当前导航', '--kind', 'transcript')['total'])
        write_json(self.settings, {**self.options, 'navigation': '../越界.md'})
        self.run_cli('search', '当前导航', '--read-only', error=True)

    def test_policy_change_without_link_changes_refreshes_domains(self):
        page = self.folder / '研究.md'
        page.write_text('论文关键词', encoding='utf-8')
        self.run_cli('kb', 'status')
        stamp = self.index.stat().st_mtime_ns
        write_json(self.settings, {**self.options, 'folders': {self.folder.name: 'work'}})
        ctx = self.run_cli('kb', 'context', '--query', '论文关键词')
        self.assertEqual('work', ctx['matches'][0]['domain'])
        self.assertEqual(stamp, self.index.stat().st_mtime_ns)
        self.assertEqual('work', self.run_cli('search', '论文关键词')['results'][0]['source']['domain'])
        kb.configure(self.root, disable_module='work')
        self.assertEqual(0, self.run_cli('search', '论文关键词', '--read-only')['total'])
        self.assertEqual(0, self.run_cli('search', '论文关键词')['total'])
        self.assertEqual({}, self.cached())

    def test_nested_mapping_and_links_cannot_reopen_disabled_domain(self):
        from douyin_text import decisions, search
        nested = self.folder / '记录'
        nested.mkdir()
        hidden = nested / '日记.md'
        hidden.write_text('# 个人原文\n<!-- cy-decision: ' + 'a' * 32 + ' -->', encoding='utf-8')
        visible = self.folder / '目录.md'
        visible.write_text('公开说明 [敏感入口](记录/日记.md) [[日记|私人别名]]', encoding='utf-8')
        write_json(self.settings, {**self.options, 'folders': {'技术 资料/记录': 'life', '技术 资料': 'work'}})
        self.assertEqual('life', self.run_cli('search', '个人原文')['results'][0]['source']['domain'])
        self.assertEqual(1, len(decisions.list_decisions(self.root)['needs_correction']))
        kb.configure(self.root, disable_module='life')
        for word in ('个人原文', '敏感入口', '私人别名'):
            self.assertEqual(0, search.query(word, self.root)['total'])
        self.assertEqual([], decisions.list_decisions(self.root)['needs_correction'])
        ctx = self.run_cli('kb', 'context', '--query', '公开说明')
        self.assertIsNone(ctx['profile'])
        self.assertNotIn('敏感入口', str(ctx['matches']))
        self.assertEqual({visible}, set(self.cached()))
        self.assertNotIn('日记', self.index.read_text(encoding='utf-8'))
        kb.configure(self.root, module='life', evidence='重新允许')
        self.assertEqual(1, self.run_cli('search', '敏感入口')['total'])

    def test_read_only_rejects_stale_alias_and_external_target(self):
        page = self.folder / '记录.md'
        page.write_text('旧内容', encoding='utf-8')
        self.run_cli('kb', 'status')
        external = self.base / '其他.md'
        external.write_text('禁止出现', encoding='utf-8')
        page.unlink()
        page.hardlink_to(external)
        self.assertEqual(0, self.run_cli('search', '禁止出现', '--read-only')['total'])
        if os.name != 'nt':
            page.unlink()
            page.symlink_to(external)
            self.assertEqual(0, self.run_cli('search', '禁止出现', '--read-only')['total'])

    def test_explicit_navigation_and_invalid_index_read_only(self):
        nav = self.vault / '首页.md'
        nav.write_text('不得显示的导航正文', encoding='utf-8')
        write_json(self.settings, {**self.options, 'navigation': nav.name})
        result = self.run_cli('search', '当前导航', '--read-only')
        self.assertEqual(str(nav), result['results'][0]['file'])
        self.assertNotIn('不得显示', str(result))
        damaged = self.index.read_bytes() + b'[test](test.md)'
        self.index.write_bytes(damaged)
        self.run_cli('search', '当前导航', '--read-only', error=True)
        self.assertEqual(damaged, self.index.read_bytes())
        self.assertFalse(self.cache.exists())

    def test_creative_reference_is_limited_to_work_mapping(self):
        sub = self.folder / '工作案例'
        sub.mkdir()
        work = sub / '实践.md'
        work.write_text('案例关键词', encoding='utf-8')
        (self.folder / '学习.md').write_text('案例关键词', encoding='utf-8')
        write_json(self.settings, {**self.options, 'folders': {'技术 资料': 'learning', '技术 资料/工作案例': 'work'}})
        for options in ([], ['--library', '技术 资料']):
            result = self.run_cli('kb', 'brief', '--query', '案例关键词', *options)
            self.assertEqual([str(work)], [row['file'] for row in result['results']])

    def test_cli_disable_prunes_local_search_cache_immediately(self):
        (self.folder / '资料.md').write_text('关键词', encoding='utf-8')
        self.run_cli('kb', 'status')
        self.assertEqual(1, len(self.cached()))
        self.run_cli('kb', 'module', 'learning', '--off')
        self.assertEqual({}, self.cached())
        self.assertEqual(set(), kb.indexed_files(self.vault))
