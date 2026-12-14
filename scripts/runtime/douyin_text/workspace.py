from __future__ import annotations

import hashlib
import os
import re
import tempfile
from pathlib import Path
from urllib.parse import quote

from .common import config, inside, read_json, write_json

MARKER = '.local/workspace-layout.json'
RESULTS = ('转写文稿', '内容分析', '创作文案', '字幕文件', '博主研究')
PURPOSES = {'transcribe': '转写', 'analyze': '分析', 'rewrite': '改写', 'ingest': '入库', 'compile': '整理知识'}
START = """# 你好，我是承意。承你所想，会你所意。

直接在聊天里发视频、链接或文稿，说一句“把这条转成文字”就能开始。

- [我的素材](我的素材/) 可以放视频、音频和文稿。也能直接给原路径，不用搬文件。
- [我的成果](我的成果/) 按类型存放文件。[成果清单](我的成果/清单.md) 还可以找旧任务的交付物。
- [进行中](我的任务/进行中/清单.md) 和 [已完成](我的任务/已完成/清单.md) 记录正式任务。说“继续上次的分析”就能接着做。
- [知识库入口](知识库入口.md) 说明如何单独建库或接入已有资料。

只在聊天里交付的内容不会自动存成文件。想留一份时说“保存到我的成果”。
清单可以让承意刷新。底层任务记录、配置和缓存由承意管理，请保留原位置。
"""


def result_folder(root, task_id, category):
    folder = Path('我的成果', category) if (root / MARKER).is_file() else Path('outputs/deliveries')
    return inside(root, folder / task_id)


def creator_folder(root, task):
    old = inside(root, Path('outputs/creators') / task['account_key'] / 'reports' / task['id'])
    if old.exists() or not (root / MARKER).is_file():
        return old
    return result_folder(root, task['id'], '博主研究')


def _page(root, name, body, preserved):
    path = inside(root, name)
    if path != root / name:
        raise ValueError('工作区页面不能指向其他位置')
    data = body.encode('utf-8')
    prefix = b'<!-- cy-charmyee ' + hashlib.sha256(data).hexdigest().encode() + b' -->\n'
    if path.exists():
        existing = path.read_bytes()
        if existing == prefix + data:
            return
        header, _, old = existing.partition(b'\n')
        if header != b'<!-- cy-charmyee ' + hashlib.sha256(old).hexdigest().encode() + b' -->':
            preserved.append(name)
            return
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        stream.write(prefix + data)
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def _link(folder, label, path):
    target = Path(os.path.relpath(path, folder)).as_posix()
    return f'[{label}]({quote(target, safe="/.")})'


def _records(root, skipped):
    for record in (root / 'runs').glob('*/task.json'):
        task_id = record.parent.name
        if not re.fullmatch(r'(?:dy|creator)-[a-f0-9]{16}', task_id):
            continue
        try:
            task = read_json(inside(root, record))
            if task['id'] != task_id:
                raise ValueError
            done = task.get('status') in ('completed', 'published')
            kind = PURPOSES.get(task.get('purpose'), '素材处理')
            files = []
            for entry, title in [('delivery', '文稿'), ('analysis', '分析')]:
                source = (task.get(entry) or {}).get('file')
                if source and inside(root, source).is_file():
                    files.append((title, inside(root, source)))
            if task_id.startswith('creator-'):
                kind = '博主研究' if task['mode'] == 'analyze' else '博主下载'
                report = creator_folder(root, task)
                if (report / '报告.md').is_file():
                    files.append(('报告', report / '报告.md'))
                    done = bool(read_json(report / '采集与处理状态.json')['complete'])
            yield str(task.get('created') or task.get('updated') or '')[:10], task_id, kind, done, files
        except (OSError, KeyError, ValueError, TypeError, AttributeError):
            skipped.append(task_id)


def refresh(root):
    skipped, preserved = [], []
    groups = {'进行中': [], '已完成': []}
    results = []
    for date, task_id, kind, done, files in sorted(_records(root, skipped), reverse=True):
        state = '已完成' if done else '进行中'
        label = f'- {date} {kind} `{task_id}`'
        row = label + ' ' + _link(root / '我的任务' / state, '任务记录', root / 'runs' / task_id / 'task.json')
        for title, path in files:
            row += ' ' + _link(root / '我的任务' / state, title, path)
            results.append(label + ' ' + _link(root / '我的成果', title, path))
        groups[state].append(row)
    for state, rows in groups.items():
        _page(root, f'我的任务/{state}/清单.md', f'# {state}\n\n' + '\n'.join(rows or ['暂无任务。']) + '\n', preserved)
    links = ' · '.join(_link(root / '我的成果', name, root / '我的成果' / name) for name in RESULTS)
    _page(root, '我的成果/清单.md', f'# 我的成果\n\n{links}\n\n## 已登记的文稿与报告\n\n' +
          '\n'.join(results or ['暂无记录。']) + '\n', preserved)
    vault = config(root).get('vault_root')
    status = f'已配置的独立知识库在 `{vault}`。是否允许收录取决于你的授权。' if vault else '尚未配置知识库。可以说“帮我建一个知识库”或“接入已有知识库”。'
    _page(root, '知识库入口.md', f'# 知识库入口\n\n{status}\n\n建库和自动收录分开确认。这里不存放知识库正文。\n', preserved)
    return {'start': str(root / '开始使用.md'), 'tasks': {key: len(rows) for key, rows in groups.items()},
            'preserved': preserved, 'skipped': skipped}


def initialize(root):
    for folder, names in [('我的素材', ('视频', '音频', '文稿')), ('我的成果', RESULTS)]:
        for name in names:
            inside(root, Path(folder, name)).mkdir(parents=True, exist_ok=True)
    result = refresh(root)
    _page(root, '开始使用.md', START, result['preserved'])
    if not (root / MARKER).exists():
        write_json(inside(root, MARKER), {'version': 1})
    return result
