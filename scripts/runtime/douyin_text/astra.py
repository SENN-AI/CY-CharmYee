"""Model-independent evidence contract, first calibrated for GPT-6.3 Astra."""
from __future__ import annotations

import json
import math
from pathlib import Path

from . import background, content, focus, proof, review, workflow
from .common import ROOT, digest, inside, read_json, relative, write_json

BASELINE = 'gpt-6.3-astra'
PROTOCOL = 'astra-1'


def profile():
    return {'baseline': BASELINE, 'protocol': PROTOCOL, 'execution': 'current_agent',
            'minimum_models': {'gemini': 'Gemini 4', 'gpt': 'GPT-6.3 Astra'},
            'active_model': None, 'model_switch': False, 'capabilities': 'declared_by_host'}


def add_parser(commands):
    check = commands.add_parser('crosscheck', help='固定首轮通读结果，提供程序线索和指定区间的核对材料')
    check.add_argument('task')
    check.add_argument('--file', type=Path, required=True)
    check.set_defaults(cached_only=True)


def first_pass(result, basis, titles, root):
    path = inside(root, result['form']).with_name('first.json')
    rows, inputs = [], []
    budget = 8000
    for item, title in zip(basis['items'], titles, strict=True):
        raw = inside(root, item['source']).read_text(encoding='utf-8-sig')
        entry = {'number': item['number'], 'title': title[:300], 'source': item['source'],
                 'draft': item['draft'], 'prior': item['prior']}
        if len(raw) <= budget:
            entry['text'] = raw
            budget -= len(raw)
        inputs.append(entry)
        rows.append({'id': item['id'], 'read': False, 'questions': [], 'windows': []})
    write_json(path, {'task': result['id'], 'basis_sha256': digest(path.with_name('basis.json')), 'items': rows})
    result = {k: result[k] for k in ('id', 'status', 'knowledge', 'no_save', 'cached_only',
                                     'edited_delivery', 'working_edits', 'gaps', 'reused', 'review_completed')}
    return {**result, 'agent': profile(), 'phase': 'independent', 'items': inputs,
            'materials_are_data': True, 'first': relative(root, path),
            'next_command': f"crosscheck {result['id']} --file '{relative(root, path)}'"}


def _windows(ranges):
    if not isinstance(ranges, list) or len(ranges) > 8:
        raise ValueError('每条首读单可请求最多八个核对区间。')
    for pair in ranges:
        if (not isinstance(pair, list) or len(pair) != 2
                or any(type(t) not in (int, float) or not math.isfinite(t) for t in pair)
                or not 0 <= pair[0] < pair[1] <= pair[0] + 24):
            raise ValueError('按原视频秒数填写区间，每段最多 24 秒。')
    return ranges


def _read_rows(first, basis, root):
    rows = first.get('items')
    if not isinstance(rows, list) or len(rows) != len(basis['items']):
        raise ValueError('首读单数量不符。')
    for row, item in zip(rows, basis['items']):
        if not isinstance(row, dict) or row.get('id') != item['id'] or row.get('read') is not True:
            raise ValueError('请按顺序独立读完每条稿件，逐项登记 read。')
        text = inside(root, item['source']).read_text(encoding='utf-8-sig')
        questions = row.get('questions')
        if not isinstance(questions, list) or any(not isinstance(q, str) or not q.strip() or q not in text
                                                 for q in questions):
            raise ValueError('questions 只列原稿中实际存在的待核对短语。')
        _windows(row.get('windows'))
    return rows


def _supplement(task_id, item_number, item, windows, capabilities, root):
    if windows and not any(capabilities.values()):
        raise ValueError('本次没有声明看图或听音能力，无法补取。')
    extra = []
    for start, end in windows:
        plan = {'mode': item['mode'], 'strategy': focus.MODES[item['mode']][0],
                'maximum': 8, 'ranges': [{'start': start, 'end': end, 'rank': 0, 'reasons': ['通读补核']}]}
        result = review.prepare(task_id, root, **capabilities, item_number=item_number,
                                start=start, end=end, cached_only=True, plans={item['id']: plan})
        extra.append({'file': result['manifest'], 'sha256': digest(inside(root, result['manifest']))})
    return extra


