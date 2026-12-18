"""Exercise the offline handoff, with real snapshot files and no transport."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from support import SKILL_ROOT, write_json
from douyin_text import auto_index, experience, history, personal_vault as kb, sync_adapter as adapter
from douyin_text.common import artifact_lock


def sha(data):
    return hashlib.sha256(data).hexdigest()


class AdapterTests(unittest.TestCase):
    page = '学习/记录.md'
    source = '# 记录\n\n本人原话为“我选择甲”。\n\n用户已认可排版，助手报告完成接入。\n\n实测结果：一个样本。\n'
    manifest = '三端.json'

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name).resolve()
        self.root = self.base / '工作区'
        self.root.mkdir()
        self.args = dict(pending=False, page=self.page, baseline_id=None)
        self.export('mac', self.source.encode())
        self.export('feishu', self.source.replace('# 记录', '<title>记录</title>').encode())
        self.export('windows', b'\xef\xbb\xbf' + self.source.replace('\n', '\r\n').encode())
        self.folder = adapter._folder(self.root, self.page, 'simulation')
        self.current = self.folder / 'current.json'

    def export(self, side, data, revision=2):
        path = self.root / (side + '.md')
        path.write_bytes(data)
        self.args[side] = dict(file=path.name, node_token='node123', obj_token='doc123',
                               source='simulation', sha256=sha(data), revision_id=revision)

    def check(self, status, *, operation='preview', expected=None):
        write_json(self.root / self.manifest, self.args)
        before = self.snapshot()
        result = getattr(adapter, operation)(self.root, self.manifest, expected=expected)
        self.assertEqual(result['status'], status, result)
        if status != 'saved':
            self.assertEqual(before, self.snapshot())
        return result

    def snapshot(self):
        return {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.base.rglob('*') if p.is_file()}

    def cli(self, *args):
        proc = subprocess.run([sys.executable, '-B', '-X', 'utf8', SKILL_ROOT / 'scripts/brain.py',
                               '--workspace', self.root, 'kb', *args], cwd=self.base, capture_output=True,
                              env=dict(os.environ, CY_STATE_DIR=str(self.base / 'state')), timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)
        return json.loads(proc.stdout)

    def initialize(self):
        plan = self.check('initialize')
        self.assertFalse(self.folder.exists())
        receipt = self.check('saved', operation='baseline', expected=plan['plan_id'])
        self.assertEqual(receipt['baseline_id'], sha(self.current.read_bytes()))
        self.args['baseline_id'] = receipt['baseline_id']
        self.check('same')

    def batch(self):
        rows = list(experience._signals(self.page, self.source))
        selected = history.select(rows, [r['locator'] for r in rows], {})
        edits = [dict(text=text) for text, _ in selected]
        delta = '\n\n'.join(e['text'] for e in edits)
        body = (self.source + '\n' + delta + '\n').encode()
        self.args['approved'] = adapter.proposal(dict(file=self.page, edits=edits, before=sha(self.source.encode()),
                                                      after=sha(body)))
        self.export('local' if 'local' in self.args else 'mac', body)
        return delta, body

    def pair(self):
        self.args['local'] = self.args.pop('mac')
        self.args.pop('windows')
        (self.root / 'windows.md').unlink()
        self.folder = adapter._folder(self.root, self.page, 'simulation-local-feishu')
        self.current = self.folder / 'current.json'

    def test_pair_cli_append_readback_and_repeat(self):
        self.pair()
        self.initialize()
        first = self.args['baseline_id']
        delta, body = self.batch()
        key = self.check('ready')['plan_id']
        report = self.cli('sync-adapter', 'prepare', '--file', self.manifest, '--expect', key)
        self.assertEqual(report['endpoints'], ['local', 'feishu'])
        self.assertEqual(report['targets'], ['feishu'])
        self.assertEqual(adapter.prepare(self.root, self.manifest, key)[1], {'feishu': delta.encode()})
        self.export('feishu', body, 3)
        self.check('blocked')
        self.assertFalse(adapter.prepare(self.root, self.manifest, key)[1])
        self.export('local', body, 3)
        self.args['pending'] = True
        self.check('blocked')
        self.args['pending'] = False
        preview = self.check('advance')
        saved = self.cli('sync-adapter', 'baseline', '--file', self.manifest, '--expect', preview['plan_id'])
        self.assertEqual(saved['status'], 'saved')
        self.assertEqual(sha((self.folder / (first + '.json')).read_bytes()), first)
        self.args['baseline_id'] = saved['baseline_id']
        del self.args['approved']
        self.assertEqual(set(json.loads(self.current.read_bytes())['hashes']), {'local', 'feishu'})
        self.assertFalse(self.check('same')['targets'])
        self.assertFalse(adapter.prepare(self.root, self.manifest, key)[1])

    def test_pair_never_inferred_or_mixed_with_three_participant_checkpoint(self):
        self.initialize()
        triple = self.current
        saved = triple.read_bytes()
        self.args['local'] = self.args['mac']
        self.check('blocked')
        self.pair()
        self.check('blocked')
        self.args['baseline_id'] = None
        self.initialize()
        self.assertNotEqual(self.args['baseline_id'], sha(saved))
        self.assertEqual(triple.read_bytes(), saved)
        self.args['mac'] = self.args.pop('local')
        self.check('blocked')
        self.export('windows', self.source.encode())
        self.check('blocked')

    def test_pair_rejects_conflicts_stale_inputs_and_identity_changes(self):
        self.pair()
        self.initialize()
        self.batch()
        start = self.check('ready')
        self.export('feishu', self.source.encode() + b'other', 3)
        self.check('conflict')
        self.assertFalse(adapter.prepare(self.root, self.manifest, start['plan_id'])[1])
        self.export('feishu', self.source.encode())
        self.check('blocked')
        self.args['feishu']['node_token'] = 'newNode'
        self.check('blocked')
        self.assertEqual(sha(self.current.read_bytes()), self.args['baseline_id'])

    def test_local_crlf_bom_history_preserves_original_and_ids(self):
        self.pair()
        prefix = b'\xef\xbb\xbf'
        raw = prefix + self.source.replace('\n', '\r\n').encode()
        self.export('local', raw)
        self.initialize()
        delta, body = self.batch()
        local = prefix + body.replace(b'\n', b'\r\n')
        self.export('local', local)
        self.args['approved'].update(before=sha(raw), after=sha(local))
        key = self.check('ready')['plan_id']
        self.assertEqual(adapter.prepare(self.root, self.manifest, key)[1], {'feishu': delta.encode()})
        self.export('feishu', body, 4)
        self.export('local', local, 4)
        self.assertEqual(self.check('advance')['record_counts']['local'], 3)

    def test_cli_governance_and_ordered_handoff(self):
        vault = self.base / '知识库'
        kb.enable(self.root, vault=vault, create=True, evidence='临时副本')
        kb.configure(self.root, pause='collection')
        note = vault / self.page
        note.write_bytes(self.source.encode())
        policy = kb.home(self.root) / 'auto-index.json'
        write_json(policy, dict(vault_root=str(vault), folders={'学习': 'learning'},
                                exclude_path='私人', exclude_text='密件'))
        (vault / 'index.md').write_bytes((auto_index.MARKER + sha(b'') + ' -->\n').encode())
        auto_index.refresh(self.root)
        self.initialize()
        rows = self.cli('history')['records']
        self.assertEqual(len(rows), 3)
        write_json(self.root / '选择.json', dict(file=self.page, history=[r['locator'] for r in rows]))
        plan = self.cli('govern', 'plan', '--experience', '选择.json')
        delta, body = self.batch()
        self.assertEqual(plan['sync_proposal'], self.args['approved'])
        self.assertIn('## 历史依据', delta)
        self.assertIn('### 记录校验', delta)
        self.assertIn('项目日志，仅作依据', delta)
        self.assertIn('我选择甲', delta)
        self.assertNotIn('助手报告', delta)
        self.assertNotIn('record_id', delta)
        self.assertNotIn('digest', delta)
        start = self.check('ready')
        before = self.snapshot()
        receipt = self.cli('sync-adapter', 'prepare', '--file', self.manifest, '--expect', start['plan_id'])
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(receipt['targets'], ['feishu'])
        self.assertNotIn('我选择甲', str(receipt))
        self.assertNotIn('node123', str(receipt))
        _, output = adapter.prepare(self.root, self.manifest, start['plan_id'])
        self.assertEqual(output, {'feishu': delta.encode()})
        self.export('feishu', body, 3)
        cloud = self.check('ready')
        self.assertEqual(cloud['targets'], ['windows'])
        self.assertFalse(adapter.prepare(self.root, self.manifest, start['plan_id'])[1])
        self.check('blocked', operation='baseline', expected=cloud['plan_id'])
        _, output = adapter.prepare(self.root, self.manifest, cloud['plan_id'])
        win = (self.root / 'windows.md').read_bytes() + output['windows']
        self.assertEqual(win, b'\xef\xbb\xbf' + body.replace(b'\n', b'\r\n'))
        self.export('windows', win, 3)
        self.check('blocked')
        self.args['mac']['revision_id'] = 3
        ready = self.check('advance')
        self.assertEqual(ready['baseline_id'], self.args['baseline_id'])
        saved = self.cli('sync-adapter', 'baseline', '--file', self.manifest, '--expect', ready['plan_id'])
        self.assertEqual(saved['status'], 'saved')
        backup = self.folder / (self.args['baseline_id'] + '.json')
        self.assertEqual(sha(backup.read_bytes()), self.args['baseline_id'])
        self.check('blocked', operation='baseline', expected=ready['plan_id'])
        self.args['baseline_id'] = saved['baseline_id']
        self.args.pop('approved')
        self.check('same')
        self.assertEqual(note.read_bytes(), self.source.encode())
        note.write_bytes('密件'.encode())
        self.check('blocked')

    def test_bootstrap_needs_independent_current_versions_and_no_pending_receipts(self):
        self.args['pending'] = True
        self.check('blocked')
        self.args['pending'] = False
        self.args['windows']['file'] = 'mac.md'
        self.check('blocked')
        self.export('windows', self.source.encode(), 1)
        self.check('blocked')
        self.export('windows', self.source.encode())
        key = self.check('initialize')['plan_id']
        self.export('windows', self.source.encode() + b'other')
        self.check('blocked', operation='baseline', expected=key)
        self.assertFalse(self.current.exists())
        self.args.pop('windows')
        self.check('blocked')
        with self.assertRaises(ValueError):
            adapter.baseline(self.root, self.manifest, '')

    def test_conflicts_stale_snapshots_and_modified_approval(self):
        self.initialize()
        delta, body = self.batch()
        ready = self.check('ready')
        self.export('windows', self.source.encode() + b'other')
        self.check('conflict')
        self.assertFalse(adapter.prepare(self.root, self.manifest, ready['plan_id'])[1])
        self.export('windows', self.source.encode())
        self.args['approved']['record_ids'].pop()
        self.check('blocked')
        self.batch()
        self.args['approved']['sha256'] = 'f' * 64
        self.check('blocked')
        self.batch()
        self.export('mac', body + b'unreviewed')
        self.args['approved']['after'] = self.args['mac']['sha256']
        self.check('blocked')
        self.export('mac', body.replace('用户已认可排版'.encode(), '用户已认可实现'.encode(), 1))
        self.check('blocked')
        self.batch()
        self.export('mac', body.replace('登记时第'.encode(), '现已验证第'.encode()))
        self.check('blocked')
        self.batch()
        (self.root / 'mac.md').write_bytes(b'stale')
        self.check('blocked')
        self.assertEqual(self.args['baseline_id'], sha(self.current.read_bytes()))

    def test_receiver_byte_drift_false_ack_and_unapplied_approval(self):
        self.initialize()
        original = self.current.read_bytes()
        win = (self.root / 'windows.md').read_bytes()
        remote = (self.root / 'feishu.md').read_bytes()
        _, body = self.batch()
        self.export('windows', win.removeprefix(b'\xef\xbb\xbf'))
        self.check('blocked')
        self.export('windows', win)
        self.export('feishu', remote + b'\n')
        self.check('blocked')
        self.export('feishu', body, 3)
        self.export('windows', win, 3)
        self.check('blocked')
        self.export('windows', win)
        self.assertEqual(self.check('ready')['targets'], ['windows'])
        self.export('mac', self.source.encode())
        self.export('feishu', remote)
        self.check('blocked')
        self.assertEqual(self.current.read_bytes(), original)

    def test_separate_simulation_protected_identity_and_corrupt_baseline(self):
        self.initialize()
        for side in ('mac', 'windows', 'feishu'):
            self.args[side]['source'] = 'device'
        self.check('blocked')
        self.args['windows']['source'] = 'simulation'
        self.args['feishu']['obj_token'] = 'other'
        self.check('blocked')
        self.args['feishu']['obj_token'] = 'doc123'
        self.args['links'] = {'同名.md': 'https://example.feishu.cn/wiki/test'}
        self.check('blocked')
        self.args.pop('links')
        self.current.write_bytes(b'tamper')
        self.check('blocked')
        self.args['baseline_id'] = None
        self.check('blocked')

    def test_lock_and_snapshot_link_protection(self):
        key = self.check('initialize')['plan_id']
        # On Windows the locked byte cannot be read by a second handle, even in this process.
        self.folder.mkdir(parents=True)
        (self.folder / 'work.lock').write_bytes(b'0')
        before = self.snapshot()
        with artifact_lock(self.folder):
            result = adapter.baseline(self.root, self.manifest, key)
        self.assertEqual(result['status'], 'blocked')
        self.assertIn('正在更新', result['reason'])
        self.assertEqual(before, self.snapshot())
        self.assertFalse(self.current.exists())
        os.link(self.root / 'mac.md', self.root / 'hardlink.md')
        self.check('blocked')

    def test_compact_record_keeps_old_id_and_rejects_forged_excerpt(self):
        rows = list(experience._signals(self.page, self.source))
        ref = history.reference(rows[0], 'a' * 32)
        self.assertEqual(history.parse_ref(history.encode(ref)), ref)
        self.assertEqual(history.parse_ref(history.PREFIX + json.dumps(ref)), ref)
        delta, _ = self.batch()
        bad = delta.replace('我选择甲', '我选择乙')
        issues = []
        history.resolve(self.page, self.source + '\n' + bad, rows, {}, issues)
        self.assertTrue(issues)
        self.assertFalse(rows[0]['registered'])
        self.assertTrue(rows[1]['registered'])
