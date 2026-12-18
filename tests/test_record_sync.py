"""Offline snapshots and the real CLI. Never contact or modify an external vault."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from support import SKILL_ROOT, write_json
from douyin_text import decisions, experience, history, personal_vault as kb, record_sync as sync


class RecordSyncTests(unittest.TestCase):
    page = '笔记/试验.md'
    url = 'https://example.feishu.cn/wiki/Other'
    links = {'方案 A.md': url}
    original = '# 试验\n[选择](../方案%20A.md#记录)\n'.encode()
    event = dict(topic='试验', evidence='我读过这篇记录', date='2025-02-02', state='看过')

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / '工作区'
        self.root.mkdir()
        self.args = dict(page=self.page, links=self.links)
        for side in ('base', *sync.SIDES):
            self.args[side] = dict(file=side + '.md', node_token='Node', obj_token='Doc')
            self.set_body(side, self.original)
        self.args['base']['revision_id'] = 2
        self.args['feishu']['revision_id'] = 2

    def set_body(self, side, data):
        target = 'mac' if side == 'base' else side
        raw = sync.render(self.page, data, self.links, target)
        (self.root / self.args[side]['file']).write_bytes(raw)
        if side == 'base':
            self.args[side]['sha256'] = hashlib.sha256(raw).hexdigest()

    def check(self, status):
        write_json(self.root / 'sync.json', self.args)
        plan = sync.compare(self.root, 'sync.json')
        self.assertEqual(plan['status'], status, plan)
        return plan

    def test_explicit_pair_download_and_conflict(self):
        self.args['local'] = self.args.pop('mac')
        self.check('blocked')
        del self.args['windows']
        self.check('same')
        self.args['feishu']['revision_id'] += 1
        self.set_body('feishu', self.original + b'\nNew\n')
        ready = self.check('ready')
        self.assertEqual(ready['targets'], ['local'])
        self.assertEqual(sync.prepare(self.root, 'sync.json', ready['plan_id'])[1],
                         {'local': (self.root / 'mac.md').read_bytes() + b'\nNew\n'})
        self.set_body('local', self.original + b'\nLocal\n')
        self.check('conflict')
        del self.args['local']
        self.check('blocked')

    def test_cloud_to_local_preserves_existing_encoding(self):
        self.args.pop('windows')
        self.args['local'] = self.args.pop('mac')
        original = b'\xef\xbb\xbf' + (self.root / 'mac.md').read_bytes().replace(b'\n', b'\r\n')
        (self.root / 'mac.md').write_bytes(original)
        self.args['feishu']['revision_id'] += 1
        self.set_body('feishu', self.original + b'\nNext\n')
        ready = self.check('ready')
        self.assertEqual(sync.prepare(self.root, 'sync.json', ready['plan_id'])[1],
                         {'local': original + b'\r\nNext\r\n'})

    def test_read_only_cli_and_stale_plan(self):
        self.set_body('mac', self.original + '\n新增\n'.encode())
        plan = self.check('ready')
        self.assertEqual(plan['targets'], ['windows', 'feishu'])
        before = {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        proc = subprocess.run([sys.executable, '-B', '-X', 'utf8', SKILL_ROOT / 'scripts/brain.py',
                               '--workspace', self.root, 'kb', 'sync-check', '--file', 'sync.json',
                               '--expect', plan['plan_id']], env=dict(os.environ, CY_STATE_DIR=str(self.root.parent / 'state')),
                              cwd=self.root, capture_output=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)
        receipt = json.loads(proc.stdout)
        self.assertEqual(receipt['plan_id'], plan['plan_id'])
        self.assertNotIn('新增', str(receipt))
        self.assertNotIn(self.url, str(receipt))
        result, output = sync.prepare(self.root, 'sync.json', plan['plan_id'])
        self.assertEqual(result, plan)
        self.assertIn(b'\r\n', output['windows'])
        self.assertIn(self.url.encode(), output['feishu'])
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()})
        self.set_body('windows', self.original + b'other\n')
        result, output = sync.prepare(self.root, 'sync.json', plan['plan_id'])
        self.assertEqual((result['status'], output), ('blocked', {}))
        key = self.check('conflict')['plan_id']
        self.assertEqual(sync.prepare(self.root, 'sync.json', key)[1], {})
        with self.assertRaises(ValueError):
            sync.prepare(self.root, 'sync.json', '')

    def test_identical_edits_and_revision_fence(self):
        (self.root / 'windows.md').write_bytes(b'\xef\xbb\xbf' + (self.root / 'windows.md').read_bytes())
        remote = (self.root / 'feishu.md').read_text(encoding='utf-8')
        (self.root / 'feishu.md').write_bytes(remote.replace('# 试验', '<title>试验</title>').encode())
        self.check('same')
        edit = self.original + b'edit\n'
        self.set_body('feishu', edit)
        self.check('blocked')
        self.args['feishu']['revision_id'] += 1
        self.assertEqual(self.check('ready')['targets'], ['mac', 'windows'])
        self.set_body('windows', edit)
        self.assertEqual(self.check('ready')['targets'], ['mac'])
        self.set_body('mac', edit)
        self.check('same')
        self.args['feishu']['revision_id'] = 1
        self.check('blocked')

    def test_snapshot_boundaries(self):
        for field, value in [('file', '../other.md'), ('file', 'missing.md'), ('node_token', 'else'),
                             ('obj_token', None)]:
            with self.subTest(field=field):
                original = self.args['windows'][field]
                self.args['windows'][field] = value
                self.check('blocked')
                self.args['windows'][field] = original
        self.args['pending'] = True
        self.check('blocked')
        self.args['pending'] = False
        self.args['base']['sha256'] = '0' * 64
        self.check('blocked')
        with self.assertRaises(ValueError):
            sync.compare(self.root, '../sync.json')

    def test_unsupported_or_ambiguous_conversion(self):
        for data in ['# 试验\n', '# 试验\n![](a.jpg)', '# 试验\n[资料](missing.md)', '# 试验\n[[目标]]',
                     '# 试验\n[资料](note(1).md)', '<doc><p>内容</p></doc>']:
            with self.subTest(data=data), self.assertRaises(ValueError):
                sync.render(self.page, data.encode(), {}, 'feishu')
        for path in ['CON.md', 'a./b.md', '../a.md', 'C:/a.md']:
            with self.assertRaises(ValueError):
                sync.render(path, self.original, self.links, 'mac')
        with self.assertRaises(ValueError):
            sync.render(self.page, self.original, {**self.links, '副本.md': self.url}, 'mac')
        sample = '# 引用\n[外部](https://example.org/)\n`[原样](a.md)`\n~~~\n![](a.jpg)\n~~~\n'.encode()
        self.assertEqual(sync.render(self.page, sample, {}, 'feishu'), sample)

    def test_legacy_upgrade_and_visible_id_protection(self):
        key = kb.fingerprint(self.event)
        marker = f'<!-- cy-experience: {key} -->'
        event = experience.PREFIX + json.dumps(self.event, ensure_ascii=False)
        ident = 'a' * 32
        old = f'# 决定\n<!-- cy-decision: {ident} -->\n'
        upgraded = sync.render(self.page, old.encode(), {}, 'feishu').decode()
        self.assertEqual(decisions.record_id(upgraded), ident)
        self.assertNotIn('<!--', upgraded)
        for body in [upgraded + upgraded, old + decisions.ID_PREFIX + 'b' * 32]:
            with self.assertRaises(ValueError):
                decisions.record_id(body)
        legacy = self.original + f'{marker}\n{event}\n'.encode()
        cloud = sync.render(self.page, legacy, self.links, 'feishu')
        self.assertIn(key.encode(), cloud)
        self.assertNotIn(b'<!--', cloud)
        self.assertEqual(next(experience._entries(cloud.decode()))[1], self.event)
        with self.assertRaises(ValueError):
            sync.render(self.page, legacy.replace(key.encode(), b'0' * 64), self.links, 'feishu')
        for side in ('base', *sync.SIDES):
            self.set_body(side, cloud)
        self.check('same')
        for data in [self.original, cloud.replace(key.encode(), b'0' * 64), cloud + cloud]:
            self.set_body('mac', data)
            self.check('blocked')

    def test_legacy_evidence_upgrade_and_withdrawal_cannot_disappear(self):
        text = '# 试验\n用户已认可设计。\n'
        row = next(experience._signals(self.page, text))
        legacy = dict(row['locator'], evidence_type=row['evidence_type'])
        doc = (text + history.PREFIX + json.dumps(legacy) + '\n').encode()
        cloud = sync.render(self.page, doc, {}, 'feishu')
        ref = history.parse_ref(cloud.decode().splitlines()[-1])
        self.assertEqual(ref, history.reference(row))
        for side in ('base', *sync.SIDES):
            self.set_body(side, cloud)
        self.set_body('mac', cloud.replace('设计'.encode(), '方案'.encode()))
        self.check('blocked')
        retired = cloud + b'\n' + (history.WITHDRAW + ref['record_id'] + '\n').encode()
        self.set_body('mac', retired)
        self.check('ready')
        for side in ('base', 'windows', 'feishu'):
            self.set_body(side, retired)
        self.check('same')
        self.set_body('windows', cloud)
        self.check('blocked')

    def test_local_replacement_requires_matching_block_snapshot(self):
        self.set_body('mac', '# 试验\n修订文字\n'.encode())
        self.check('blocked')
        self.args['feishu'].update(xml_file='blocks.xml', xml_revision_id=2)
        xml = self.root / 'blocks.xml'
        title = '<title>试验</title>'
        block = '<p id="p1">选择</p>'
        for body in [title, title + block.replace('选择', '同名'), title + block * 2, title + '<table id="p1"/>', '<title>其他</title>' + block,
                     title + '<p>选择</p>', '<!DOCTYPE doc>' + title + block]:
            with self.subTest(body=body):
                xml.write_bytes(body.encode())
                self.check('blocked')
        xml.write_bytes((title + block).encode())
        ready = self.check('ready')
        self.assertEqual(ready['feishu_change']['mode'], 'replace')
        xml.write_bytes((title + block.replace('p1', 'p2')).encode())
        self.assertFalse(sync.prepare(self.root, 'sync.json', ready['plan_id'])[1])
        self.args['feishu']['xml_revision_id'] = 1
        self.check('blocked')

    def test_sensitive_append_or_reusing_one_endpoint_is_blocked(self):
        self.set_body('mac', self.original + b'\n~/local/example.md\n')
        self.check('blocked')
        self.set_body('mac', self.original + b'\nsecond paragraph\n')
        self.assertEqual(self.check('ready')['feishu_change']['mode'], 'append')
        self.args['windows']['file'] = 'base.md'
        self.check('blocked')
        self.args['windows']['file'] = 'windows.md'
        self.args['links'] = {**self.links, self.page: 'https://example.feishu.cn/wiki/Wrong'}
        self.check('blocked')

    def test_review_loss_and_decision_id_replacement_are_blocked_on_download(self):
        ident = 'a' * 32
        note = f'# 决定\n\n决定编号：{ident}\n'
        for label in decisions.FIELDS.values():
            value = {'状态': '已复盘', '复盘日期': '2025-01-01'}.get(label, '方案')
            note += f'\n## {label}\n\n{value}\n'
        complete = note + '\n## 复盘（2025-02-01）\n'
        for label in decisions.REVIEW_FIELDS.values():
            complete += f'\n### {label}\n\n记录\n'
        for side in ('base', *sync.SIDES):
            self.set_body(side, complete.encode())
        self.check('same')
        self.args['feishu']['revision_id'] += 1
        for text in [note, complete.replace(ident, 'b' * 32), complete.replace('记录', '修订')]:
            self.set_body('feishu', text.encode())
            self.check('blocked')