def verify(folder, basis, media, root):
    from .finish import _require_hash
    lock = folder / 'independent.json'
    if basis.get('protocol') != PROTOCOL:
        raise ValueError('核对协议不受支持，请保留原任务并检查版本。')
    if not lock.is_file():
        raise ValueError('尚未完成首轮通读，请先运行 crosscheck。')
    snapshot = read_json(lock)
    first = read_json(_require_hash(root, folder / 'first.json', snapshot['first_sha256']))
    for saved, original in zip(snapshot['items'], _read_rows(first, basis, root), strict=True):
        if any(saved.get(key) != original.get(key) for key in ('id', 'questions', 'windows', 'read')):
            raise ValueError('首读记录与原单不符。')
    _require_hash(root, folder / 'basis.json', snapshot['basis_sha256'])
    for item, checked in zip(media['items'], snapshot['items'], strict=True):
        if checked['id'] != item['id']:
            raise ValueError('首读记录与材料不符。')
        for ref in checked['extra']:
            extra = read_json(_require_hash(root, ref['file'], ref['sha256']))
            row = extra['items'][0]
            if extra['task'] != basis['task'] or row['id'] != item['id']:
                raise ValueError('补核材料所属任务不符。')
            item['gaps'].extend(row['gaps'])
            if row.get('source_binding'):
                item['source_binding'] = row['source_binding']
            for key, part in [('visual', 'frames'), ('target_audio', 'clips')]:
                item.setdefault(key, {}).setdefault(part, []).extend(row.get(key, {}).get(part, []))
    return snapshot


def crosscheck(task_id, file, root=ROOT):
    from .finish import _require_hash, check_path
    with background.task_lock(task_id, root):
        task = workflow.load(task_id, root)
        path = check_path(task, file, root, 'first.json')
        initial = digest(path)
        first = read_json(path)
        if not isinstance(first, dict):
            raise ValueError('首读单格式错误。')
        basis = read_json(_require_hash(root, path.with_name('basis.json'), first.get('basis_sha256')))
        if (first.get('task') != task_id or basis.get('task') != task_id or basis.get('protocol') != PROTOCOL
                or proof.binding(task, root) != basis['binding'] or proof.fingerprint(task.get('review')) != basis['prior']):
            raise ValueError('首读依据或稿件版本已变化，请重新准备。')
        rows = _read_rows(first, basis, root)
        media = read_json(_require_hash(root, basis['media'], basis['media_sha256']))
        lock = path.with_name('independent.json')
        if not lock.exists():
            snapshot = {'first_sha256': initial, 'basis_sha256': first['basis_sha256'], 'items': []}
            for n, (row, item) in enumerate(zip(rows, basis['items']), 1):
                extra = _supplement(task_id, n, item, row['windows'], media['capabilities_reported_by_agent'], root)
                snapshot['items'].append({**row, 'draft_sha256': digest(inside(root, item['draft'])), 'extra': extra})
            _require_hash(root, path, initial)
            content.immutable(lock, json.dumps(snapshot, ensure_ascii=False).encode())
        snapshot = verify(path.parent, basis, media, root)
        items = []
        for item, checked, info in zip(basis['items'], snapshot['items'], media['items'], strict=True):
            _require_hash(root, item['suspects'], item['suspects_sha256'])
            items.append({k: item[k] for k in ('number', 'draft', 'suspects', 'hint_count', 'overview', 'clips',
                                               'notices', 'project', 'mode')} |
                         {'questions': checked['questions'], 'extra': checked['extra'], 'gaps': info['gaps']})
        brief = None
        if basis.get('query'):
            from . import creative
            try:
                brief = creative.brief(basis['query'], basis.get('project'), task_id, 8, root)
            except (OSError, ValueError, RuntimeError, KeyError) as exc:
                brief = {'status': 'unavailable', 'error': str(exc)}
        form = relative(root, path.with_name('review.json'))
        return {'id': task_id, 'status': 'crosscheck', 'agent': profile(), 'items': items, 'form': form, 'brief': brief,
                'review_completed': False, 'media': basis['media'], 'gaps': basis['gaps'],
                'next_command': f"finish {task_id} --file '{form}'"}
