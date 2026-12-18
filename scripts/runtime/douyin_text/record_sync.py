"""Offline Markdown conversion and optimistic checks across configured replicas. No transport or persistence."""
from __future__ import annotations

from difflib import SequenceMatcher
import hashlib
import json
import posixpath
import re
from pathlib import PureWindowsPath
from unicodedata import normalize
from urllib.parse import quote, unquote
from xml.etree import ElementTree

from . import decisions, experience, history, personal_vault as kb, vault_audit as audit
from .library import safe_path

SIDES = ('mac', 'windows', 'feishu')
URL = re.compile(r'https://[A-Za-z0-9.-]+\.feishu\.cn/wiki/[A-Za-z0-9_-]+')
LINK = re.compile(r'(?<=\]\()([^()\n]+)(?=\))')


def endpoints(args):
    # A legacy manifest must never silently drop a missing device or inherit a local checkpoint.
    legacy = 'mac' in args or 'windows' in args
    if 'topology' in args or (legacy and 'local' in args):
        raise ValueError('请使用单一本地快照 local 和飞书快照 feishu，不混用旧设备清单。')
    return SIDES if legacy else ('local', 'feishu')


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _path(name):
    if (not isinstance(name, str) or not name.endswith('.md') or '\\' in name or ':' in name
            or any(not part or part.startswith('.') or part.rstrip(' .') != part or PureWindowsPath(part).is_reserved()
                   or re.search(r'[<>|"*?\x00-\x1f]', part) for part in name.split('/'))):
        raise ValueError('需要双端可用的库内 Markdown 相对路径。')
    return name


def _links(name, mapping, cloud):
    if not isinstance(mapping, dict) or any(not isinstance(url, str) or not URL.fullmatch(url) for url in mapping.values()):
        raise ValueError('需要明确的飞书知识页映射。')
    reverse = {url: _path(path) for path, url in mapping.items()}
    if len({normalize('NFC', path).casefold() for path in mapping}) != len(mapping) or len(reverse) != len(mapping):
        raise ValueError('存在大小写冲突或重复的飞书映射。')
    folder = posixpath.dirname(_path(name))

    def replace(match):
        href, sep, fragment = match[1].partition('#')
        if not href:
            return match[0]
        if href in reverse:
            path = reverse[href]
        elif href.startswith(('http://', 'https://')):
            # Unmapped HTTPS citations are external. Preserve them without fetching or relinking.
            return match[0]
        else:
            path = _path(posixpath.normpath(posixpath.join(folder, unquote(href))))
            if path not in mapping:
                raise ValueError('本地链接未绑定唯一飞书页面。')
        target = mapping[path] if cloud else quote(posixpath.relpath(path, folder or '.'))
        return target + sep + fragment

    return replace


def _portable(name, text):
    """Upgrade validated legacy markers in memory before a rich-text editor can strip comments."""
    if not any(key in text for key in (decisions.OLD_PREFIX, '<!-- cy-experience:', history.PREFIX)):
        return text
    lines = text.split('\n')
    active = dict(audit._lines(text))
    ident = decisions.record_id(text)
    visible = any(line.startswith(decisions.ID_PREFIX) for line in active.values())
    events = dict(experience._entries(text))
    candidates = None
    for n, line in active.items():
        if line.startswith(decisions.OLD_PREFIX):
            lines[n-1] = '' if visible else decisions.ID_PREFIX + ident
        elif line.startswith('<!-- cy-experience:'):
            next_line = next((k for k, v in active.items() if k > n and v.strip()), None)
            event = events.get(next_line)
            if not event:
                raise ValueError('旧经历标记缺项或校验失败。')
            lines[n-1] = ''
            lines[next_line-1] = experience._encode(event)
        elif line.startswith(history.PREFIX):
            ref = history.parse_ref(line)
            if 'record_id' in ref:
                continue
            if candidates is None:
                candidates = list(experience._signals(name, text))
            matches = [r for r in candidates if r['locator']['digest'] == ref['digest']]
            if len(matches) != 1 or matches[0]['evidence_type'] != ref['evidence_type']:
                raise ValueError('旧依据无法唯一定位，保留原文等待核对。')
            upgraded = history.reference(matches[0], ref.get('decision_id'))
            lines[n-1] = history.PREFIX + json.dumps(upgraded, ensure_ascii=False, sort_keys=True)
    return '\n'.join(lines)


