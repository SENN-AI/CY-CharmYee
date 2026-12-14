from __future__ import annotations

import bisect
import math
from pathlib import Path
import shutil
import subprocess

from . import media
from .common import digest, inside, relative


MODES = {
    'speech': ('subtitle', 12, '人名、数字、专有词与否定句'),
    'software': ('content', 20, '产品界面、操作顺序和参数'),
    'game': ('action', 24, '实际画面变化、专名和解说对应位置'),
    'product': ('content', 20, '商品、规格、价格和演示'),
    'interview': ('content', 18, '发言人切换、姓名和上下文'),
    'analysis': ('content', 120, '保留全片变化点和时间线覆盖，另做内容分析'),
}


def infer(report):
    fields = report['context']
    heading = ' '.join([fields['title'], fields['description'], *fields['tags']])
    if any(word in heading for word in ('访谈', '采访', '专访', '对谈', '圆桌')):
        return 'interview'
    profiles = {'软件与智能工具': 'software', '内容制作': 'software', '电商商品': 'product', '电竞赛事': 'game',
                '对峙与竞技游戏': 'game', '团队对战解说': 'game', '表格与办公': 'software'}
    for label in report['domains']:
        if label in profiles:
            return profiles[label]
    return 'speech'


def plan(report, mode, maximum):
    mode = infer(report) if mode == 'auto' else mode
    strategy, budget, purpose = MODES[mode]
    limit = maximum if maximum is not None else budget
    if not 1 <= limit <= 1200:
        raise ValueError('帧数上限须在 1～1200 之间。')
    grouped, untimed = {}, 0
    for row in (*report['items'], *report['checkpoints']):
        start, end = row.get('start'), row.get('end')
        if not all(isinstance(t, (int, float)) and math.isfinite(t) for t in (start, end)) or not 0 <= start < end:
            untimed += 1
            continue
        priority = row.get('priority') or ('medium' if row.get('kind') in {'name', 'latin'} else 'low')
        rank = {'high': 0, 'medium': 1, 'low': 2}[priority]
        group = grouped.setdefault((start, end), {'start': start, 'end': end, 'rank': rank, 'reasons': []})
        group['rank'] = min(group['rank'], rank)
        reason = row.get('match') or row.get('type_label') or row['kind']
        if reason not in group['reasons']:
            group['reasons'].append(reason)
    ranges = sorted(grouped.values(), key=lambda x: (x['rank'], x['start']))
    return {'mode': mode, 'strategy': strategy, 'maximum': limit, 'purpose': purpose,
            'ranges': ranges, 'untimed': untimed, 'reviewed': False}


def select(points, indices, ranges, maximum, start, end, preserve_timeline):
    if not indices or not ranges:
        return indices, []
    first = bisect.bisect_left(points, start)
    last = bisect.bisect_right(points, end) - 1
    selected = set()
    requested = []
    for row in ranges:
        midpoint = (row['start'] + row['end']) / 2
        if start <= midpoint <= end:
            frame = min(last, max(first, bisect.bisect_left(points, midpoint)))
            if row['start'] <= points[frame] <= row['end']:
                requested.append(frame)
    reserve = min(len(indices), max(2, math.ceil(maximum * 2/3)) if preserve_timeline else min(3, maximum//3))
    if maximum == 1:
        reserve = 1 if preserve_timeline else 0
    for i in range(reserve):
        selected.add(indices[round(i*(len(indices)-1)/max(1, reserve-1))])
    for frame in requested:
        if len(selected) >= maximum:
            break
        selected.add(frame)
    candidates = [i for i in indices if i not in selected]
    gaps = min(maximum-len(selected), len(candidates))
    selected.update(candidates[int((n + 0.5) * len(candidates) / gaps)] for n in range(gaps))
    return sorted(selected), requested


def overview(visual, folder: Path, root: Path):
    frames = visual.get('frames', [])
    if not frames:
        return None
    count = min(12, len(frames))
    samples = [frames[round(i * (len(frames)-1) / max(count-1, 1))] for i in range(count)]
    columns = min(4, count)
    target = folder / 'overview.jpg'
    target.parent.mkdir(parents=True, exist_ok=True)
    layout = f'tile={columns}x{math.ceil(count/columns)}:nb_frames={count}:padding=3'
    command = [shutil.which('ffmpeg') or 'ffmpeg', '-nostdin', '-loglevel', 'error', '-f', 'image2pipe',
               '-vcodec', 'mjpeg', '-i', 'pipe:0', '-vf',
               'scale=360:300:force_original_aspect_ratio=decrease,pad=360:300:(ow-iw)/2:(oh-ih)/2,' + layout,
               '-frames:v', '1', '-q:v', '3', str(target)]
    subprocess.run(command, input=b''.join(inside(root, f['file']).read_bytes() for f in samples),
                   capture_output=True, check=True, timeout=60, creationflags=media._hidden())
    return {'file': relative(root, target), 'sha256': digest(target), 'columns': columns,
            'cells': [{k: f[k] for k in ('frame_index', 'time_seconds')} for f in samples], 'reviewed': False}


def audio_windows(chunks, plan, folder: Path, root: Path):
    clips, omitted = [], 0
    for row in plan['ranges']:
        covered = row['start']
        for chunk in sorted(chunks, key=lambda c: c['source_offset_seconds']):
            if len(clips) >= 12 or covered >= row['end']:
                break
            origin = chunk['source_offset_seconds']
            a = max(chunk['listen_from_seconds'], row['start'] - origin - 0.6)
            b = min(chunk['listen_until_seconds'], row['end'] - origin + 0.6)
            if b <= a or origin + b <= row['start'] or origin + a >= row['end']:
                continue
            if b-a > 30 or origin+b <= covered:
                continue
            if chunk.get('original'):
                clips.append({**chunk, 'start': origin+a, 'end': origin+b, 'listen_from_seconds': a,
                              'listen_until_seconds': b, 'reasons': row['reasons']})
                if origin+a <= covered+0.001:
                    covered = max(covered, origin+b)
                continue
            target = folder / f'clip-{len(clips)+1:03d}.wav'
            target.parent.mkdir(parents=True, exist_ok=True)
            command = [shutil.which('ffmpeg') or 'ffmpeg', '-nostdin', '-loglevel', 'error', '-ss', str(a),
                       '-i', str(inside(root, chunk['file'])), '-t', str(b-a), '-vn', '-ac', '1', '-ar', '16000',
                       '-c:a', 'pcm_s16le', str(target)]
            subprocess.run(command, capture_output=True, check=True, timeout=45, creationflags=media._hidden())
            if not target.is_file() or target.stat().st_size < 100:
                raise ValueError('疑点音频没有可听取内容。')
            clips.append({'file': relative(root, target), 'sha256': digest(target), 'start': origin+a,
                          'end': origin+b, 'listened': False, 'reasons': row['reasons']})
            if origin+a <= covered+0.001:
                covered = max(covered, origin+b)
        omitted += int(covered+0.001 < row['end'])
    return {'clips': clips, 'omitted': omitted, 'listened': False}
