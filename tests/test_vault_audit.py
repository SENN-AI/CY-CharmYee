"""End-to-end checks use disposable vaults, never an enrolled personal library."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from support import SKILL_ROOT, write_json
from douyin_text import auto_index, personal_vault as kb, vault_audit


class GovernanceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.root, self.vault = self.base / '工作区', self.base / '知识库'
        self.folder = self.vault / '经验'
        self.folder.mkdir(parents=True)
        self.index = self.vault / 'index.md'
        self.index.write_bytes(('# 索引\n当前导航见「总目录」\n' + auto_index.MARKER
                                + hashlib.sha256(b'').hexdigest() + ' -->\n').encode())
        (self.vault / '总目录.md').write_text('# 总目录\n[分类](经验/00%20分类.md)\n[隐藏](经验/私人/不应显示.md)',
                                          encoding='utf-8')
        kb.enable(self.root, vault=self.vault, evidence='测试库')
        kb.configure(self.root, pause='collection')
        self.policy = kb.home(self.root) / 'auto-index.json'
        self.options = dict(vault_root=str(self.vault), folders={'经验': 'learning'},
                            exclude_path='私人', exclude_text='密件')
        write_json(self.policy, self.options)

    def note(self, path, body):
        file = self.folder / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(body, encoding='utf-8')
        return file

    def command(self, *args, error=False):
        result = subprocess.run([sys.executable, '-B', SKILL_ROOT / 'scripts/brain.py', '--workspace',
                                 self.root, 'kb', *args], cwd=self.base, capture_output=True, timeout=30,
                                env=dict(os.environ, PYTHONIOENCODING='cp1252', CY_STATE_DIR=str(self.base / '状态')))
        self.assertEqual(result.returncode, int(error), result.stderr or result.stdout[:500])
        return json.loads(result.stdout)

    def snapshot(self):
        return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in self.base.rglob('*') if p.is_file()}

    def test_cli_no_refresh_no_leaks_and_no_apply(self):
        self.note('00 分类.md', '[[子页]]\n[不能显示](私人/不应显示.md)\n[[旧资料]]')
        self.note('子页.md', '> 草稿\n引用[隐藏](受限标题.md)')
        self.note('私人/不应显示.md', '不能读取')
        self.note('受限标题.md', '密件')
        self.note('旧资料.md', '原可见')
        auto_index.refresh(self.root)
        self.note('新文档.md', '尚未索引')
        self.note('旧资料.md', '密件')
        before = self.snapshot()
        quick = self.command('audit')
        self.assertEqual(quick['scope']['pages'], 2)
        self.assertEqual(quick['scope']['missing_from_index'], ['经验/新文档.md'])
        self.assertEqual(quick['scope']['unavailable_index_entries'], 1)
        self.assertNotIn('similarity', quick)
        self.assertIsNone(quick['navigation']['reachable'])
        for args in [('audit', '--deep'), ('preview', '--navigation-structure'), ('sources', '旧资料')]:
            data = self.command(*args)
            self.assertTrue(data['read_only'])
            self.assertNotRegex(json.dumps(data, ensure_ascii=False), '私人|不应显示|密件|受限标题|旧资料')
        self.command('preview', '--apply', error=True)
        self.assertEqual(before, self.snapshot())

    def test_navigation_pressure_counts_visible_links_only(self):
        names = [f'分组/记录{i}.md' for i in range(20)]
        for name in names:
            self.note(name, '正文')
        auto_index.refresh(self.root)
        lines = [f'[资料](经验/{n})' for n in names + names[:2] + ['私人/秘密.md'] * 3]
        (self.vault / '总目录.md').write_text('\n'.join(lines), encoding='utf-8')
        nav = self.command('audit', '--navigation-structure')['navigation']
        self.assertEqual(nav['duplicate_links'], 2)
        self.assertEqual(nav['max_depth'], 2)
        self.assertEqual(nav['direct_notes'], 20)
        self.assertEqual(nav['review_folders'], ['经验/分组'])

    def test_structure_gaps_projection_and_idempotence(self):
        index = self.note('00 分类.md', '# 分类\n[[局部]]')
        self.note('局部.md', '[[00 分类]]\n[[旧入口]]')
        self.note('旧入口.md', '**历史导航 · 旧目录**')
        self.note('子类/业务画像.md', '角色背景')
        auto_index.refresh(self.root)
        before = self.snapshot()
        data = self.command('preview', '--navigation-structure')
        self.assertEqual(before, self.snapshot())
        self.assertEqual(data['navigation']['reachable'], 3)
        self.assertEqual(data['navigation']['unreachable'], ['经验/子类/业务画像.md'])
        self.assertEqual(len(data['historical_links']), 1)
        self.assertFalse(data['historical_links'][0]['marked'])
        plan = data['preview']
        self.assertFalse(plan['applied'])
        self.assertEqual(plan['projected_reachable'], 4)
        self.assertEqual({x['file'] for x in plan['files']}, {'总目录.md', '经验/00 分类.md'})
        self.assertEqual(plan, self.command('preview', '--navigation-structure')['preview'])
        for edit in plan['files']:
            path = self.vault / edit['file']
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), edit['sha256'])
            with path.open('a', encoding='utf-8') as f:
                f.write('\n' + edit['changes'][0]['suggestion'])
        self.assertIn('业务画像', index.read_text(encoding='utf-8'))
        updated = self.command('preview', '--navigation-structure')
        self.assertEqual(updated['navigation']['reachable'], 4)
        self.assertEqual(updated['preview']['files'], [])

    def test_missing_links_attachments_and_ambiguous_wiki(self):
        self.note('00 分类.md', '[[不存在]]\n![](lost.png)\n![[photo.jpg]]\n[有效](子%20页.md#标题)\n'
                              '[[同名]]\n[外部](https://example.org)\n~~~\n[[示例]]\n~~~\n[[#段落]]')
        self.note('子 页.md', '好')
        self.note('甲/同名.md', '一')
        self.note('乙/同名.md', '二')
        self.note('photo.jpg', '本地附件')
        auto_index.refresh(self.root)
        data = self.command('audit')
        self.assertEqual([(v['kind'], v['line']) for v in data['broken']], [('note', 1), ('attachment', 2)])
        self.assertEqual(data['references']['attachment_present'], 1)
        self.assertEqual(data['references']['external_unverified'], 1)
        self.assertEqual(data['ambiguous'][0]['line'], 5)

    def test_stale_permissions_and_link_aliases(self):
        self.note('00 分类.md', '[引用](限制区/不展示.md)')
        self.note('限制区/不展示.md', '仅原授权可见')
        other = self.note('临时.md', '样例')
        auto_index.refresh(self.root)
        self.options['folders']['经验/限制区'] = 'life'
        write_json(self.policy, self.options)
        kb.configure(self.root, disable_module='life')
        (self.base / '别名.md').hardlink_to(other)
        if os.name != 'nt':
            (self.folder / '软链接.md').symlink_to(self.base / '别名.md')
        data = self.command('preview', '--navigation-structure')
        self.assertEqual(data['scope']['pages'], 1)
        self.assertNotRegex(json.dumps(data, ensure_ascii=False), '不展示|临时.md|软链接|限制区')
        self.index.write_bytes(self.index.read_bytes() + b'x')
        before = self.snapshot()
        self.command('audit', error=True)
        self.assertEqual(before, self.snapshot())

    def test_states_similarity_and_conflicting_claims(self):
        common = '这是调研样本和示例数据' * 30
        self.note('甲.md', common)
        self.note('乙.md', common)
        self.note('2020-01-01.md', '# 日期一\n' + common)
        self.note('2020-01-02.md', '# 日期二\n' + common)
        self.note('原稿.md', '# 初稿\n' + common + '\n![](证据.png)')
        self.note('方法.md', '# 摘要\n' + common)
        self.note('旧教程.md', '状态：已替代\n已被[新教程](新教程.md)替代')
        self.note('新教程.md', '> 草稿\n> 已验证\n有效至：2000-01-01')
        self.note('测试操作手册.md', '> 已核对\n规则：最低速度：60')
        self.note('测试操作指南.md', '> 已验证\n规则：最低速度：90')
        auto_index.refresh(self.root)
        data = self.command('audit', '--deep')
        self.assertEqual(data['duplicates'], [['经验/乙.md', '经验/甲.md']])
        pairs = data['similarity']['candidates']
        self.assertTrue(any(v['relation'] == 'dated_records' for v in pairs))
        self.assertTrue(any(v['different_attachments'] and v['relation'] == 'possible_derivation' for v in pairs))
        self.assertEqual(data['states']['经验/新教程.md']['verification'], '未核对')
        self.assertEqual(data['states']['经验/新教程.md']['applicability'], '已过标注期限')
        self.assertEqual(data['states']['经验/旧教程.md']['applicability'], '已替代')
        self.assertEqual(data['relations'][0]['target'], '经验/新教程.md')
        self.assertEqual(len(data['conflicts']), 1)
        evidence = self.command('sources', '测试怎么操作', '--topic', '测试')
        self.assertEqual(len(evidence['conflicts']), 1)

    def test_devices_are_not_missing_and_excerpts_are_private(self):
        self.note('流程.md', '当前台账在 F:/old/data\n原始提供位置 C:\\old\\report\n'
                           '当前台账待核实，旧设备路径 D:/archive\n/Users/private/name')
        auto_index.refresh(self.root)
        data = self.command('preview')
        self.assertEqual([v['status'] for v in data['devices']],
                         ['active_reference', 'historical', 'historical', 'unverified'])
        self.assertEqual(len(data['preview']['files']), 1)
        self.assertNotIn('/Users/private', json.dumps(data))
        self.assertFalse(data['broken'])

    def test_archive_is_not_a_method_directory_and_summary_is_not_a_copy(self):
        self.note('00 分类.md', '[[操作手册]]\n[[总览]]\n[[2024-06-01]]')
        self.note('操作手册.md', '[[新手指南]]')
        self.note('新手指南.md', '步骤')
        self.note('总览.md', '# 汇总\n' + '会议记录' * 50)
        self.note('2024-06-01.md', '# 会议\n' + '会议记录' * 50)
        self.note('档案/00 原稿.md', '[[操作手册]]')
        (self.vault / '总目录.md').write_text('## 使用原则\n[[00 分类]]\n[[00 原稿]]', encoding='utf-8')
        auto_index.refresh(self.root)
        plan = self.command('preview', '--navigation-structure')['preview']
        self.assertEqual(len(plan['files']), 1)
        self.assertEqual(plan['files'][0]['file'], '经验/00 分类.md')
        self.assertEqual(len(plan['files'][0]['changes']), 1)
        self.assertEqual(plan['files'][0]['changes'][0]['target'], '经验/新手指南.md')

    def test_thirty_source_questions_and_missing_evidence(self):
        cases = {
            '清洗原稿': ['原文怎么说', '帮找原稿', '原始资料在哪', '当时作者怎么说', '查原话'],
            '清洗操作手册': ['如何清洗', '操作步骤', '完整流程', '怎么使用', '工作方法'],
            '清洗实践记录': ['我以前做过吗', '实际结果', '效果如何', '实测怎么样', '这个有用吗'],
            '清洗决策记录': ['当时决定了什么', '为什么选择这个', '查看决策记录', '我为什么做这个决定'],
            '清洗台账': ['库存数量', '剩余数量', '还有多少', '当前台账'],
            '清洗项目方案': ['当前项目采用什么', '项目现状', '现行方案', '项目方案'],
        }
        for title in cases:
            self.note(title + '.md', '状态：当前有效\n已记录')
        self.note('清洗旧操作手册.md', '状态：历史版本')
        self.note('清洗原文校对流程.md', '状态：历史版本')
        self.note('清洗旧台账.md', '有效至：2000-01-01')
        self.note('备货台账.md', '> 草稿\n状态：当前有效')
        auto_index.refresh(self.root)
        for title, questions in cases.items():
            for question in questions:
                with self.subTest(question=question):
                    data = vault_audit.sources(self.root, question, '清洗')
                    self.assertEqual([v['file'] for v in data['results']], ['经验/' + title + '.md'])
        for topic, question in [('备货', '当前库存'), ('安装', '实际结果'), ('设计', '原始资料')]:
            self.assertEqual(vault_audit.sources(self.root, question, topic)['results'], [])
