"""Exercise the personal history flow on real local files with an isolated CLI."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from support import SKILL_ROOT, write_json
from douyin_text import auto_index, decisions, experience, personal_vault as kb, search


class ExperienceTests(unittest.TestCase):
    owner = '学习/方法.md'
    evidence = ['--evidence', '测试库明确许可']
    selection = ['--experience', '经历.json']

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.work, self.vault = self.base / '工作区', self.base / '知识库'
        kb.enable(self.work, vault=self.vault, create=True, evidence='隔离测试')
        kb.configure(self.work, pause='collection')
        self.note = self.vault / self.owner
        self.note.write_text('# 方法\n用户已认可设计。\n本人决定测试。\n实际结果：样本不足。', encoding='utf-8')
        (self.vault / 'index.md').write_bytes((auto_index.MARKER + hashlib.sha256(b'').hexdigest() + ' -->\n').encode())
        self.policy = kb.home(self.work) / 'auto-index.json'
        self.config = dict(vault_root=str(self.vault), folders={'学习': 'learning'},
                           exclude_path='私人', exclude_text='密件')
        write_json(self.policy, self.config)
        auto_index.refresh(self.work)
        self.data = dict(domain='learning', title='比较方案', question='做哪项试验', options=['甲', '乙'],
                         choice='甲', reason='成本低', expectation='节省时间', review_date='2025-04-09', status='已决定')
        self.event = dict(topic='读书', state='看过', evidence='我读过这本书', date='2025-04-01')

    def run_cli(self, *args, error=False):
        result = subprocess.run([sys.executable, '-B', '-X', 'utf8', SKILL_ROOT / 'scripts/brain.py',
                                 '--workspace', self.work, 'kb', *args], cwd=self.base, capture_output=True,
                                env=dict(os.environ, CY_STATE_DIR=str(self.base / '状态')), timeout=30)
        self.assertEqual(result.returncode, int(error), result.stderr or result.stdout[:500])
        return json.loads(result.stdout)

    def snapshot(self):
        return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in self.base.rglob('*') if p.is_file()}

    def plan(self, events, error=False):
        write_json(self.work / '经历.json', dict(file=self.owner, events=events))
        return self.run_cli('govern', 'plan', *self.selection, error=error)

    def test_history_both_directions_review_and_undo(self):
        row = decisions.new(self.data, self.work)['decision']
        for difference in ['首次没有提升', '第二次仍无提升']:
            row = decisions.review(row['id'], dict(expected_sha256=row['sha256'], difference=difference,
                                                   keep='保留对照', improve='扩大样本'), self.work)['decision']
        events = [dict(topic='阅读法', state=state, date=f'2025-04-0{i}', evidence=quote,
                       decision_id=row['id'], context='学习')
                  for i, (state, quote) in enumerate([
                      ('看过', '我看过介绍'), ('理解过', '我总结了要点'), ('认可过', '我认同原理'),
                      ('采用过', '我实际使用了方法'), ('验证过', '我实测了两次'), ('放弃过', '我决定不再使用它')], 1)]
        events[4].update(outcome='不支持', result='两次均无提升')
        events.append(dict(events[3], context='其他场景'))
        original = self.note.read_bytes()
        ident = self.plan(events[::-1] + [events[0]])['plan_id']
        self.assertEqual(original, self.note.read_bytes())
        self.run_cli('govern', 'apply', ident, *self.selection, *self.evidence)
        self.assertIsNone(self.plan(events)['plan_id'])
        before = self.snapshot()
        result = self.run_cli('experience', '--decision', row['id'])
        self.assertEqual(result['counts'], {'看过': 1, '理解过': 1, '认可过': 1, '采用过': 2, '验证过': 1, '放弃过': 1})
        self.assertEqual(result['topics'][0]['last_states'], ['放弃过'])
        self.assertEqual(result['topics'][0]['outcomes'], {'不支持': 1})
        self.assertEqual(result['topics'][1]['last_states'], ['采用过'])
        self.assertEqual(result['references'], [dict(file=self.owner, decision_id=row['id'])])
        forward = self.run_cli('experience', '--query', '阅读法')
        self.assertEqual(result['decisions'], forward['decisions'])
        decision = forward['decisions'][0]
        self.assertEqual(decision['choice'], '甲')
        self.assertEqual(decision['expectation'], '节省时间')
        self.assertEqual([r['difference'] for r in decision['reviews']], ['首次没有提升', '第二次仍无提升'])
        self.assertTrue(all(r['complete'] for r in decision['reviews']))
        self.assertEqual(before, self.snapshot())
        self.run_cli('govern', 'rollback', ident, *self.evidence)
        self.assertEqual(self.note.read_bytes(), original)
        self.assertTrue(kb.state(self.work)['collection_paused'])

    def test_legacy_clues_and_forged_evidence_are_not_facts(self):
        text = self.note.read_text(encoding='utf-8')
        self.note.write_text(text + '\n我准备采用\n用户认可吗？\n> 我放弃了。\n~~~\n本人已验证了。\n~~~\n'
                             + experience.PREFIX + json.dumps(self.event, ensure_ascii=False)
                             + '\n[不要泄露](私人/隐私.md)', encoding='utf-8')
        before = self.snapshot()
        result = self.run_cli('experience', '--file', self.owner)
        self.assertEqual(result['events'], [])
        self.assertEqual(sum(result['counts'].values()), 0)
        self.assertEqual([c['line'] for c in result['clues']], [2, 3, 4])
        self.assertEqual(result['clues'][-1]['possible_decision_line'], 3)
        self.assertTrue(result['issues'])
        self.assertNotIn('隐私', str(result))
        self.assertEqual(before, self.snapshot())

    def test_legacy_scope_and_decision_result_from_either_end(self):
        self.note.write_text('不能据此认定本人已接受或实践。\n用户选择、助手建议分别保存。\n'
                             '本人决定试用新工具。\n实测结果：耗时翻倍。\n'
                             '## 其他\n实际结果：无关。\n我验证了假设。\n我放弃了该方案。', encoding='utf-8')
        for term in ['新工具', '耗时翻倍']:
            result = experience.lookup(self.work, query=term)
            self.assertEqual([c['line'] for c in result['clues']], [3, 4])
            self.assertFalse(result['events'])
        rows = experience.lookup(self.work, file=self.owner)['clues']
        self.assertEqual([c['line'] for c in rows], [3, 4, 6, 7, 8])
        self.assertNotIn('possible_decision_line', rows[2])
        self.assertEqual([c['candidate_states'] for c in rows[-2:]], [['验证过'], ['放弃过']])

    def test_refuses_speculation_and_unavailable_decisions(self):
        for change in [dict(state='认可过'), dict(evidence='别人说我看过'), dict(date='2999-01-01'), dict(evidence='我看过吗'),
                       dict(state='采用过', evidence='我准备采用'), dict(state='认可过', evidence='我没有认可'),
                       dict(state='放弃过', evidence='我是否放弃了'), dict(state='验证过', evidence='我验证了'),
                       dict(state='验证过', evidence='我验证了', outcome='支持', result='待验证')]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                experience.validate(dict(self.event, **change))
        self.plan([dict(self.event, decision_id='a' * 32)], error=True)
        self.note.write_text('~~~\n代码', encoding='utf-8')
        self.plan([self.event], error=True)
        self.note.write_text('密件', encoding='utf-8')
        self.plan([self.event], error=True)
        self.run_cli('experience', '--file', self.owner, error=True)
        with self.assertRaises(ValueError):
            decisions.new(dict(self.data, reason='密件'), self.work)

    def test_plan_conflict_id_collision_and_permission_change(self):
        row = decisions.new(self.data, self.work)['decision']
        events = [dict(self.event, decision_id=row['id'])]
        ident = self.plan(events)['plan_id']
        original = self.note.read_bytes()
        file = Path(row['file'])
        file.write_bytes(file.read_bytes().replace('成本低'.encode(), '快'.encode()))
        self.run_cli('govern', 'apply', ident, *self.selection, *self.evidence, error=True)
        self.assertEqual(original, self.note.read_bytes())
        (self.note.parent / '副本.md').write_bytes(file.read_bytes())
        auto_index.refresh(self.work)
        self.plan(events, error=True)
        self.run_cli('experience', '--decision', row['id'], error=True)
        write_json(self.policy, dict(self.config, exclude_path='副本|决策'))
        self.plan(events, error=True)
        self.assertFalse(experience.lookup(self.work, file=self.owner)['decisions'])

    def test_short_query_all_duplicates_and_parent_replacement(self):
        for i in range(18):
            folder = self.note.parent / f'分组 {i}' / '内层'
            folder.mkdir(parents=True)
            (folder / '表格.md').write_text('表格' * 1000 + 'ß', encoding='utf-8')
        auto_index.refresh(self.work)
        for readonly in [False, True]:
            data = search.query('表格', self.work, limit=2, read_only=readonly, kind='knowledge')
            self.assertEqual(data['total'], 18)
            self.assertEqual([r['exact_matches'] for r in data['results']], [18, 18])
            self.assertEqual(search.query('SS', self.work, kind='knowledge', read_only=readonly)['total'], 18)
        other = self.base / '外部'
        folder.rename(other)
        try:
            folder.symlink_to(other, target_is_directory=True)
        except OSError as exc:
            self.skipTest(str(exc))
        data = search.query('表格', self.work, read_only=True)
        self.assertEqual(data['total'], 17)

    def test_custom_route_respects_domain_and_review_preserves_old_path(self):
        folder = self.vault / '资料' / '选择与复盘'
        folder.mkdir(parents=True)
        options = dict(self.config, folders={'资料': 'learning', '学习': 'learning'},
                       decision_folders={'learning': '资料/选择与复盘'})
        write_json(self.policy, options)
        before = self.snapshot()
        route = decisions.routes(self.work)['folders']['learning']
        self.assertEqual(route, dict(folder='资料/选择与复盘', custom=True, in_scope=True))
        self.assertEqual(before, self.snapshot())
        row = decisions.new(self.data, self.work)['decision']
        self.assertEqual(Path(row['file']).parent, folder)
        self.assertEqual(decisions.list_decisions(self.work)['decisions'][0]['domain'], 'learning')
        self.assertEqual(search.query('比较方案', self.work, read_only=True)['results'][0]['file'], row['file'])
        write_json(self.policy, dict(options, decision_folders={'learning': '学习'}))
        updated = decisions.review(row['id'], dict(expected_sha256=row['sha256'], difference='未达标',
                                                    keep='保留对照', improve='扩大样本'), self.work)
        self.assertEqual(updated['decision']['path'], row['path'])
        self.assertEqual(Path(decisions.new(self.data, self.work)['decision']['file']).parent, self.note.parent)
        kb.configure(self.work, disable_module='learning')
        self.assertNotIn('learning', decisions.routes(self.work)['folders'])
        self.assertFalse(decisions.list_decisions(self.work)['decisions'])
        self.assertEqual(decisions.new(self.data, self.work)['status'], 'needs_domain')

    def test_custom_route_rejects_escape_exclusions_and_nested_other_domain(self):
        for folder in ['其他方向', '私人']:
            (self.note.parent / folder).mkdir()
        for route in ['学习/其他方向', '学习/私人', '学习/不存在', '学习/../学习', str(self.note.parent),
                      '学习/方法.md', '学习/.秘密', '学习\\其他方向', '学习//', '']:
            with self.subTest(route=route):
                write_json(self.policy, dict(self.config, folders={'学习': 'learning', '学习/其他方向': 'work'},
                                             decision_folders={'learning': route}))
                before = self.snapshot()
                with self.assertRaises(ValueError):
                    decisions.new(self.data, self.work)
                self.assertEqual(before, self.snapshot())

    def test_waiting_decision_cannot_resume_into_changed_route(self):
        value = kb.state(self.work)
        value['write_mode'] = 'target_rules'
        value['rules_review'] = {'writer': 'external'}
        kb.save(value, self.work)
        write_json(self.policy, dict(self.config, decision_folders={'learning': '学习'}))
        pending = decisions.new(self.data, self.work)
        self.assertEqual(pending['status'], 'awaiting_target_writer')
        target = self.vault / json.loads(Path(pending['manifest']).read_bytes())['files'][0]['target']
        self.assertEqual(target.parent, self.note.parent)
        self.assertFalse(target.exists())
        value['write_mode'] = 'local'
        kb.save(value, self.work)
        write_json(self.policy, self.config)
        retry = kb.apply(pending['transaction'], self.work)
        self.assertEqual(retry['status'], 'pending')
        self.assertIn('目录', retry['error'])
        self.assertFalse(target.exists())

    def test_history_excludes_assistant_rewording_and_preserves_quote_boundaries(self):
        self.note.write_text('# 方法\n本人原话为“这次选甲”。随后有补充。\n'
                             '用户认可样稿，助手报告功能上线。\n日志报告：通过一轮测试。\n'
                             '助手整理：本人原话为“我认可乙”。\n我认可乙。\n'
                             '本人原话为“我认可[隐藏](私人/隐私.md)”。\n'
                             '某人写道“当时，本人原话为「我认可乙」”。\n'
                             '助手代拟：\n用户原话：“我认可乙”。\n'
                             '~~~\n本人原话为“代码示例”。\n~~~\n'
                             '## 助手整理\n本人原话为“我采用了乙”。', encoding='utf-8')
        before = self.snapshot()
        data = self.run_cli('history', '--file', self.owner)
        self.assertEqual(before, self.snapshot())
        self.assertNotIn('隐私', str(data))
        self.assertEqual([r['quote'] for r in data['records'] if r['quote']], ['这次选甲'])
        self.assertEqual([r['evidence_type'] for r in data['records'][:3]], ['本人原话', '已有确认记录', '项目日志'])
        self.assertEqual(data['records'][1]['confirmation'], '用户认可样稿')
        self.assertIsNone(data['records'][1]['quote'])
        self.assertEqual(data['records'][2]['disposition'], '仅作依据')
        self.assertTrue(all(r['disposition'] == '待确认' for r in data['records'][3:]))
        self.assertFalse(self.run_cli('experience', '--file', self.owner)['events'])

    def test_history_source_recheck_and_duplicate_safe_registration(self):
        decision = decisions.new(self.data, self.work)['decision']
        data = self.run_cli('history', '--file', self.owner)
        refs = [dict(r['locator'], decision_id=decision['id']) for r in data['records']]
        self.assertEqual(len(refs), 3)
        manifest = self.work / '经历.json'
        original = self.note.read_bytes()
        write_json(manifest, dict(file=self.owner, history=refs + refs[:1]))
        plan = self.run_cli('govern', 'plan', *self.selection)
        self.assertEqual(self.note.read_bytes(), original)
        key = plan['plan_id']
        self.run_cli('govern', 'apply', key, *self.selection, *self.evidence)
        self.assertIsNone(self.run_cli('govern', 'plan', *self.selection)['plan_id'])
        result = self.run_cli('experience', '--decision', decision['id'])
        self.assertEqual(len(result['history']), 3)
        self.assertFalse(result['events'])
        self.assertEqual(sum(result['counts'].values()), 0)
        self.assertFalse(any(r['quote'] for r in result['history']))
        self.run_cli('govern', 'rollback', key, *self.evidence)
        self.assertEqual(self.note.read_bytes(), original)
        self.note.write_text('用户已认可另一套设计。', encoding='utf-8')
        self.run_cli('govern', 'plan', *self.selection, error=True)

    def test_history_refuses_forged_speaker_and_unconfirmed_source(self):
        self.note.write_text('# 转述\n助手转述：我认为用户认可方案。\n# 确认\n用户已认可排版。', encoding='utf-8')
        rows = self.run_cli('history')['records']
        self.assertEqual(len(rows), 2)
        self.assertEqual([r['disposition'] for r in rows], ['待确认', '可建档'])
        for item in [rows[0]['locator'], dict(rows[1]['locator'], quote='我认可排版'),
                     dict(rows[1]['locator'], evidence_type='本人原话'), dict(rows[1]['locator'], digest='0' * 64)]:
            write_json(self.work / '经历.json', dict(file=self.owner, history=[item]))
            self.run_cli('govern', 'plan', *self.selection, error=True)
        self.note.write_text('密件\n本人原话：“未知”。', encoding='utf-8')
        self.run_cli('history', '--file', self.owner, error=True)
        self.assertEqual(self.run_cli('history')['records'], [])

    def test_attribution_scope_includes_nested_headings_and_caveats(self):
        for text in ['这是助手整理的版本。\n本人原话为“我选择甲”', '下面由 AI 生成：\n用户原话为“选甲”',
                     '按第一人称拟稿：\n用户原话为“选甲”', '本人原话为“选甲”，仅作演示。',
                     '下面这段是反例：\n用户原话为“选甲”', '“当时，用户原话为「选甲」。”',
                     '# 助手草拟\n## 方案\n用户原话为“选甲”', '助手整理如下：\n1. 记录\n用户原话为“选甲”',
                     '本人原话为“选甲”，这句话是虚构的。', '这份记录中，用户原话为“我认为[旧方案](私人/原件.md)可行”']:
            with self.subTest(text=text):
                self.note.write_text(text, encoding='utf-8')
                result = experience.preview_history(self.work, self.owner)
                self.assertEqual(len(result['records']), 1)
                row = result['records'][0]
                self.assertIsNone(row['quote'])
                self.assertEqual(row['disposition'], '待确认')

    def test_evidence_survives_move_but_not_rewording_copy_or_withdrawal(self):
        source = self.run_cli('history')['records'][0]
        manifest = self.work / '经历.json'
        write_json(manifest, dict(file=self.owner, history=[source['locator']]))
        plan = self.run_cli('govern', 'plan', *self.selection)
        self.run_cli('govern', 'apply', plan['plan_id'], *self.selection, *self.evidence)
        key = self.run_cli('experience', '--file', self.owner)['history'][0]['record_id']
        target = self.note.with_name('更名.md')
        self.note.rename(target)
        name = target.relative_to(self.vault).as_posix()
        moved = target.read_text(encoding='utf-8').replace('# 方法', '# 方法\n\n说明')
        target.write_bytes(moved.replace('\n', '\r\n').encode())
        auto_index.refresh(self.work)
        row = self.run_cli('experience', '--file', name)['history'][0]
        self.assertEqual(row['record_id'], key)
        self.assertTrue(row['relocated'])
        self.assertNotEqual(row['original_line'], row['line'])
        for replacement in ['', '用户已认可新设计。', '用户已认可设计。\n用户已认可设计。']:
            with self.subTest(replacement=replacement):
                target.write_bytes(moved.replace('用户已认可设计。', replacement).encode())
                result = experience.lookup(self.work, file=name)
                self.assertEqual(result['history'], [])
                self.assertTrue(result['issues'])
        target.write_bytes(moved.encode())
        self.note.write_bytes(target.read_bytes())
        auto_index.refresh(self.work)
        self.assertEqual(experience.lookup(self.work, file=name)['history'], [])
        self.note.write_bytes(b'# other\n')
        auto_index.refresh(self.work)
        write_json(manifest, dict(file=name, withdraw=[key]))
        plan = self.run_cli('govern', 'plan', *self.selection)
        self.run_cli('govern', 'apply', plan['plan_id'], *self.selection, *self.evidence)
        self.assertIsNone(self.run_cli('govern', 'plan', *self.selection)['plan_id'])
        self.assertEqual(self.run_cli('experience', '--file', name)['history'], [])
        retired = next(r for r in self.run_cli('history')['records'] if r['withdrawn'])
        self.assertEqual((retired['disposition'], retired['confirmation']), ('已撤回', None))
        write_json(manifest, dict(file=name, history=[retired['locator']]))
        self.run_cli('govern', 'plan', *self.selection, error=True)
        self.run_cli('govern', 'rollback', plan['plan_id'], *self.evidence)
        self.assertEqual(self.run_cli('experience', '--file', name)['history'][0]['record_id'], key)
