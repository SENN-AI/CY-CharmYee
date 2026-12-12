from collections import defaultdict
from datetime import datetime
import math
from statistics import median

from . import creator
from .common import ROOT


def _age(post):
    try:
        seen = datetime.fromisoformat(post['observed_at'])
        published = datetime.fromisoformat(post['published'])
        if seen.tzinfo and published.tzinfo and seen >= published:
            return (seen - published).days
    except (KeyError, TypeError, ValueError):
        pass
    return None


def compare(tasks, metric, phrase, root=ROOT):
    if not metric.strip() or not phrase.strip():
        raise ValueError('需要实际统计字段和在发布文案中查找的短语。')
    groups, reports, skipped = defaultdict(list), [], []
    for task_id in dict.fromkeys(tasks):
        task = creator.load(task_id, root)
        posts = creator.records(task, root)
        reports.append({'task': task_id, 'posts': len(posts),
                        'complete': bool(task.get('discovery', {}).get('complete'))})
        for post in posts:
            value = (post.get('statistics') or {}).get(metric)
            age = _age(post)
            if type(value) not in (int, float) or not math.isfinite(value) or value < 0 or age is None:
                skipped.append({'id': post['id'], 'task': task_id, 'reason': 'missing_metric_or_time'})
                continue
            period = '0–6' if age < 7 else '7–29' if age < 30 else '30+'
            row = {key: post[key] for key in ('id', 'source', 'published', 'observed_at')}
            text = post.get('description') or ''
            row.update(value=value, days=age, present=phrase.casefold() in text.casefold())
            groups[task_id, post['kind'], period].append(row)
    results = []
    for (task_id, kind, period), rows in groups.items():
        middle = median(row['value'] for row in rows)
        buckets = defaultdict(list)
        for row in rows:
            rank = 'above' if row['value'] > middle else 'below' if row['value'] < middle else 'tied'
            label = rank + ('_with' if row['present'] else '_without')
            buckets[label].append(row)
        counts = {key: len(items) for key, items in buckets.items()}
        results.append({'task': task_id, 'kind': kind, 'days': period, 'median': middle,
                        'counts': counts, 'n': len(rows),
                        'examples': {key: sorted(items, key=lambda x: -abs(x['value'] - middle))[:3]
                                     for key, items in buckets.items()},
                        'has_contrast': len({row['present'] for row in rows}) > 1
                                        and any(row['value'] != middle for row in rows)})
    return {'status': 'compared', 'sample': reports, 'metric': metric, 'phrase': phrase, 'groups': results,
            'skipped': skipped, 'cloud_asr_called': False, 'evidence': 'description_only',
            'limits': '仅发布文案的字面匹配。按各任务、内容形式与采集时作品年龄分组，不能推断口播或因果。'}
