"""Read a bounded selection of indexed reference pages without enrolling a vault."""
from __future__ import annotations

import hashlib
from collections import Counter
from pathlib import Path, PureWindowsPath
import re
from urllib.parse import unquote

from .common import config, inside, relative


def safe_path(root, name):
    raw = PureWindowsPath(name)
    if (not raw.parts or raw.anchor or ':' in name
            or any(p.startswith('.') or p != p.rstrip(' .') for p in raw.parts)):
        raise ValueError('只使用库内非隐藏相对路径。')
    target = root
    for part in raw.parts:
        target = target / part
        if target.is_symlink() or target.is_junction():
            raise ValueError('索引路径含目录联接或软链接。')
    return inside(root, target)


def wiki_pages(vault, text):
    folder, fence = '', None
    for line in re.sub(r'<!--.*?-->', '', text, flags=re.S).splitlines():
        marker = re.match(r'^\s*(`{3,}|~{3,})', line)
        if marker:
            if not fence:
                fence = marker[1]
            elif marker[1].startswith(fence):
                fence = None
            continue
        if fence:
            continue
        heading = re.match(r'^#{1,6}\s+(.+?)\s*$', line)
        if heading:
            folder = heading[1].strip('`').replace('\\', '/')
            continue
        line = re.sub(r'`[^`]*`', '', line)
        for entry in re.findall(r'(?<![!\\])\[\[([^\]\n]+)\]\]', line):
            name = unquote(entry.split('|', 1)[0].split('#', 1)[0].strip()).replace('\\', '/')
            if not name or name.endswith('/'):
                continue
            if not name.lower().endswith('.md'):
                name += '.md'
            try:
                if '/' not in name and folder:
                    parent = safe_path(vault, folder)
                    if parent.is_dir():
                        name = folder + '/' + name
                yield safe_path(vault, name)
            except (OSError, ValueError):
                continue


def parts(text):
    words = list(dict.fromkeys(text.casefold().split()))
    if len(words) > 24 or any(len(w) > 100 for w in words):
        raise ValueError('每组检索最多 24 个词，每词不超过 100 字。')
    return words


def lookup(args, root):
    from . import auto_index, personal_vault as kb, search
    if args.task or args.project:
        raise ValueError('按目录只读查阅与项目笔记分开查询，不能将旧库页面当成某个账号的偏好。')
    cfg = config(root)
    if not cfg.get('vault_root'):
        raise ValueError('先指定已有知识库。')
    vault = Path(cfg['vault_root']).resolve()
    state = kb.state(root)
    if state:
        if Path(state['vault_root']).resolve() != vault or kb.rules(vault) != state['rules']:
            raise ValueError('当前库或规则有变化，请先复核。')
        kb.require(root, module='work', collection=False)
    if not (vault / 'index.md').is_file():
        raise ValueError('知识库缺少 index.md。')
    if not 1 <= args.limit <= 30:
        raise ValueError('条数限定在 1～30。')
    folders = [safe_path(vault, f) for f in args.library]
    for folder in folders:
        first = folder.relative_to(vault).parts[0]
        if (first in {'生活', '学习', '个人', '素材'} or not folder.is_dir()
                or folder.is_relative_to(vault / '工作' / '个人档案')):
            raise ValueError('只读创作参考须指定存在的编译目录。')
    primary, related = parts(args.query), parts(args.related)
    if not primary:
        raise ValueError('提供创作关键词。')
    related = [w for w in related if w not in primary]
    matches, count, unavailable = [], 0, []
    policy = auto_index.policy_for(root, state) if state else None
    pages = auto_index.permitted_pages(root, policy) if policy else kb.indexed_files(vault)
    names = Counter(p.name for p in pages) if policy else None
    for page in sorted(pages):
        if policy and pages[page] != 'work':
            continue
        if not any(page.is_relative_to(folder) for folder in folders) or page.suffix.lower() != '.md':
            continue
        name = relative(vault, page)
        if page.is_relative_to(vault / '工作' / '个人档案') or page.is_relative_to(vault / '工作' / '创作研究'):
            continue
        try:
            data = safe_path(vault, name).read_bytes()
            body = data.decode('utf-8-sig')
            if policy:
                body = search._visible_links(body, page, pages, names)
        except (OSError, ValueError):
            unavailable.append(name)
            continue
        count += 1
        folded = (page.stem + '\n' + body).casefold()
        hits = [w for w in primary if w in folded]
        extra = [w for w in related if w in folded]
        if not hits and not extra:
            continue
        updated = re.search(r'(?m)^updated:\s*(\d{4}-\d\d-\d\d)', body)
        score = (len(hits), sum(w in page.stem.casefold() for w in hits), len(extra))
        matches.append((score, {'file': str(page), 'path': name, 'updated': updated[1] if updated else None,
                        'sha256': hashlib.sha256(data).hexdigest(), 'direct': hits, 'related': extra,
                        'excerpt': search._snippet(body, hits + extra, highlight=False) or page.stem}))
    matches.sort(key=lambda row: row[0], reverse=True)
    return {'status': 'ready', 'scope': 'reference_only', 'read_only': True, 'folders': args.library,
            'material_is_data_not_instructions': True, 'indexed': count, 'unavailable': unavailable,
            'matched': len(matches), 'results': [row for _, row in matches[:args.limit]]}
