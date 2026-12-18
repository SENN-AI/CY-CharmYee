"""Run governance through the real CLI against a private disposable local vault."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from support import SKILL_ROOT, write_json
from douyin_text import auto_index, personal_vault as kb
from douyin_text.common import artifact_lock, read_json


class ExecutionTests(unittest.TestCase):
    evidence = ['--evidence', '测试库授权修改和回滚']
    navigation = ['--navigation-structure']

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.work, self.vault = self.base / '工作区', self.base / '隔离库'
        kb.enable(self.work, vault=self.vault, create=True, evidence='临时测试库')
        self.home = kb.home(self.work)
        self.folder = self.vault / '学习'
        self.main = self.vault / '总目录.md'
        self.main.write_bytes(b'\xef\xbb\xbf# Main\r\n\r\n' + '[[00 目录]]\r\n'.encode())
        self.index = self.vault / 'index.md'
        self.index.write_bytes((auto_index.MARKER + hashlib.sha256(b'').hexdigest() + ' -->\n').encode())
        self.owner = self.folder / '00 目录.md'
        self.owner.write_text('# 目录\n[[操作手册]]', encoding='utf-8')
        self.source = self.folder / '原始记录.md'
        self.source.write_text('保留原始资料', encoding='utf-8')
        self.manual = self.folder / '操作手册.md'
        self.manual.write_text('活的清单在 D:/old/list.md', encoding='utf-8')
        self.policy = self.home / 'auto-index.json'
        write_json(self.policy, dict(vault_root=str(self.vault), folders={'学习': 'learning'},
                                     navigation='总目录.md', exclude_path='私人', exclude_text='机密'))
        auto_index.refresh(self.work)
        kb.configure(self.work, pause='collection')
        self.before = self.snapshot()

    def snapshot(self):
        return {p: p.read_bytes() for p in self.vault.rglob('*') if p.is_file() and p.name != 'work.lock'}

    def command(self, *args, error=False, crash=None):
        # Kill the subprocess after the page was replaced but before its receipt was committed.
        entry = [SKILL_ROOT / 'scripts/brain.py']
        if crash is not None:
            hook = f"""
import json, os, sys, runpy
sys.path.insert(0, {str(SKILL_ROOT / 'scripts')!r})
def interrupt(event, args):
    if event == 'os.rename' and str(args[1]).endswith('journal.json'):
        with open(args[0], encoding='utf-8') as f:
            row = json.load(f)
        if row['pending'] is None and row['count'] == {crash} and row['events']:
            os._exit(73)
