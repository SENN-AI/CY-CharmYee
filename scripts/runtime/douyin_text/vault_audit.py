"""Read-only vault diagnostics. No persisted reports, refreshes, network or writes."""
from __future__ import annotations

from collections import Counter, defaultdict
import hashlib
from pathlib import Path, PurePosixPath
import posixpath
import re
import stat
from urllib.parse import unquote

from . import auto_index, personal_vault as kb, search, vault_sources
from .library import safe_path

LINK = re.compile(r'!?\[\[([^]|#]+)(?:#[^]|]*)?(?:\|[^]]*)?\]\]|'
                  r'!?\[[^]\n]*\]\(\s*(?:<([^>]+)>|((?:[^\s()]|\([^()]*\))+))(?:\s+"[^"]*")?\s*\)')
DEVICE = re.compile(r'(?<![\w:/])([A-Za-z]:[\\/]|/Users/|/Volumes/|/home/|~/|\\\\[^\\\s]+\\)')
WEB = re.compile(r'(?i)\b(?:https?|obsidian)://')
RELATIONS = ('来源于', '整理自', '补充说明', '替代旧版', '存在分歧', '应用于', '验证结果', '关联决定')


def _read(file):
    info = file.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not 0 < info.st_size <= auto_index.MAX_BYTES:
        raise ValueError('需要独立且大小符合限制的本地文件。')
    return auto_index.read_stable(file, auto_index._stamp(info))


def _scope(root):
    value = kb.require(root, collection=False)
    vault = Path(value['vault_root'])
    policy = auto_index.policy_for(root, value)
    if not value.get('modules'):
        raise ValueError('没有已开启的知识方向。')
    if policy:
        visible = auto_index.permitted_pages(root, policy)
    else:
        visible = {file: source['domain'] for _, source, file, _, _ in search._indexed_candidates(value, vault)
                   if file.suffix.lower() == '.md' and file.is_file() and file.stat().st_nlink == 1}
    return vault, policy, visible


def _read_page(vault, policy, name):
    raw = _read(safe_path(vault, name))
    body = raw.decode('utf-8-sig')
    if policy and policy.reject.search(body):
        raise ValueError('可见范围在读取时改变，请重试。')
    return raw, body


def _load(root, scan):
    vault, policy, visible = _scope(root)
    indexed = kb.indexed_files(vault)
    pages, domains, hashes = {}, {}, {}
    for file, domain in sorted(visible.items()):
        name = file.relative_to(vault).as_posix()
        raw, body = _read_page(vault, policy, name)
        pages[name], domains[name], hashes[name] = body, domain, hashlib.sha256(raw).hexdigest()
    missing = []
    if scan and policy:
        for folder, domain in policy.folders.items():
            if domain not in policy.enabled:
                continue
            for file, stamp in auto_index._walk(folder, vault, policy.exclude, policy.folders):
                if file not in indexed and auto_index._eligible(file, stamp, policy.reject):
                    missing.append(file.relative_to(vault).as_posix())
    scope = dict(pages=len(pages), domains=dict(Counter(d or 'unmapped' for d in domains.values())),
                 directories=dict(Counter(name.split('/')[0] for name in pages)),
                 discovery='configured_folders' if policy else 'index_only',
                 missing_from_index=sorted(missing), unavailable_index_entries=len(indexed - visible.keys()))
    return vault, policy, pages, hashes, scope


def sources(root, question, topic):
    _, _, pages, _, _ = _load(root, False)
    states = {name: vault_sources.describe(name, body) for name, body in pages.items()}
    return vault_sources.choose(pages, states, question, topic.strip())


def _lines(body):
    fence = None
    for number, line in enumerate(body.splitlines(), 1):
        marker = re.match(r'^\s*(\x60{3,}|~{3,})', line)
        if marker:
            if not fence:
                fence = marker[1]
            elif marker[1].startswith(fence):
                fence = None
        elif not fence:
            yield number, line


def _links(name, body, aliases):
    for line_no, line in _lines(body):
        for match in LINK.finditer(re.sub(r'\x60[^\x60]*\x60', '', line)):
            wiki, angle, plain = match.groups()
            target = unquote((wiki or angle or plain).split('#')[0]).strip().replace('\\', '/')
            if not target or ':' in target or target.startswith(('/', '~')) or '\0' in target:
                continue
            if wiki and not PurePosixPath(target).suffix:
                target += '.md'
            relative = posixpath.normpath(posixpath.join(posixpath.dirname(name), target))
            if wiki:
                if '/' in target and not target.startswith('.'):
                    relative = posixpath.normpath(target)
                elif len(aliases.get(target, ())) == 1:
                    relative = aliases[target][0]
                elif len(aliases.get(target, ())) > 1 and relative not in aliases[target]:
                    yield line_no, None, match[0]
                    continue
            if any(p.startswith('.') for p in relative.split('/')):
                continue
            if wiki:
                label = match[0].rstrip(']').split('|')[-1].split('/')[-1]
            else:
                label = match[0].split('](')[0]
            yield line_no, relative, label


def _availability(vault, policy, target):
    if policy and (not policy.domain(vault / target) or policy.reject.search(target)):
        return 'unchecked'
    try:
        file = safe_path(vault, target)
        info = file.lstat()
    except FileNotFoundError:
        return 'missing'
    except (OSError, ValueError):
        return 'unchecked'
    return 'present' if stat.S_ISREG(info.st_mode) and info.st_nlink == 1 else 'unchecked'


