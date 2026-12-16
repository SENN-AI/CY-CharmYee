"""Opt-in discovery for a dedicated, local Markdown search index."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import stat
from urllib.parse import quote

from . import personal_vault as kb
from .common import artifact_lock, read_json, write_json
from .library import safe_path

MARKER = '<!-- cy-search:'
MAX_BYTES = 2_000_000


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _stamp(info):
    # Windows Python 3.12 can report different ctimes for lstat and fstat after an edit.
    extra_time = info.st_birthtime_ns if os.name == 'nt' else info.st_ctime_ns
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, extra_time]


def _walk(folder, vault, exclude):
    for file in folder.iterdir():
        name = file.name
        if (name.startswith('.') or name != name.rstrip(' .') or ':' in name or '\\' in name
                or any(ord(c) < 32 for c in name) or exclude.search(file.relative_to(vault).as_posix())):
            continue
        info = file.lstat()
        if stat.S_ISLNK(info.st_mode) or file.is_junction():
            continue
        if stat.S_ISDIR(info.st_mode):
            yield from _walk(file, vault, exclude)
        elif (stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and file.suffix.lower() == '.md'
              and 0 < info.st_size <= MAX_BYTES):
            yield file, _stamp(info)


def _eligible(file, stamp, reject):
    with file.open('rb') as stream:
        if _stamp(os.fstat(stream.fileno())) != stamp:
            raise ValueError('笔记在检查时已变化，请重试。')
        data = stream.read(MAX_BYTES + 1)
    if _stamp(file.lstat()) != stamp or len(data) != stamp[2]:
        raise ValueError('笔记在读取时已变化，请重试。')
    try:
        body = data.decode('utf-8-sig')
    except UnicodeDecodeError:
        return False
    return bool(body.strip()) and not reject.search(body)


def _scan(vault, folders, modules, exclude, reject, previous):
    files = {}
    for relative, domain in folders.items():
        if domain not in kb.DOMAINS:
            raise ValueError('自动检索目录需要指定有效的知识方向。')
        if domain not in modules:
            continue
        folder = safe_path(vault, relative)
        if folder == vault or exclude.search(folder.relative_to(vault).as_posix()):
            raise ValueError('自动检索目录无效或已被排除。')
        for file, stamp in _walk(folder, vault, exclude):
            name = file.relative_to(vault).as_posix()
            prior = previous.get(name)
            if prior and prior['stamp'] == stamp:
                files[name] = prior
            else:
                files[name] = {'stamp': stamp, 'include': _eligible(file, stamp, reject)}
    return files


def _render(files):
    lines = []
    last = None
    for rel in sorted((Path(name) for name, record in files.items() if record['include']),
                      key=lambda p: (p.parent.as_posix(), p.name)):
        if last != rel.parent:
            last = rel.parent
            lines.extend(['', '## ' + _label(last.as_posix()), ''])
        link = re.sub(r'[%#? ()<>\[\]]', lambda m: quote(m[0]), rel.as_posix())
        lines.append(f'- [{_label(rel.stem)}]({link})')
    return ('\n'.join(lines) + '\n').encode('utf-8')


def _label(text):
    return text.replace('[', '【').replace(']', '】').replace('<', '＜').replace('>', '＞')


def _update(index, files):
    if index.is_symlink() or not index.is_file() or index.stat().st_nlink != 1:
        raise ValueError('需要独立的本地 index.md，不能使用链接。')
    original = index.read_bytes()
    prefix, marker, rest = original.partition(MARKER.encode())
    signature, separator, body = rest.partition(b' -->\n')
    if not marker or not separator or signature != _digest(body).encode():
        raise ValueError('index.md 自动检索区域缺失或已被手改，已保留原文件，请核对。')
    if b'[[' in prefix or b'](' in prefix:
        raise ValueError('自动检索索引的说明区不能含其他笔记链接，请核对。')
    updated = _render(files)
    if body != updated:
        data = prefix + marker + _digest(updated).encode() + separator + updated
        kb.atomic(index, data, _digest(original))


def refresh(root):
    directory = kb.home(root)
    policy = directory / 'auto-index.json'
    if not policy.exists() and not policy.is_symlink():
        return
    if not policy.is_file() or policy.resolve() != policy or policy.stat().st_nlink != 1:
        raise ValueError('自动检索设置不能使用链接。')
    with artifact_lock(directory / 'control', wait_timeout=10):
        value = kb.require(root, collection=False)
        vault = Path(value['vault_root'])
        options = read_json(policy)
        if (not isinstance(options, dict) or options.get('vault_root') != str(vault)
                or vault.resolve() != vault or kb.rules(vault) != value['rules']):
            raise ValueError('知识库路径或规则已改变，请核对自动检索范围。')
        folders = options.get('folders')
        if not isinstance(folders, dict) or not folders:
            raise ValueError('请指定允许自动检索的库内目录和方向。')
        try:
            exclude = re.compile(options['exclude_path'], re.I)
            reject = re.compile(options['exclude_text'], re.I)
        except (KeyError, TypeError, re.error) as exc:
            raise ValueError('自动检索的路径或正文排除规则无效。') from exc
        cache = directory / 'auto-index-cache.json'
        database = root / '.local/search.sqlite'
        for path in (cache, database):
            if path.is_symlink() or (path.exists() and (not path.is_file() or path.stat().st_nlink != 1)):
                raise ValueError('自动检索缓存不能使用链接或其他特殊文件。')
        saved = read_json(cache) if cache.is_file() else {}
        key = kb.fingerprint([options, value['modules']])
        previous = saved['files'] if saved.get('key') == key else {}
        files = _scan(vault, folders, value['modules'], exclude, reject, previous)
        index = vault / 'index.md'
        if (saved.get('key') == key and files == previous and index.is_file()
                and saved.get('index') == _stamp(index.lstat()) and database.is_file()):
            return
        _update(index, files)
        from .search import refresh_knowledge
        refresh_knowledge(root)
        write_json(cache, {'key': key, 'files': files, 'index': _stamp(index.lstat())})
