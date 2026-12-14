from __future__ import annotations

import json
import math
import re
from pathlib import Path

from . import background, content, personal_vault, processes, proof, workflow
from .alignment import opcodes
from .common import artifact_lock, digest, inside, read_json, relative


def _require_hash(root, name, expected):
    path = inside(root, name)
    if not path.is_file() or digest(path) != expected:
        raise ValueError(f'依据已变化或缺失，请重新核对 {name}')
    return path


def _checked_files(row, media, root):
    frames = row.get('frames', [])
    listened = row.get('listened', [])
    if not isinstance(frames, list) or any(type(i) is not int for i in frames):
        raise ValueError('frames 请填写实际查看的原视频帧号数组。')
    if not isinstance(listened, list) or type(row.get('overview', False)) is not bool:
        raise ValueError('listened 填实际听音区间，overview 填是否看过概览。')
    images = {item['frame_index']: item for item in media.get('visual', {}).get('frames', [])}
    viewed = []
    for index in dict.fromkeys(frames):
        if index not in images:
            raise ValueError(f'帧号 {index} 不在本次准备的材料内。')
        image = images[index]
        _require_hash(root, image['file'], image['sha256'])
        viewed.append({'frame_index': index, 'seconds': image['time_seconds']})
    if row.get('overview'):
        sheet = media.get('overview')
        if not sheet:
            raise ValueError('没有本次画面概览。')
        _require_hash(root, sheet['file'], sheet['sha256'])
    chunks = sorted(media.get('audio', []), key=lambda part: part['source_offset_seconds'])
    verified = set()

    def verify(item):
        key = item['file'], item['sha256']
        if key not in verified:
            if item.get('original') and Path(item['file']).is_absolute():
                source = Path(item['file'])
                if (media['id'] != 'local-' + item['sha256'] or not source.is_file()
                        or digest(source) != item['sha256']):
                    raise ValueError('本地原片已变化或缺失，请重新核对。')
            else:
                _require_hash(root, *key)
            verified.add(key)

    for span in listened:
        if (not isinstance(span, list) or len(span) != 2
                or not all(type(t) in (int, float) and math.isfinite(t) for t in span) or not 0 <= span[0] < span[1]):
            raise ValueError('听音记录须使用原视频秒数，例如 [[0, 2.5]]。')
        cursor, end = span
        for part in chunks:
            start_time = part['source_offset_seconds'] + part['listen_from_seconds']
            until = part['source_offset_seconds'] + part['listen_until_seconds']
            if start_time > cursor + 0.001 or until <= cursor:
                continue
            verify(part)
            cursor = until
            if cursor >= end:
                break
        if cursor < end:
            raise ValueError('听音范围超出已准备且校验通过的音轨。')
        for clip in media.get('target_audio', {}).get('clips', []):
            if clip['start'] < end and span[0] < clip['end']:
                verify(clip)
    return {'frames': viewed, 'overview': row.get('overview', False), 'listened': listened,
            'binding': media.get('source_binding'), 'gaps': media.get('gaps', [])}


def _diff(original, revised, basis):
    if original == revised:
        return []
    if not isinstance(basis, str) or not basis.strip():
        raise ValueError('有改动时须填写 basis，列出相应核查依据。')
    changes = []
    for op, a, b, c, d in opcodes(original, revised):
        if op != 'equal':
            changes.append({'original': original[a:b], 'replacement': revised[c:d], 'source': [a, b],
                            'review': [c, d], 'basis': basis.strip(),
                            'context': original[max(0, a-12):b+12]})
    return changes


def _assess(row, item, media, root):
    if row.get('checked') is not True:
        raise ValueError('请实际读完原文和疑点清单并校对后，将 checked 设为 true。')
    unresolved = row.get('unresolved')
    if not isinstance(unresolved, list) or not all(isinstance(t, str) and t.strip() for t in unresolved):
        raise ValueError('unresolved 请列出未解词句、位置及核查方式，没有则填空数组。')
    checked = _checked_files(row, media, root)
    notes = _require_hash(root, item['suspects'], item['suspects_sha256'])
    _require_hash(root, notes.with_suffix('.json'), item['report_sha256'])
    if item['prior']:
        _require_hash(root, item['prior']['file'], item['prior']['sha256'])
    source = inside(root, item['source'])
    draft = inside(root, item['draft'])
    original = source.read_text(encoding='utf-8-sig')
    revised = draft.read_text(encoding='utf-8-sig')
    if not revised.strip() or draft == source:
        raise ValueError('校对稿必须独立另存并包含正文。')
    changes = _diff(original, revised, row.get('basis'))
    return {**item, 'source_hash': digest(source), 'draft_hash': digest(draft),
            'characters': len(revised.strip()), 'original_characters': len(original.strip()),
            'changes': changes, 'checked': checked, 'unresolved': unresolved}


