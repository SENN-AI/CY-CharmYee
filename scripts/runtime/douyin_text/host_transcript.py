from __future__ import annotations

import math
from pathlib import Path

from . import background, listen, workflow
from .common import artifact_lock, digest, inside, now, read_json, relative


def pending(job, path, root):
    info = listen.inspect(path)
    if path.is_relative_to(root):
        info['file'] = relative(root, path)
    return {**info, 'id': job['id'], 'status': 'needs_listening', 'source_sha256': digest(path)}


def _register(job, task, request, file, root, *, allow_no_speech=False):
    path = Path(request['file'])
    if not path.is_absolute():
        path = inside(root, path)
    data = read_json(file)
    if not isinstance(data, dict) or request['status'] != 'needs_listening':
        raise ValueError('该作品没有待登记的听写任务。')
    checksum = digest(path)
    if (data.get('source_sha256') != checksum or request['source_sha256'] != checksum
            or (job['id'].startswith('local-') and job['id'] != 'local-' + checksum)):
        raise ValueError('音视频和听稿的来源校验不符，请核对原片。')
    heard = data.get('heard_until')
    total = listen.verified_end(path, request, heard)
    offset = request.get('audio_offset', 0.)
    text = data.get('text')
    no_speech = data.get('no_speech', False)
    if not isinstance(no_speech, bool):
        raise ValueError('no_speech 只能填写布尔值。')
    if no_speech:
        if not allow_no_speech or text or data.get('segments'):
            raise ValueError('只有听完且确认全程无人声口播的博主作品才可单独登记无口播。')
        return {'status': 'no_speech_detected', 'created': now(), 'engine': 'host',
                'source_media_sha256': checksum, 'duration': total, 'heard_until': heard,
                'audio_offset': offset}
    if not isinstance(text, str) or not text.strip():
        raise ValueError('缺少听写正文，不能将空白登记为逐字稿。')
    segments = data.get('segments', [])
    timing = data.get('timing_source')
    if not isinstance(segments, list) or (segments and (not isinstance(timing, str) or not timing.strip())):
        raise ValueError('带时间的文稿需说明真实时间来源。')
    timebase = data.get('timebase', 'audio')
    if timebase not in ('audio', 'video'):
        raise ValueError('分句时间基准应为 audio 或 video。')
    origin = offset if timebase == 'video' else 0.
    previous = max(0., origin)
    for cue in segments:
        if not isinstance(cue, dict) or not isinstance(cue.get('text'), str) or not cue['text'].strip():
            raise ValueError('分句正文无效。')
        start, end = cue.get('start'), cue.get('end')
        if (any(type(t) not in (int, float) or not math.isfinite(t) for t in (start, end))
                or not previous <= start < end <= origin + total + .1):
            raise ValueError('分句时间越界或重叠。')
        previous = end
        if timebase == 'audio' and offset:
            cue.update(start=round(start + offset, 6), end=round(end + offset, 6))
            if not 0 <= cue['start'] < cue['end']:
                raise ValueError('分句时间超出原片。')
    if segments and ''.join(''.join(c['text'] for c in segments).split()) != ''.join(text.split()):
        raise ValueError('字幕与正文不一致。')
    result = {'created': now(), 'engine': 'host', 'asr_profile': 'host-v1',
              'source': {key: job[key] for key in ('id', 'source', 'title', 'author', 'published') if key in job},
              'source_media_sha256': checksum, 'text': text.strip(), 'segments': segments,
              'duration': total, 'heard_until': heard, 'timing_source': timing,
              'audio_offset': offset, 'timebase': 'video'}
    version = workflow.version_for({**task, 'asr_profile': 'host-v1'})
    target = inside(root, Path('outputs') / job['id'] / version)
    with artifact_lock(inside(root, Path('.cache') / job['id'] / version)):
        if target.exists() and any(target.iterdir()):
            raise ValueError('已有转写版本，保留原件，请先续办或明确另存新任务。')
        return workflow.write_result(result, target, root)


def attach(task_id, item_id, file, root):
    if task_id.startswith('creator-'):
        return _creator(task_id, item_id, file, root)
    with background.task_lock(task_id, root):
        task = workflow.load(task_id, root)
        requests = {row['id']: row for row in workflow.pending_listening(task)}
        if item_id not in requests:
            raise ValueError('该作品不在当前任务待听清单。')
        jobs = read_json(workflow.task_path(task_id, root).parent / 'jobs.json')
        job = next((j for j in jobs if j['id'] == item_id), None)
        if not job or any(row['id'] == item_id for row in task['results']):
            raise ValueError('请先核对原任务清单，不能覆盖已登记内容。')
        entry = _register(job, task, requests.pop(item_id), file, root)
        task['results'].append({**entry, 'number': job['number']})
        task['results'].sort(key=lambda row: row.get('number', 0))
        task['listening'] = list(requests.values())
        if requests:
            task['status'] = 'needs_listening'
        else:
            task['status'] = 'incomplete' if workflow.coverage_gaps(task, root) else 'awaiting_review'
        workflow.save(task, root)
        workflow.generate_missing(task, root)
        workflow.save(task, root)
        return workflow.suspect_summary(task, root)


def _creator(task_id, item_id, file, root):
    from . import creator
    task = creator.load(task_id, root)
    with artifact_lock(creator.account_dir(task, root)):
        task = creator.load(task_id, root)
        creator.require_online_task(task)
        item = task['items'].get(item_id, {})
        post = next((p for p in creator.records(task, root) if p['id'] == item_id), None)
        if not post or item.get('speech', {}).get('status') != 'needs_listening':
            raise ValueError('该博主作品没有待登记的听写任务。')
        asset = item['media']['asset']
        if item['speech']['source_sha256'] != asset['sha256']:
            raise ValueError('原片来源已变化。')
        item['speech'] = _register(creator.speech_job(post, asset), creator.speech_task(post),
                                   item['speech'], file, root, allow_no_speech=True)
        if not any(i.get('speech', {}).get('status') == 'needs_listening' for i in task['items'].values()):
            task['status'] = 'awaiting_visual_analysis'
        state = creator.book(task, root)
        state['items'][item_id] = item
        creator.save_book(task, state, root)
        creator.save(task, root)
        return creator.summary(task, root)