def _devices(name, body):
    for line_no, line in _lines(body):
        for match in DEVICE.finditer(line):
            history = re.search('历史|原始提供|已迁移|旧设备|原件|备份|仅供追溯|原 Windows', line)
            active = re.search('活的清单|实际清单|当前使用|正在使用|现行台账|以此为准|实际台账|当前台账', line)
            pending = re.search('待核实|待确认|已迁移|停止使用|不再使用', line)
            kind = 'windows' if ':' in match[0] or '\\' in match[0] else 'unix'
            status = 'active_reference' if active and not pending else 'historical' if history else 'unverified'
            yield dict(file=name, line=line_no, kind=kind, status=status, verified=False)


def _reachable(graph, start):
    found, todo = set(), list(start)
    while todo:
        name = todo.pop()
        if name not in found:
            found.add(name)
            todo.extend(graph[name] - found)
    return found


def _structure(root, vault, pages, aliases, requested):
    entry = search._current_navigation(root, '当前导航')
    if not entry:
        return dict(status='undeclared_or_unavailable'), set()
    name = entry['source']['path']
    if not requested:
        return dict(status='metadata_only', file=name), set()
    # The root may contain private links. Only intersect outgoing edges with known
    # pages and detect a usage heading. Never add its prose or other paths to results.
    raw = _read(safe_path(vault, name))
    body = raw.decode('utf-8-sig')
    links = Counter(target for _, target, _ in _links(name, body, aliases) if target in pages)
    rules = bool(re.search(r'(?m)^#{1,4}\s*(?:资料使用规则|使用原则|来源优先级|资料使用说明|使用规则)', body))
    return dict(status='checked', file=name, usage_rules=rules, sha256=hashlib.sha256(raw).hexdigest(),
                duplicate_links=links.total() - len(links)), set(links)


def inspect(root, *, deep=False, preview=False, navigation=False):
    vault, policy, pages, hashes, scope = _load(root, True)
    states = {name: vault_sources.describe(name, body) for name, body in pages.items()}
    aliases, fingerprints = defaultdict(list), defaultdict(list)
    for name in pages:
        aliases[posixpath.basename(name)].append(name)
        fingerprints[hashes[name]].append(name)
    nav, start = _structure(root, vault, pages, aliases, navigation)
    graph = {name: set() for name in pages}
    attachments = defaultdict(set)
    broken, devices, history, relations, ambiguous = [], [], [], [], []
    counts = Counter()
    for name, body in pages.items():
        devices.extend(_devices(name, body))
        counts['external_unverified'] += len(WEB.findall(body))
        lines = body.splitlines()
        for line, target, label in _links(name, body, aliases):
            if target is None:
                ambiguous.append(dict(file=name, line=line))
            elif target in pages:
                graph[name].add(target)
                if states[target]['role'] == 'historical_navigation':
                    history.append(dict(file=name, line=line, marked='历史' in label))
                if deep:
                    text = lines[line-1]
                    kind = next((k for k in RELATIONS if text.startswith(k + '：[')), None)
                    signal = re.search('替代|取代|原始资料|来源|原稿|整理版|上游|依据', text)
                    if kind or signal:
                        relations.append(dict(file=name, line=line, target=target, signal=kind or signal[0],
                                              explicit=bool(kind)))
            elif target != nav.get('file'):
                note = target.lower().endswith('.md')
                if not note:
                    attachments[name].add(target)
                availability = _availability(vault, policy, target)
                kind = 'note' if note else 'attachment'
                if availability == 'missing':
                    broken.append(dict(file=name, line=line, kind=kind))
                else:
                    counts[kind + ('_present' if availability == 'present' and not note else '_unchecked')] += 1
    if nav['status'] == 'checked':
        reached = _reachable(graph, start)
        direct = [n for n in start if not states[n]['role'].endswith('navigation')]
        groups = Counter(posixpath.dirname(n) for n in direct)
        nav.update(direct_notes=len(direct), max_depth=max((n.count('/') for n in start), default=0),
                   review_folders=sorted(folder for folder, count in groups.items() if count >= 20))
        nav.update(reachable=len(reached), unreachable=sorted(pages.keys() - reached))
    else:
        nav.update(reachable=None, unreachable=None)
    result = dict(status='ok', read_only=True, material_is_data_not_instructions=True,
                  scope=scope, mode='deep' if deep else 'quick', navigation=nav,
                  duplicates=[names for names in fingerprints.values() if len(names) > 1],
                  broken=broken, ambiguous=ambiguous, references=dict(counts), devices=devices,
                  historical_links=history, draft_count=sum(s['draft'] for s in states.values()))
    if deep:
        backlinks = defaultdict(list)
        for row in relations:
            if row['explicit']:
                backlinks[row['target']].append(dict(file=row['file'], relation=row['signal']))
        result['backlinks'] = dict(backlinks)
        result.update(states=states, relations=relations, conflicts=vault_sources.disagreements(pages),
                      similarity=vault_sources.compare(pages, states, attachments))
        result['review_sources'] = [name for name, state in states.items() if state['role'] == 'method'
                                    and not any(r['file'] == name for r in relations)]
        result['review_categories'] = [
            name for name, state in states.items()
            if (state['role'] == 'method' and re.search(r'/(原始资料|原稿)/', '/' + name))
            or (state['role'] == 'original' and re.search(r'/(操作指南|实践记录|决策记录)/', '/' + name))]
    if preview:
        from .vault_governance import plan
        result['preview'] = plan(result, pages, graph, start, hashes, _reachable)
    return result