def _quote(text):
    return json.dumps(text, ensure_ascii=False)


def _render(task_id, items, gaps):
    lines = [f'# 校对检查 · {task_id}', '', '核查方式与范围由校对者登记，工具仅校验所列材料和文本差异。']
    for item in items:
        checked = item['checked']
        lines.extend(['', f"## {item['number']} · {item['id']}", '',
                      '原稿 ' + item['source'], '校对稿 ' + item['draft'],
                      f"正文 {item['original_characters']} → {item['characters']} 字，已通读文本。",
                      '看过概览' if checked['overview'] else '未查看概览',
                      '实看帧 ' + (_quote(checked['frames']) if checked['frames'] else '无'),
                      '回听区间（秒） ' + (_quote(checked['listened']) if checked['listened'] else '未回听'),
                      '未解疑点 ' + ('、'.join(item['unresolved']) or '无未解疑点')])
        if 'independent' in item:
            step = item['independent']
            lines.append('首读待核对原词 ' + _quote(step['questions']) + '，补核区间 ' + _quote(step['windows']))
        if not checked['frames'] and not checked['overview'] and not checked['listened']:
            lines.append('仅文本校对，未独立核实画面和原音。')
        if checked['gaps'] or item['notices']:
            lines.append('准备缺口 ' + _quote([*checked['gaps'], *item['notices']]))
        if not item['changes']:
            lines.append('无改动')
        for edit in item['changes']:
            lines.append(f"- 原文 {edit['source'][0]}–{edit['source'][1]} "
                         f"{_quote(edit['original'])} → {_quote(edit['replacement'])}，依据 {_quote(edit['basis'])}")
    if gaps:
        lines.extend(['', '## 未覆盖部分', '', _quote(gaps)])
    return '\n'.join(lines) + '\n'


def check_path(task, file, root, name):
    path = inside(root, file)
    checks = workflow.task_path(task['id'], root).parent / 'checks'
    if (path.parent.parent != checks or path.name != name
            or not re.fullmatch('proof-[a-f0-9]{16}', path.parent.name)):
        raise ValueError('请使用本任务 prepare 返回的原校对单。')
    return path


def _load(task, file, root):
    path = check_path(task, file, root, 'review.json')
    form = read_json(path)
    if not isinstance(form, dict) or form.get('task') != task['id']:
        raise ValueError('校对单所属任务不符。')
    basis = read_json(_require_hash(root, path.with_name('basis.json'), form.get('basis_sha256')))
    if basis['task'] != task['id'] or proof.binding(task, root) != basis['binding']:
        raise ValueError('原文、序号或任务范围已改变，请重新准备。')
    edited = basis.get('edited_delivery')
    if edited:
        _require_hash(root, edited['file'], edited['sha256'])
    media = read_json(_require_hash(root, basis['media'], basis['media_sha256']))
    ids = [i['id'] for i in task['results']]
    for rows in (form.get('items'), basis['items'], media['items']):
        if not isinstance(rows, list) or [e.get('id') for e in rows if isinstance(e, dict)] != ids or len(rows) != len(ids):
            raise ValueError('校对单须逐条对应本批原始顺序。')
    snapshot = None
    if basis.get('protocol'):
        from . import astra
        snapshot = astra.verify(path.parent, basis, media, root)
    checked = [_assess(row, item, materials, root)
               for row, item, materials in zip(form['items'], basis['items'], media['items'])]
    if snapshot:
        for item, step in zip(checked, snapshot['items'], strict=True):
            item['independent'] = step
    token = proof.fingerprint([digest(path), [x['draft_hash'] for x in checked]])
    return basis, checked, token, path.parent.parent


def _record(task, basis, items, token, folder, root):
    sequence = max((int(m[1]) for f in folder.glob('校对检查-v*.md')
                    if (m := re.fullmatch(r'校对检查-v(\d+)\.md', f.name))), default=0) + 1
    record = folder / f'校对检查-v{sequence}.md'
    content.immutable(record, _render(task['id'], items, basis['gaps']).encode('utf-8'))
    data = {'task': task['id'], 'items': items, 'gaps': basis['gaps'], 'token': token}
    content.immutable(record.with_suffix('.json'), json.dumps(data, ensure_ascii=False, indent=2).encode())
    return {'file': relative(root, record), 'version': sequence, 'sha256': digest(record), 'token': token,
            'data': relative(root, record.with_suffix('.json')), 'data_sha256': digest(record.with_suffix('.json'))}


