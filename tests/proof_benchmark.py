from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
import tempfile

from support import SKILL_ROOT
from douyin_text import suspects


def score(rows, vocabulary):
    counts, details = Counter(), []
    for index, row in enumerate(rows):
        text = row['text']
        context = {'id': 'case-' + str(index), 'title': row.get('title', ''), 'author': row.get('author', '')}
        result = {'source': context, 'text': text, 'segments': [{'text': text}]}
        original = json.dumps(result)
        report = suspects.analyze(result, context, vocabulary, project=row.get('project'))
        if original != json.dumps(result):
            raise AssertionError('检测修改了输入')
        expected = {}
        for label in row['errors']:
            a = label.get('start', text.index(label['original']))
            b = a + len(label['original'])
            if a < 0 or text[a:b] != label['original'] or (a, b) in expected:
                raise ValueError('标注无效或重复')
            expected[a, b] = label.get('target')
        counts['samples'] += 1
        counts['errors'] += len(expected)
        counts['suggestions'] += report['total']
        matched, incorrect, exact = set(), [], 0
        for hint in report['items']:
            a, b = hint['raw_start'], hint['raw_end']
            if a is None or b is None or text[a:b] != hint['original']:
                raise AssertionError('原始位置不匹配')
            span = (a, b)
            if span in expected and span not in matched:
                matched.add(span)
                exact += int(bool(hint['candidates']) and hint['candidates'][0]['word'] == expected[span])
            else:
                incorrect.append(span)
        counts['detected'] += len(matched)
        counts['top1'] += exact
        counts['false_positives'] += len(incorrect)
        counts['controls'] += int(not expected)
        details.append({'case': index, 'domain': row['domain'], 'errors': len(expected), 'hits': len(matched),
                        'top1': exact, 'missed': sorted(set(expected)-matched), 'unexpected': incorrect})
    return {**counts, 'recall': counts['detected']/max(1, counts['errors']),
            'precision': counts['detected']/max(1, counts['suggestions']), 'cases': details}


def run(path):
    rows = json.loads(path.read_text(encoding='utf-8-sig'))
    with tempfile.TemporaryDirectory() as directory:
        return score(rows, suspects.Vocabulary(Path(directory), cached_only=True))


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description='只读校对疑点评测，不调用识别')
    parser.add_argument('cases', type=Path, nargs='?', default=SKILL_ROOT / 'tests/data/proof.json')
    print(json.dumps(run(parser.parse_args().cases), ensure_ascii=False, indent=2))