def render(name, data, links, target):
    """Return Markdown bytes for the selected adapter; Feishu XML is deliberately not Markdown."""
    if target not in (*SIDES, 'local') or not data or len(data) > 2_000_000:
        raise ValueError('目标端或文件大小无效。')
    text = data.decode('utf-8-sig').replace('\r\n', '\n')
    if '\x00' in text or '\r' in text or not text.strip():
        raise ValueError('正文为空或换行格式异常。')
    text = re.sub(r'^<title>([^<\n]+)</title>(?=\n|$)', r'# \1', text)
    if not text.startswith('# ') or not text.split('\n', 1)[0][2:].strip() or not text.partition('\n')[2].strip():
        raise ValueError('只接受含原标题的 Markdown 正文。')
    text = _portable(name, text)
    substitute = _links(name, links, target == 'feishu')
    lines = text.split('\n')
    for number, line in audit._lines(text):
        if line.startswith((experience.PREFIX, history.PREFIX)):
            continue
        if any(mark in line for mark in ('](', '![', '[[')):
            parts = line.split(chr(96))
            for i in range(0, len(parts), 2):
                if '![' in parts[i] or '[[' in parts[i] or parts[i].count('](') != len(LINK.findall(parts[i])):
                    raise ValueError('附件、双链或复杂链接需先由目标端核对。')
                parts[i] = LINK.sub(substitute, parts[i])
            lines[number-1] = chr(96).join(parts)
    text = '\n'.join(lines).rstrip('\n') + '\n'
    return (text.replace('\n', '\r\n') if target == 'windows' else text).encode()


def _inventory(name, canonical):
    text = canonical.decode()
    ids = []
    decision = experience._decision(name, text)
    if decision:
        ids.append(decision['id'])
        reviews = re.split(r'(?m)^## 复盘（', text)[1:]
        ids.extend(f'review:{i}:' + _sha(part.strip().encode()) for i, part in enumerate(reviews))
        if any(not r['complete'] for r in decision['reviews']):
            raise ValueError('复盘内容不完整。')
    for _, event in experience._entries(text):
        if not event:
            raise ValueError('经历缺少编号或内容已被改动。')
        ids.append(kb.fingerprint(event))
    if any(mark in text for mark in (history.PREFIX, history.SUMMARY, history.WITHDRAW)):
        rows = list(experience._signals(name, text))
        issues = []
        for _, line in audit._lines(text):
            if line.startswith(history.PREFIX):
                ref = history.parse_ref(line)
                ids.append(ref['record_id'])
            if line.startswith(history.WITHDRAW):
                ids.append('withdraw:' + line[len(history.WITHDRAW):].strip())
        # Cross-page IDs are checked by the vault reader. This snapshot checks local evidence only.
        history.resolve(name, text, rows, None, issues)
        if issues:
            raise ValueError('依据失效、重复或来源不唯一。')
    if len(ids) != len(set(ids)):
        raise ValueError('同页记录编号重复。')
    return set(ids)


def _read(root, name, suffix):
    if not isinstance(name, str) or not name.endswith(suffix):
        raise ValueError('快照清单和正文必须在当前工作区内。')
    return audit._read(safe_path(root, name))