def _validate_receipt(task, record, root):
    _require_hash(root, record['file'], record['sha256'])
    _require_hash(root, record['data'], record['data_sha256'])
    registered = content.checked_content(task, 'review', root)
    expected = [{'id': e['id'], 'sha256': e['sha256']} for e in registered]
    for delivery in [task.get('delivery') or {}, *reversed(task.get('delivery_history', []))]:
        if (delivery.get('kind') == 'review' and delivery.get('source_basis') == expected
                and delivery.get('numbers') == content.numbers(task, root)
                and delivery.get('gaps') == workflow.coverage_gaps(task, root)):
            _require_hash(root, delivery['file'], delivery['sha256'])
            return delivery
    return None


def _collect(basis, kb, module, root):
    if not module:
        return {'status': 'not_requested'}
    try:
        if basis['no_save'] or not kb['save_this_task'] or module not in kb.get('modules', []):
            raise ValueError('本任务或目标方向未授权保存。')
        with artifact_lock(personal_vault.home(root) / 'control', wait_timeout=2):
            saved = personal_vault.collect(basis['task'], module, root)
        return {k: saved[k] for k in ('id', 'status', 'files', 'coverage_gaps', 'error') if k in saved}
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
        return {'status': 'not_saved', 'error': str(exc)}


def finish(task_id, file, collect, root):
    with background.task_lock(task_id, root):
        task = workflow.load(task_id, root)
        if processes.alive(background.record(task_id, root)) or task.get('publication') or task['status'] in {
                'publishing', 'published', 'publication_unknown', 'running', 'transcribing_in_background'}:
            raise ValueError('任务正在运行或已进入发布流程，保留现场。')
        content.originals(task, root)
        basis, items, token, folder = _load(task, file, root)
        entries = task.get('review', {}).get('files', [])
        same = bool(entries) and all(e.get('check', {}).get('token') == token for e in entries)
        if same:
            record = entries[0]['check']
        else:
            if proof.fingerprint(task.get('review')) != basis['prior']:
                raise ValueError('此校对单已过期，请保留新稿并重新准备。')
            record = _record(task, basis, items, token, folder, root)
            blocked = basis['no_save'] or proof.no_save(task_id, root) or proof.knowledge(root, task_id).get('skipped')
            details = {i['id']: {'check': record, 'project': i['project'].get('name'),
                                 'cached_only': basis.get('cached_only', False), 'learn': not blocked} for i in items}
            task = content.register_content(task_id, [inside(root, i['draft']) for i in items],
                                            'review', root, proof_by_id=details)
        learned = task.get('learning', {})
        delivery = _validate_receipt(task, record, root) if same else None
        if not delivery:
            task = content.deliver(task_id, 'review', root)
            delivery = _validate_receipt(task, record, root)
            if not delivery:
                raise ValueError('交付文件和校对稿版本不一致。')
        kb = proof.knowledge(root, task_id)
        if basis['no_save'] or proof.no_save(task_id, root):
            kb.update(skipped=True, save_this_task=False)
        saving = _collect(basis, kb, collect, root)
        notices = []
        if learned.get('status') == 'pending':
            notices.append('已交付校对稿，纠错记忆写入失败，可用 lexicon learn 补建。')
        if saving.get('status') == 'not_saved':
            notices.append('已交付校对稿，本次未入库。' + saving['error'])
        return {'id': task_id, 'status': task['status'], 'review_completed': not bool(basis['gaps']),
                'tell_user': ''.join(notices),
                'reused': same, 'checks': record, 'delivery': delivery, 'learning': learned,
                'coverage': {'reviewed': len(items), 'numbers': delivery['numbers'], 'gaps': basis['gaps'],
                             'unresolved_count': sum(len(i['unresolved']) for i in items),
                             'text_characters': sum(i['characters'] for i in items)},
                'summary': [{'number': i['number'], 'characters': i['characters'], 'changes': len(i['changes']),
                             'unresolved': i['unresolved'], 'checked': i['checked']} for i in items],
                'knowledge': kb, 'saving': saving, 'cloud_asr_called': False}
