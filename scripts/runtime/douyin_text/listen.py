"""Bounded, in-memory audio transport for the current multimodal host."""
from __future__ import annotations

import base64
import json
import math
from pathlib import Path
import subprocess

from .common import ROOT

SECONDS = 55
RATE = 24000


def _run(command, data=None):
    try:
        result = subprocess.run(command, input=data, capture_output=True, timeout=40,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError('读取音轨超时，请缩小时间范围或检查原片') from exc
    if result.returncode:
        raise RuntimeError('本机媒体工具无法读取或转换音轨，请检查媒体格式和 FFmpeg。')
    return result.stdout


def _seconds(value):
    try:
        n = float(value)
        return n if math.isfinite(n) and n > 0 else None
    except (ValueError, TypeError):
        return None


def inspect(path):
    path = Path(path).expanduser().resolve(strict=True)
    if not path.is_file():
        raise ValueError('请提供本地音视频文件')
    info = json.loads(_run(['ffprobe', '-v', 'error', '-protocol_whitelist', 'file,pipe',
                            '-show_entries', 'stream=codec_type,duration,start_time:format=duration,start_time',
                            '-of', 'json', str(path)]))
    stream = next((s for s in info.get('streams', []) if s.get('codec_type') == 'audio'), None)
    if stream is None:
        raise ValueError('原片没有音轨，可按需要查看画面。')
    container = info.get('format', {})
    def start_time(row):
        value = row.get('start_time')
        return 0. if value in (None, 'N/A') else float(value)
    offset = start_time(stream) - start_time(container)
    return {'file': str(path), 'audio_duration': _seconds(stream.get('duration')),
            'duration': _seconds(container.get('duration')), 'audio_offset': round(offset, 6)}


def _pcm(info, start, seconds):
    seek = max(0, start + info['audio_offset'])
    return _run(['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-ss', str(seek),
                 '-protocol_whitelist', 'file,pipe', '-i', info['file'], '-map', '0:a:0',
                 '-t', str(seconds), '-ar', str(RATE), '-ac', '1', '-f', 's16le', 'pipe:1'])


def verified_end(path, info, heard):
    if type(heard) not in (int, float) or not math.isfinite(heard) or heard <= 0:
        raise ValueError('需要提供实际听到的音轨末尾秒数。')
    total = info.get('audio_duration')
    if total is None:
        # Matroska can omit stream duration. Check both sides of the reported
        # endpoint without decoding the entire recording or trusting video length.
        start = max(0., heard - .5)
        pcm = _pcm({**info, 'file': str(path)}, start, 1.)
        if not pcm:
            raise ValueError('听取范围超出可解码音轨。')
        total = round(start + len(pcm) / (RATE * 2), 6)
    if abs(total - heard) > .1:
        raise ValueError('尚未确认完整音轨覆盖，不能登记完整逐字稿。')
    return total


def window(path, start, seconds):
    if not math.isfinite(start) or start < 0 or not _seconds(seconds) or seconds > SECONDS:
        raise ValueError(f'开始秒数应非负，每次最多 {SECONDS} 秒。')
    info = inspect(path)
    total = info['audio_duration']
    if total is not None and start >= total:
        raise ValueError('起点超出音轨时长。')
    command = ['ffmpeg', '-nostdin', '-v', 'error', '-xerror']
    raw = ['-ar', str(RATE), '-ac', '1', '-f', 's16le']
    # Look ahead only for unknown lengths, including an exact window boundary.
    pcm = _pcm(info, start, seconds if total else seconds + .05)
    limit = round(seconds * RATE) * 2
    eof = len(pcm) <= limit
    pcm = pcm[:limit]
    actual = len(pcm) / (RATE * 2)
    if not actual:
        raise ValueError('该时间段没有可解码的声音。')
    end = round(start + actual, 6)
    if total and end < min(total, start + seconds) - .1:
        raise ValueError(f'音轨在 {end} 秒提前中断，不能视为已覆盖。')
    if total and start + seconds >= total and abs(total - end) <= .04:
        end = total
    done = end >= total if total else eof
    encoded = _run(command + [*raw, '-i', 'pipe:0', '-c:a', 'libmp3lame', '-b:a', '56k', '-f', 'mp3', 'pipe:1'], pcm)
    if not encoded or len(encoded) > 740000:
        raise RuntimeError('音频传输大小异常，请缩短时间窗。')
    return {**info, 'status': 'audio_ready', 'start': start, 'end': end,
            'next_start': None if done else end, 'transcribed': False,
            'audio': {'type': 'audio', 'mimeType': 'audio/mpeg', 'data': base64.b64encode(encoded).decode()}}


def main(argv):
    from .messages import ArgumentParser
    parser = ArgumentParser(prog='listen', description='为宿主准备当前一段声音，无独立识别服务')
    parser.add_argument('source')
    parser.add_argument('--start', type=float, default=0)
    parser.add_argument('--seconds', type=float, default=SECONDS)
    parser.add_argument('--emit', action='store_true', help='返回音频块，仅供支持声音输入的宿主转交')
    parser.add_argument('--cached-only', action='store_true')
    args = parser.parse_args(argv)
    path = args.source
    if 'http' in path.lower():
        try:
            local = Path(path).is_file()
        except OSError:
            local = False
    else:
        local = True
    if not local:
        path = path.replace(r'\://', '://')
        from .review import direct
        path = direct(path, ROOT, cached_only=args.cached_only)['file']
    result = window(path, args.start, args.seconds) if args.emit else inspect(path)
    print(json.dumps(result, ensure_ascii=False, separators=(',', ':')))
    return 0