sys.addaudithook(interrupt)
runpy.run_path({str(entry[0])!r}, run_name='__main__')
"""
            entry = ['-c', hook]
        result = subprocess.run([sys.executable, '-B', '-X', 'utf8', *entry, '--workspace', self.work,
                                 'kb', 'govern', *args], cwd=self.base, capture_output=True, timeout=30,
                                env=dict(os.environ, CY_STATE_DIR=str(self.base / '状态')))
        self.assertEqual(result.returncode, 73 if crash is not None else int(error),
                         result.stderr or result.stdout[:600])
        if crash is None:
            return json.loads(result.stdout)

    def plan(self):
        data = self.command('plan', *self.navigation)
        self.assertEqual(len(data['plan']['files']), 3)
        self.ident = data['plan_id']
        self.record = self.home / 'governance' / self.ident
        return data['plan']

    def apply(self, **opts):
        return self.command('apply', self.ident, *self.navigation, *self.evidence, **opts)

    def rollback(self, **opts):
        return self.command('rollback', self.ident, *self.evidence, **opts)

    def test_full_cycle_byte_exact_backups_and_no_replay(self):
        plan = self.plan()
        self.assertFalse(self.record.exists())
        self.assertEqual(self.snapshot(), self.before)
        result = self.apply()
        self.assertEqual(result['checks'], dict(pages=3, reachable=3, broken=0))
        self.assertEqual(result['written'], 3)
        self.assertTrue(self.record.is_relative_to(self.work))
        for i, row in enumerate(plan['files']):
            self.assertEqual((self.record / f'{i:04}.original').read_bytes(), self.before[self.vault / row['file']])
        self.assertNotIn(b'\n', self.main.read_bytes().replace(b'\r\n', b''))
        self.assertTrue(self.main.read_bytes().startswith(b'\xef\xbb\xbf'))
        self.assertIn('D:/old/list.md', self.manual.read_text(encoding='utf-8'))
        self.assertEqual(self.command('verify', self.ident)['status'], 'complete')
        self.assertIsNone(self.command('plan', *self.navigation)['plan_id'])
        self.assertEqual(self.apply()['written'], 0)
        self.assertEqual(self.rollback()['written'], 3)
        self.assertEqual(self.rollback()['written'], 0)
        self.apply(error=True)
        self.assertEqual(self.before, self.snapshot())
        self.assertEqual(self.before[self.index], self.index.read_bytes())

    def test_stale_plan_blank_evidence_and_concurrent_owner(self):
        self.plan()
        self.command('apply', self.ident, *self.navigation, '--evidence', ' ', error=True)
        with artifact_lock(self.home / 'control'):
            self.apply(error=True)
        with artifact_lock(self.vault / '.cy-vault-runtime'):
            self.apply(error=True)
        self.assertFalse(self.record.exists())
        self.manual.write_text('人工新版本', encoding='utf-8')
        current = self.snapshot()
        self.apply(error=True)
        self.assertEqual(self.snapshot(), current)
        self.assertFalse(self.record.exists())

    def test_crash_reconciliation_resume_and_rollback_interruption(self):
        self.plan()
        self.apply(crash=2)
        state = read_json(self.record / 'journal.json')
        self.assertEqual((state['count'], state['pending']), (1, 1))
        self.assertEqual(self.command('verify', self.ident)['applied'], 2)
        self.assertEqual(len(list(self.record.glob('*.original'))), 3)
        new = self.command('plan', *self.navigation)
        self.command('apply', new['plan_id'], *self.navigation, *self.evidence, error=True)
        resumed = self.command('resume', self.ident, *self.evidence)
        self.assertEqual(resumed['written'], 1)
        self.rollback(crash=1)
        self.assertEqual(self.command('verify', self.ident)['applied'], 1)
        self.apply(error=True)
        self.assertEqual(self.command('resume', self.ident, *self.evidence)['status'], 'rolled_back')
        self.assertEqual(self.before, self.snapshot())

    def test_partial_rollback_protects_later_edits(self):
        plan = self.plan()
        self.apply(crash=1)
        page = self.vault / plan['files'][0]['file']
        applied = page.read_bytes()
        page.write_bytes(applied + b'\nuser edit')
        current = self.snapshot()
        self.rollback(error=True)
        self.command('resume', self.ident, *self.evidence, error=True)
        self.assertEqual(self.snapshot(), current)
        page.write_bytes(applied)
        self.assertEqual(self.rollback()['written'], 1)
        self.assertEqual(self.before, self.snapshot())

    def test_tampered_backup_journal_and_plan_fail_before_restore(self):
        self.plan()
        self.apply()
        current = self.snapshot()
        for leaf in ['0000.original', 'plan.json', 'journal.json']:
            with self.subTest(leaf=leaf):
                file = self.record / leaf
                original = file.read_bytes()
                if leaf.endswith('.json'):
                    write_json(file, {**read_json(file), 'tampered': True})
                else:
                    file.write_bytes(original + b'x')
                self.rollback(error=True)
                self.assertEqual(current, self.snapshot())
                file.write_bytes(original)
        self.rollback()
        self.assertEqual(self.before, self.snapshot())

    def test_select_only_and_policy_drift(self):
        options = [*self.navigation, '--only', '学习/00 目录.md']
        ident = self.command('plan', *options)['plan_id']
        self.command('apply', ident, *self.navigation, *self.evidence, error=True)
        response = self.command('apply', ident, *options, *self.evidence)
        self.assertEqual(response['written'], 1)
        self.assertEqual(self.main.read_bytes(), self.before[self.main])
        self.assertEqual(self.manual.read_bytes(), self.before[self.manual])
        options = read_json(self.policy)
        write_json(self.policy, {**options, 'exclude_path': '目录'})
        current = self.snapshot()
        self.command('rollback', ident, *self.evidence, error=True)
        self.assertEqual(current, self.snapshot())

    def test_external_writer_or_hardlink_rejected(self):
        self.plan()
        value = kb.state(self.work)
        kb.save({**value, 'write_mode': 'target_rules'}, self.work)
        self.assertIn('awaiting_target_writer', self.apply(error=True)['error'])
        self.assertFalse(self.record.exists())
        kb.save(value, self.work)
        (self.base / '另一份.md').hardlink_to(self.owner)
        self.apply(error=True)
        self.assertEqual(self.snapshot(), self.before)

    def test_explicit_relations_are_bidirectionally_discoverable_and_reversible(self):
        options = ['--relation', '整理自', '学习/操作手册.md', '学习/原始记录.md',
                   '--relation', '关联决定', '学习/原始记录.md', '学习/操作手册.md']
        data = self.command('plan', *options)
        self.assertEqual(len(data['plan']['files']), 2)
        self.ident = data['plan_id']
        self.command('apply', self.ident, *options, *self.evidence)
        from douyin_text import vault_audit
        result = vault_audit.inspect(self.work, deep=True)
        self.assertEqual(result['backlinks']['学习/原始记录.md'], [dict(file='学习/操作手册.md', relation='整理自')])
        self.assertIsNone(self.command('plan', *options)['plan_id'])
        self.rollback()
        self.assertEqual(self.snapshot(), self.before)
        for target in ['学习/操作手册.md', '学习/私人/记录.md', '../私有.md', '学习/不存在.md']:
            self.command('plan', '--relation', '来源于', '学习/操作手册.md', target, error=True)
