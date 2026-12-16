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