def _cloud_delta(previous, proposed, xml):
    title, _, old = previous.decode().partition('\n')
    new = proposed.decode().partition('\n')[2].strip()
    old = old.strip()
    if new.startswith(old + '\n\n'):
        mode, delta = 'append', new[len(old):].strip()
    else:
        if not xml or '<!' in xml or '<?' in xml:
            raise ValueError('局部修改需要同版本的飞书正文块快照。')
        try:
            blocks = list(ElementTree.fromstring('<doc>' + xml + '</doc>'))
        except ElementTree.ParseError:
            raise ValueError('飞书正文块格式异常。') from None
        if not blocks or blocks[0].tag != 'title' or ''.join(blocks[0].itertext()).strip() != title[2:].strip():
            raise ValueError('飞书标题与块快照不符。')
        blocks = blocks[1:]
        left, right = old.split('\n\n'), new.split('\n\n')
        if len(blocks) != len(left) or len(left) + len(right) > 5000:
            raise ValueError('Markdown 段落与飞书正文块无法安全对应。')
        for block, paragraph in zip(blocks, left):
            plain = re.sub(r'^#{1,6} ', '', paragraph)
            plain = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', plain)
            if plain.strip() != ''.join(block.itertext()).strip():
                raise ValueError('飞书块顺序或正文与 Markdown 不符。')
        ids = [block.get('id') for block in blocks]
        if not all(ids) or len(ids) != len(set(ids)):
            raise ValueError('飞书块编号缺失或重复。')
        changes = [op for op in SequenceMatcher(None, left, right, autojunk=False).get_opcodes() if op[0] != 'equal']
        if not changes or any(op[0] == 'delete' for op in changes):
            raise ValueError('删除段落或仅空白变化需单独复核。')
        start, end = changes[0][1], changes[-1][2]
        allowed = {'p', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'hr', 'blockquote', 'strong', 'em',
                   'b', 'i', 's', 'u', 'del', 'code', 'br', 'a'}
        if (end - start > 12 or (len(old) > 300 and len(new) < len(old) * 0.6)
                or any(t.tag not in allowed or set(t.attrib) - {'id', 'href'}
                       for block in blocks[start:end] for t in block.iter())):
            raise ValueError('复杂块或大范围替换需单独复核。')
        mode = 'insert' if start == end else 'replace'
        delta = '\n\n'.join(right[changes[0][3]:changes[-1][4]])
    if (not delta.strip() or len(delta.encode()) > 150_000 or audit.DEVICE.search(delta)
            or re.search(r'(?i)<[a-z@]|(?:密码|密钥|token|password|authorization|api[_ -]?key)\s*[:=：]', delta)):
        raise ValueError('飞书变更片段为空、过大或含设备路径、敏感字段或嵌入。')
    return dict(mode=mode, sha256=_sha(delta.encode()))


def compare(root, manifest, *, expected=None):
    return _compare(root, manifest, expected, None)


def prepare(root, manifest, expected):
    """Reread snapshots before handing bytes to a local adapter; the writer must still use CAS."""
    if not expected:
        raise ValueError('生成待同步正文必须提供预览指纹。')
    payloads = {}
    result = _compare(root, manifest, expected, payloads)
    return result, payloads


def _compare(root, manifest, expected, payloads):
    """Compare immutable snapshots. Never pick a winner by time, title or device order."""
    args = json.loads(_read(root, manifest, '.json'))
    return assess(root, args, expected, payloads, {})


