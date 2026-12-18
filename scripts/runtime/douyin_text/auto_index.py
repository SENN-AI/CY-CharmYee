"""Opt-in discovery for a dedicated, local Markdown search index."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re
import stat
from urllib.parse import quote, unquote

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


def _walk(folder, vault, exclude, roots):
    for file in folder.iterdir():
        name = file.name
        if (file in roots or name.startswith('.') or name != name.rstrip(' .') or ':' in name or '\\' in name
                or any(ord(c) < 32 for c in name) or exclude.search(file.relative_to(vault).as_posix())):
            continue
        info = file.lstat()
        if stat.S_ISLNK(info.st_mode) or file.is_junction():
            continue
        if stat.S_ISDIR(info.st_mode):
            yield from _walk(file, vault, exclude, roots)
        elif (stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and file.suffix.lower() == '.md'
              and 0 < info.st_size <= MAX_BYTES):
            yield file, _stamp(info)


def read_stable(file, stamp):
    with file.open('rb') as stream:
        if _stamp(os.fstat(stream.fileno())) != stamp:
            raise ValueError('笔记在检查时已变化，请重试。')
        data = stream.read(MAX_BYTES + 1)
    if _stamp(file.lstat()) != stamp or len(data) != stamp[2]:
        raise ValueError('笔记在读取时已变化，请重试。')
    return data


def _eligible(file, stamp, reject):
    data = read_stable(file, stamp)
    try:
        body = data.decode('utf-8-sig')
    except UnicodeDecodeError:
        return False
    return bool(body.strip()) and not reject.search(body)


@dataclass(frozen=True)
class Policy:
    vault: Path
    folders: dict[Path, str]
    enabled: set[str]
    exclude: re.Pattern
    reject: re.Pattern
    key: str
    navigation: str | None
    decision_folders: dict[str, Path]

    def domain(self, file):
        if self.exclude.search(file.relative_to(self.vault).as_posix()):
            return None
        return self.folder_domain(file.parent)

    def folder_domain(self, folder):
        if _excluded(folder, self.vault, self.exclude):
            return None
        # A narrower mapping owns its whole subtree, even when disabled.
        for parent in (folder, *folder.parents):
            if parent in self.folders:
                domain = self.folders[parent]
                return domain if domain in self.enabled else None
        return None


def _excluded(file, vault, exclude):
    parts = file.relative_to(vault).parts
    return any(exclude.search('/'.join(parts[:i])) for i in range(1, len(parts) + 1))


def policy_for(root, value):
    path = kb.home(root) / 'auto-index.json'
    if not path.exists() and not path.is_symlink():
        return None
    if not path.is_file() or path.resolve() != path or path.stat().st_nlink != 1:
        raise ValueError('自动检索设置不能使用链接。')
    if value != kb.require(root, collection=False):
        raise ValueError('知识库授权范围在读取时已变化，请重试。')
    options = read_json(path)
    vault = Path(value['vault_root'])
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
    roots = {}
    for relative, domain in folders.items():
        if domain not in kb.DOMAINS:
            raise ValueError('自动检索目录需要指定有效的知识方向。')
        folder = safe_path(vault, relative)
        if folder == vault or folder in roots or _excluded(folder, vault, exclude):
            raise ValueError('自动检索目录无效、重复或已被排除。')
        roots[folder] = domain
    modules = {kb.canonical_domain(x) for x in value['modules']}
    mapped = options.get('decision_folders', {})
    if not isinstance(mapped, dict):
        raise ValueError('decision_folders 须按方向指定库内已有目录。')
    destinations = {}
    for domain, relative in mapped.items():
        if domain not in kb.DOMAINS or not isinstance(relative, str) or '\\' in relative:
            raise ValueError('决定目录需要有效方向及正斜杠相对路径。')
        folder = safe_path(vault, relative)
        owner = next((roots[p] for p in (folder, *folder.parents) if p in roots), None)
        if (owner != domain or not folder.is_dir() or _excluded(folder, vault, exclude)
                or folder.relative_to(vault).as_posix() != relative):
            raise ValueError('决定目录不存在、方向不符、路径不规范或已排除。')
        destinations[domain] = folder
    return Policy(vault, roots, modules, exclude, reject, kb.fingerprint([options, value['modules']]),
                  options.get('navigation'), destinations)


def _record(file, stamp, reject, prior):
    if prior and prior['stamp'] == stamp:
        return prior
    return {'stamp': stamp, 'include': _eligible(file, stamp, reject)}


def _scan(policy, previous):
    files = {}
    for folder, domain in policy.folders.items():
        if domain not in policy.enabled:
            continue
        for file, stamp in _walk(folder, policy.vault, policy.exclude, policy.folders):
            name = file.relative_to(policy.vault).as_posix()
            files[name] = _record(file, stamp, policy.reject, previous.get(name))
    return files


def _checked_parent(vault, name, checked):
    path = vault
    for part in name.split('/'):
        if not part or part.startswith('.') or part != part.rstrip(' .'):
            return None
        path = path / part
        if path in checked:
            continue
        try:
            info = path.lstat()
        except (FileNotFoundError, NotADirectoryError):
            return None
        if (not stat.S_ISDIR(info.st_mode)
                or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            return None
        checked.add(path)
    return path


def _indexed_paths(policy, text):
    # Generated rows share a directory. Validate that directory once per pass,
    # never across calls. Handwritten or legacy indexes retain the general parser.
    rows = [line for line in text.splitlines() if line and not line.startswith('## ')]
    if any(not re.fullmatch(r'- \[[^\]]*\]\([^()\s]+\)', row) for row in rows):
        yield from kb.linked_files(policy.vault, text)
        return
    parents, checked = {}, set()
    for row in rows:
        name = unquote(row.rsplit('](', 1)[1][:-1])
        folder, _, leaf = name.rpartition('/')
        if (not folder or not leaf or leaf.startswith('.') or leaf != leaf.rstrip(' .')
                or '\\' in name or ':' in name or any(ord(c) < 32 for c in name)):
            continue
        if folder not in parents:
            parents[folder] = _checked_parent(policy.vault, folder, checked)
        if parents[folder] is not None:
            yield parents[folder] / leaf


def permitted_pages(root, policy, *, metadata=None):
    """Recheck the actual index even if a caller skipped refresh or a module just closed."""
    cache = kb.home(root) / 'auto-index-cache.json'
    if cache.is_symlink() or (cache.exists() and (not cache.is_file() or cache.stat().st_nlink != 1)):
        raise ValueError('自动检索缓存不能使用链接或其他特殊文件。')
    saved = read_json(cache) if cache.is_file() else {}
    previous = saved.get('files', {}) if saved.get('key') == policy.key else {}
    pages = {}
    _, _, body = _index_parts(policy.vault / 'index.md')
    domains = {}
    for file in _indexed_paths(policy, body.decode('utf-8')):
        parent = file.parent
        if parent not in domains:
            domains[parent] = policy.folder_domain(parent)
        domain = domains[parent]
        if not domain or file.suffix.lower() != '.md':
            continue
        # Both index readers already validated that the path is inside this vault.
        name = '/'.join(file.parts[len(policy.vault.parts):])
        if policy.exclude.search(name):
            continue
        try:
            info = file.lstat()
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not 0 < info.st_size <= MAX_BYTES:
            continue
        if _record(file, _stamp(info), policy.reject, previous.get(name))['include']:
            pages[file] = domain
            if metadata is not None:
                metadata[file] = info
    return pages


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


def _index_parts(index):
    if index.is_symlink() or not index.is_file() or index.stat().st_nlink != 1:
        raise ValueError('需要独立的本地 index.md，不能使用链接。')
    original = index.read_bytes()
    prefix, marker, rest = original.partition(MARKER.encode())
    signature, separator, body = rest.partition(b' -->\n')
    if not marker or not separator or signature != _digest(body).encode():
        raise ValueError('index.md 自动检索区域缺失或已被手改，已保留原文件，请核对。')
    if b'[[' in prefix or b'](' in prefix:
        raise ValueError('自动检索索引的说明区不能含其他笔记链接，请核对。')
    return original, prefix, body


def _update(index, files):
    original, prefix, body = _index_parts(index)
    updated = _render(files)
    if body != updated:
        data = prefix + MARKER.encode() + _digest(updated).encode() + b' -->\n' + updated
        kb.atomic(index, data, _digest(original))


def refresh(root):
    directory = kb.home(root)
    policy = directory / 'auto-index.json'
    if not policy.exists() and not policy.is_symlink():
        return
    with artifact_lock(directory / 'control', wait_timeout=10):
        value = kb.require(root, collection=False)
        vault = Path(value['vault_root'])
        settings = policy_for(root, value)
        if settings is None:
            raise ValueError('自动检索设置已变化，请重试。')
        cache = directory / 'auto-index-cache.json'
        database = root / '.local/search.sqlite'
        for path in (cache, database):
            if path.is_symlink() or (path.exists() and (not path.is_file() or path.stat().st_nlink != 1)):
                raise ValueError('自动检索缓存不能使用链接或其他特殊文件。')
        saved = read_json(cache) if cache.is_file() else {}
        key = settings.key
        previous = saved['files'] if saved.get('key') == key else {}
        files = _scan(settings, previous)
        index = vault / 'index.md'
        if (saved.get('key') == key and files == previous and index.is_file()
                and saved.get('index') == _stamp(index.lstat()) and database.is_file()):
            return
        _update(index, files)
        from .search import refresh_knowledge
        refresh_knowledge(root)
        write_json(cache, {'key': key, 'files': files, 'index': _stamp(index.lstat())})
