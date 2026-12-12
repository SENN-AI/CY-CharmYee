from __future__ import annotations

import unittest

from proof_benchmark import SKILL_ROOT, run
from douyin_text import focus, term_match


class ProofQuality(unittest.TestCase):
    def test_marked_spans_and_clean_controls(self):
        result = run(SKILL_ROOT / 'tests/data/proof.json')
        self.assertGreaterEqual(result['errors'], 12)
        self.assertGreaterEqual(result['controls'], 12)
        self.assertGreaterEqual(result['recall'], 0.80, result)
        self.assertGreaterEqual(result['precision'], 0.70, result)

    def test_long_timeline_keeps_context_despite_dense_early_speech(self):
        points = [i/10 for i in range(9000)]
        ranges = [{'start': i, 'end': i+1} for i in range(200)]
        marks = list(range(0, 9000, 75)) + [8999]
        chosen, targets = focus.select(points, marks, ranges, 120, 0, 900, True)
        self.assertLessEqual(len(chosen), 120)
        self.assertEqual(8999, chosen[-1])
        self.assertIn(targets[0], chosen)
        self.assertLess(max(b-a for a, b in zip(chosen, chosen[1:])), 160)
        self.assertEqual(marks, focus.select(points, marks, [], 121, 0, 900, True)[0])

    def test_equal_notations_and_units(self):
        for a, b in [('29 元', '二十九块'), ('百分之五十', '50%'), ('￥15.0', '十五元'), ('3 KG', '3kg')]:
            self.assertEqual(term_match.normalized_amount(a), term_match.normalized_amount(b))
        self.assertNotEqual(term_match.normalized_amount('5kg'), term_match.normalized_amount('5斤'))
        self.assertNotEqual(term_match.normalized_amount('v1.2.0'), term_match.normalized_amount('v1.20'))

    def test_precise_changes_on_a_long_repetitive_transcript(self):
        from douyin_text.finish import _diff
        source = ('请看第一张图。然后慢慢往下拉。' * 2800) + '结束。'
        target = source[:66] + '！' + source[66:19202] + '开头' + source[19204:-2] + '尾声。'
        edits = _diff(source, target, '标点和两处文字校对')
        rebuilt = source
        for edit in reversed(edits):
            a, b = edit['source']
            self.assertEqual(edit['original'], source[a:b])
            rebuilt = rebuilt[:a] + edit['replacement'] + rebuilt[b:]
        self.assertEqual(target, rebuilt)
        self.assertLess(sum(len(e['original']) + len(e['replacement']) for e in edits), 32)

    def test_conversions_preserve_dimensions_decimal_versions_and_shorthand(self):
        for a, b in [('1 斤', '五百克'), ('1.2千克', '1200g'), ('一点五升', '1500 ml'),
                     ('2.5 Ah', '2500毫安时'), ('一小时', '六十分钟'), ('35块9', '三十五块九'),
                     ('1.5GHz', '一千五百兆赫兹'), ('二零二〇年', '2020年'), ('三公里', '3000m')]:
            with self.subTest(a=a, b=b):
                self.assertEqual(term_match.normalized_amount(a), term_match.normalized_amount(b))
        for a, b in [('25 V', '25 W'), ('500ml', '500mm'), ('4.10.0', '4.1.0'), ('50%', '50元')]:
            self.assertNotEqual(term_match.normalized_amount(a), term_match.normalized_amount(b))

    def test_cross_segment_evidence_and_unchanged_correct_totals(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from douyin_text import suspects
        with TemporaryDirectory() as directory:
            vocabulary = suspects.Vocabulary(Path(directory), cached_only=True)
            rows = [('总决赛BO7复盘', '开局两局全丢，后面连胜四局。', '最终比分4:1。', '4:1', '4:2'),
                    ('班级聚会', '2011年入学，一晃整十二年。', '到2022年了。', '2022年', '2023年'),
                    ('25 W 充电器', '额定输出是', '二十五伏。', '二十五伏', '二十五瓦'),
                    ('导出《星河剪辑器》', '先下载这个软件，', '星河辑器是免费的。', '星河辑器', '星河剪辑器'),
                    ('上传到 Maple Drive', '接下来把它', '放进 Maple Drvie。', 'Maple Drvie', 'Maple Drive')]
            for title, a, b, wrong, right in rows:
                for check in (True, False):
                    with self.subTest(title=title, errors=check):
                        tail = b if check else b.replace(wrong, right)
                        source = {'title': title, 'id': 'local-0'}
                        result = {'source': source, 'text': a + tail, 'segments': [
                            {'text': a, 'start': 0, 'end': 3}, {'text': tail, 'start': 3, 'end': 6}]}
                        hits = suspects.analyze(result, source, vocabulary)['items']
                        self.assertEqual(int(check), len(hits), hits)
                        if check:
                            self.assertEqual(2, hits[0]['segment'])
                            self.assertEqual(wrong, result['text'][hits[0]['raw_start']:hits[0]['raw_end']])
                            self.assertEqual(right, hits[0]['candidates'][0]['word'])

    def test_multi_domain_forward_regressions(self):
        result = run(SKILL_ROOT / 'tests/data/forward.json')
        self.assertEqual(102, result['samples'])
        self.assertEqual(60, result['errors'])
        self.assertGreaterEqual(result['recall'], 0.8, result)
        self.assertGreaterEqual(result['precision'], 0.7, result)

    def test_quantities_are_deduced_only_with_matching_scope_and_units(self):
        from douyin_text import measures
        entries = [
            ('一箱有五盒，每盒六包，整箱到手就是二十包。', '三十包'),
            ('一套两袋，每袋8片，共计12片。', '16片'),
            ('每套两包每包八片，总共十六片。', None),
            ('每套两包每包八片，额外送两片，加起来十八片。', None),
            ('一套两包，每盒八片，一共十七片。', None),
            ('一盒两包，每包四粒，合计三十克。', None),
            ('一排有五个座位，另一排七个，一共十二个座位。', None)]
        for text, expected in entries:
            with self.subTest(text=text):
                hits = [proposal[0] for _, proposal in measures.deductions('', text)]
                self.assertEqual([expected] if expected else [], hits)

    def test_common_homophones_need_title_context_and_contrast_is_not_an_error(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from douyin_text import suspects
        with TemporaryDirectory() as directory:
            vocabulary = suspects.Vocabulary(Path(directory), general={'节日', '活动', '形式', '形势'})
            scenarios = [('节日活动的形式', '这次活动的形势很特别。', '形势', '形式'),
                         ('为什么要区分两种形式', '注意区分形势和形式。', None, None),
                         ('测试 MKV 容器', '导出选成了 MVK。', 'MVK', 'MKV'),
                         ('60 QPS 测压过程', '吞吐是 60 QPX。', '60 QPX', '60 QPS')]
            for title, text, original, candidate in scenarios:
                with self.subTest(title=title):
                    data = {'text': text, 'segments': [{'text': text, 'start': 0, 'end': 4}]}
                    report = suspects.analyze(data, {'title': title}, vocabulary)
                    self.assertEqual(text, data['text'])
                    self.assertEqual(int(bool(original)), report['total'], report['items'])
                    if original:
                        entry = report['items'][0]
                        self.assertEqual(original, entry['original'])
                        self.assertEqual(candidate, entry['candidates'][0]['word'])
                        if original in vocabulary.general:
                            self.assertEqual('low', entry['priority'])