def assess(root, args, expected, payloads, canonical, *, baseline=None):
    if not isinstance(args, dict):
        raise ValueError('需要基线和各端快照清单。')
    name = _path(args.get('page'))
    links = args.get('links', {})
    result = dict(status='blocked', read_only=True, targets=[], page=name)
    try:
        sides = endpoints(args)
    except ValueError as exc:
        return dict(result, reason=str(exc))
    result['endpoints'] = list(sides)
    if args.get('pending', False) is not False:
        return dict(result, reason='存在未确认的写入回执。')
    raw, ids = {}, {}
    files = set()
    for side in ('base', *sides):
        row = args.get(side)
        if not isinstance(row, dict):
            return dict(result, reason='缺少基线或端点，禁止传播删除。', side=side)
        for field in ('node_token', 'obj_token'):
            token = row.get(field)
            if not isinstance(token, str) or not token.strip() or token != args['base'].get(field):
                return dict(result, reason='节点或文档身份不一致。', side=side)
        try:
            if side == 'base' and baseline is not None:
                raw[side] = baseline
            else:
                raw[side] = _read(root, row.get('file'), '.md')
                path = normalize('NFC', PureWindowsPath(row['file']).as_posix()).casefold()
                if path in files:
                    return dict(result, reason='快照必须来自独立文件。', side=side)
                files.add(path)
                if 'sha256' in row and _sha(raw[side]) != row['sha256']:
                    return dict(result, reason='快照与登记指纹不一致。', side=side)
            canonical[side] = render(name, raw[side], links, 'local')
            ids[side] = _inventory(name, canonical[side])
        except OSError:
            return dict(result, reason='正文缺失或无法读取，禁止传播删除。', side=side)
        except ValueError:
            return dict(result, reason='记录、路径或格式无法安全转换。', side=side)
    if name in links and links[name].rsplit('/', 1)[1] != args['base']['node_token']:
        return dict(result, reason='页面路径与飞书节点映射不一致。')
    hashes = {side: _sha(value) for side, value in raw.items()}
    result.update(hashes=hashes, record_counts={k: len(v) for k, v in ids.items()})
    xml = None
    remote = args['feishu']
    if 'xml_file' in remote:
        if remote.get('xml_revision_id') != remote.get('revision_id'):
            return dict(result, reason='飞书块快照与正文版本不同。')
        try:
            raw_xml = _read(root, remote['xml_file'], '.xml')
            hashes['xml'] = _sha(raw_xml)
            xml = raw_xml.decode('utf-8-sig')
        except (ValueError, OSError):
            return dict(result, reason='飞书块快照缺失或格式无效。')
    if hashes['base'] != args['base'].get('sha256'):
        return dict(result, reason='基线指纹不符。')
    revision, current = args['base'].get('revision_id'), args['feishu'].get('revision_id')
    if (type(revision) is not int or type(current) is not int or revision < 1 or current < revision
            or (current == revision and canonical['feishu'] != canonical['base'])):
        return dict(result, reason='飞书版本过期或与基线不符。')
    if any(canonical[side].partition(b'\n')[0] != canonical['base'].partition(b'\n')[0] for side in sides):
        return dict(result, reason='标题变化，请核对页面身份及移动操作。')
    if any(ids['base'] - ids[side] for side in sides):
        return dict(result, reason='已有记录、复盘或撤回标记缺失或改变，保留各端版本。')
    plan_id = kb.fingerprint([args, hashes, {side: _sha(data) for side, data in canonical.items()}])
    if expected is not None and expected != plan_id:
        return dict(result, reason='预览后快照或映射已变化。')
    result.update(plan_id=plan_id, revision_id=current)
    changed = [side for side in sides if canonical[side] != canonical['base']]
    if len({canonical[side] for side in changed}) > 1:
        return dict(result, status='conflict', changed=changed, reason='多端独立修改，保留全部原件，需人工合并。')
    source = changed[0] if changed else 'base'
    targets = [side for side in sides if canonical[side] != canonical[source]]
    converted = {}
    for side in targets:
        try:
            data = render(name, canonical[source], links, side)
            if side == 'local':
                if b'\r\n' in raw[side]:
                    data = data.replace(b'\n', b'\r\n')
                if raw[side].startswith(b'\xef\xbb\xbf'):
                    data = b'\xef\xbb\xbf' + data
            if render(name, data, links, 'local') != canonical[source]:
                raise ValueError
        except ValueError:
            return dict(result, reason='目标格式无法安全回读。', side=side)
        converted[side] = data
    if 'feishu' in targets:
        try:
            previous = render(name, canonical['feishu'], links, 'feishu')
            result['feishu_change'] = _cloud_delta(previous, converted['feishu'], xml)
        except ValueError as exc:
            return dict(result, reason=str(exc), side='feishu')
    result.update(status='ready' if targets else 'same', changed=changed, targets=targets,
                  expected_content=_sha(canonical[source]), output_hashes={k: _sha(v) for k, v in converted.items()})
    if payloads is not None:
        payloads.update(converted)
    return result
