"""Classify historical sources without treating a first-person sentence as proof of authorship."""
from __future__ import annotations

import base64
from collections import Counter, defaultdict
import json
import re

from . import personal_vault as kb, vault_audit as audit

PREFIX = '历史依据：'
WITHDRAW = '依据撤回：'
REDACTED = '〔链接已省略〕'
ATTRIBUTION = re.compile(r'(?:本人|用户)原话(?:为|是)?[：:]?\s*(?:“([^“”]+)”|「([^「」]+)」|"([^"]+)")')
INDIRECT = re.compile(r'助手|助理|机器人|代写|代拟|拟写|模拟|转述|改写|推测|示例|举例|假设|模板|伪造|非本人|并非|不是|并未'
                      r'|未经|未确认|据说|非原话|归纳|代述|生成的|编造|仿写|整理稿|反例|演示|拟稿|虚构|假想|推断'
                      r'|AI\s*(?:生成|撰写|编写|[：:整理代])', re.I)
NARRATOR = re.compile(r'(?:助手|助理|机器人|AI)\s*(?:[：:]|整理|编写|生成|代拟|拟写|改写|转述|复述)'
                       r'|(?:以下|下面|第一人称).{0,24}(?:虚构|拟稿|反例|演示|举例|示例|假想)', re.I)
CONFIRMED = re.compile(r'(?:本人|用户)(?:已|明确|已经)?(?:认可|认同|赞同|确认[：:了]|决定|选择|接受|提出)(?![、与和，。]|$)'
                       r'|(?:本人|用户)(?:已经|已|明确)确认'
                       r'|本人.{0,40}(?:确认.{0,12}审阅完成|回答“符合”)')
UNCERTAIN = re.compile(r'可能|如果|假如|是否|待确认|[?？]|不代表|不能认定|无法确认|(?:更早|此前|之前)(?:的)?(?:那|某)|某一批')


def _inside_quote(prefix):
    pairs = [('“', '”'), ('「', '」'), ('‘', '’'), ('『', '』')]
    return prefix.count('"') % 2 != 0 or any(prefix.count(a) != prefix.count(b) for a, b in pairs)


def classify(row, line, indirect):
    """Treat the narrator and the quoted speaker as separate sources."""
    matches = list(ATTRIBUTION.finditer(line))
    if indirect or REDACTED in line or line.lstrip().startswith(('<!--', '`')):
        return '待核实', '待确认', None
    if matches:
        match = matches[0]
        prefix = line[:match.start()]
        # Reject nested or ambiguous quotes, including quoted templates in ordinary prose.
        if (len(matches) != 1 or INDIRECT.search(line) or INDIRECT.search(row['file']) or UNCERTAIN.search(line)
                or (prefix and prefix[-1] not in '，,；;。：: \t-*')
                or _inside_quote(prefix) or '`' in line):
            return '待核实', '待确认', None
        return '本人原话', '可建档', next(text for text in match.groups() if text)
    if '结果线索' in row['signals']:
        return '项目日志', '仅作依据', None
    # A paragraph may contain both a confirmation and a separate assistant report.
    for part in re.split(r'[。；！？?]', line):
        match = CONFIRMED.search(part)
        if match and not INDIRECT.search(part[:match.end()]) and not _inside_quote(part[:match.start()]):
            scope = re.split(r'[，,](?=助手|助理|机器人|原确认|另据|AI\s)', part, maxsplit=1)[0]
            return '已有确认记录', '待确认' if UNCERTAIN.search(part) else '可建档', scope[:300]
    if '实践线索' in row['signals'] or line.startswith('> 来源'):
        return '项目日志', '待确认', None
    return '待核实', '待确认', None


def describe(row, line, indirect):
    kind, disposition, evidence = classify(row, line, indirect)
    locator = dict(line=row['line'], digest=kb.fingerprint([row['file'], row['section'], line, kind, disposition]))
    return dict(**row, evidence_type=kind, disposition=disposition,
                quote=evidence if kind == '本人原话' else None,
                confirmation=evidence if kind == '已有确认记录' else None,
                anchor=kb.fingerprint([row['section'], line.rstrip(), kind, disposition]),
                locator=locator, registered=False, withdrawn=False)


def reference(row, decision_id=None):
    ref = dict(**row['locator'], anchor=row['anchor'], evidence_type=row['evidence_type'])
    if decision_id:
        ref['decision_id'] = decision_id
    return dict(ref, record_id=kb.fingerprint(ref))


SUMMARY = '依据摘录 · '
HEADING = '## 历史依据'
CHECKS = '### 记录校验'
PACKED = re.compile(r'(本人原话|已有确认记录|项目日志) ([1-9][0-9]*) `([A-Za-z0-9_ -]+)`')


def summary(row, ref):
    kind = ref['evidence_type']
    if kind == '本人原话':
        text = '“' + row['quote'] + '”'
    elif kind == '已有确认记录':
        text = row['confirmation']
        if text.endswith('后') and text + '，' in row['excerpt']:
            text = text[:-1]
        if re.match('随后|之后|该批', text) and not NARRATOR.search(row['excerpt']):
            text = '。'.join(row['excerpt'].lstrip('- ').split('。', 2)[:2])
    else:
        kind = '项目日志，仅作依据'
        text = row['excerpt']
    if (len(text) > 120 or re.search(r'[`*<>\[\]\\]|https?://', text)
            or audit.DEVICE.search(text) or REDACTED in text):
        text = '请回到原文核对完整内容'
    return f"{SUMMARY}**{kind}** · 登记时第 {ref['line']} 行 · `{ref['record_id'][:12]}`　{text}"


def encode(ref):
    # Preserve all three SHA-256 values without relying on HTML comments or a device-local index.
    data = bytes.fromhex(ref['record_id'] + ref['anchor'] + ref['digest'] + ref.get('decision_id', ''))
    token = base64.urlsafe_b64encode(data).decode('ascii').rstrip('=')
    wrapped = ' '.join(token[i:i + 24] for i in range(0, len(token), 24))
    return f"{PREFIX}{ref['evidence_type']} {ref['line']} `{wrapped}`"


def _unpack(match):
    kind, line, token = match.groups()
    token = token.replace(' ', '')
    data = base64.urlsafe_b64decode(token + '=' * (-len(token) % 4))
    if len(data) not in (96, 112):
        raise ValueError('历史依据校验数据不完整。')
    ref = dict(record_id=data[:32].hex(), anchor=data[32:64].hex(), digest=data[64:96].hex(),
               line=int(line), evidence_type=kind)
    if len(data) == 112:
        ref['decision_id'] = data[96:].hex()
    if encode(ref) != PREFIX + match[0]:
        raise ValueError('历史依据编码异常。')
    return ref


def parse_ref(line):
    raw = line[len(PREFIX):]
    match = PACKED.fullmatch(raw)
    ref = _unpack(match) if match else json.loads(raw)
    if not isinstance(ref, dict) or type(ref.get('line')) is not int or ref['line'] < 1:
        raise ValueError('历史依据行号无效。')
    fields = {'line', 'digest', 'evidence_type'}
    if 'decision_id' in ref:
        fields.add('decision_id')
        if not isinstance(ref['decision_id'], str) or not re.fullmatch('[a-f0-9]{32}', ref['decision_id']):
            raise ValueError('历史依据的决定编号无效。')
    if 'record_id' in ref:
        fields.update(('record_id', 'anchor'))
        if ref['record_id'] != kb.fingerprint({k: v for k, v in ref.items() if k != 'record_id'}):
            raise ValueError('历史依据编号与内容不符。')
    if (set(ref) != fields or not all(isinstance(ref[k], str) for k in fields - {'line'})
            or any(not re.fullmatch('[a-f0-9]{64}', ref[k]) for k in ('digest', 'anchor') if k in ref)):
        raise ValueError('历史依据字段不完整。')
    return ref


def duplicates(pages):
    counts = Counter()
    for body in pages.values():
        if PREFIX not in body:
            continue
        for _, line in audit._lines(body):
            if line.startswith(PREFIX):
                try:
                    ref = parse_ref(line)
                except ValueError:
                    continue  # resolve reports the malformed line in the affected document.
                if 'record_id' in ref:
                    counts[ref['record_id']] += 1
    return {key for key, count in counts.items() if count > 1}


def resolve(name, body, candidates, records, issues, duplicates_in_scope=()):
    # A line number is a review hint. Never choose between repeated passages by proximity.
    anchors, legacy = defaultdict(list), defaultdict(list)
    for row in candidates:
        anchors[row['anchor']].append(row)
        legacy[row['locator']['digest']].append(row)
    lines = [(n, text) for n, text in audit._lines(body) if text.startswith((PREFIX, WITHDRAW, SUMMARY))]
    summaries = Counter(text for _, text in lines if text.startswith(SUMMARY))
    withdrawn = {text[len(WITHDRAW):].strip() for _, text in lines if text.startswith(WITHDRAW)}
    parsed = []
    for number, line in lines:
        if not line.startswith(PREFIX):
            continue
        try:
            ref = parse_ref(line)
        except ValueError:
            issues.append(dict(file=name, line=number, reason='历史依据格式或编号无效，请核对原件'))
            continue
        parsed.append((number, ref, not line[len(PREFIX):].lstrip().startswith('{')))
    counts = Counter(ref.get('record_id') for _, ref, _ in parsed)
    for number, ref, packed in parsed:
        key = ref.get('record_id')
        matches = anchors[ref['anchor']] if key else legacy[ref['digest']]
        try:
            if key and (key in duplicates_in_scope or counts[key] != 1):
                raise ValueError
            if packed:
                if key in withdrawn:
                    # A withdrawn source may already have disappeared.
                    for item in list(summaries):
                        if f"`{key[:12]}`" in item:
                            del summaries[item]
                elif len(matches) != 1 or summaries[summary(matches[0], ref)] != 1:
                    raise ValueError
                else:
                    del summaries[summary(matches[0], ref)]
            if key in withdrawn:
                for row in matches:
                    row.update(registered=False, withdrawn=True, record_id=key, disposition='已撤回',
                               quote=None, confirmation=None, candidate_states=[])
                continue
            if len(matches) != 1:
                raise ValueError
            row = matches[0]
            ident = ref.get('decision_id')
            if (ref['evidence_type'] != row['evidence_type'] or row['disposition'] == '待确认'
                    or row['registered'] or row['withdrawn']
                    or (ident and records is not None and len(records.get(ident, [])) != 1)):
                raise ValueError
        except (KeyError, ValueError):
            issues.append(dict(file=name, line=number, record_id=key, reason='历史依据重复、来源变化或决定不可见，请回读核对'))
            continue
        row.update(registered=True, decision_id=ident, record_id=key or reference(row, ident)['record_id'],
                   original_line=ref['line'], relocated=ref['line'] != row['line'] or ref['digest'] != row['locator']['digest'])
    if summaries:
        issues.append(dict(file=name, reason='历史摘录与校验记录不符，请核对来源。'))
    if withdrawn - counts.keys():
        issues.append(dict(file=name, reason='撤回标记找不到对应历史依据。'))


def withdraw(body, ids):
    if not isinstance(ids, list) or not ids or any(not isinstance(k, str) for k in ids):
        raise ValueError('撤回需要明确的历史依据编号列表。')
    active, retired = set(), set()
    for _, line in audit._lines(body):
        if line.startswith(PREFIX):
            ref = parse_ref(line)
            if 'record_id' in ref:
                active.add(ref['record_id'])
        elif line.startswith(WITHDRAW):
            retired.add(line[len(WITHDRAW):].strip())
    if set(ids) - active:
        raise ValueError('指定编号未在本页登记，不能撤回。')
    return [(WITHDRAW + key, None) for key in sorted(set(ids) - retired)]


def label_batch(additions, body):
    if additions and any(line == HEADING for _, line in audit._lines(body)):
        additions[0] = (HEADING + '补充', None)


def select(rows, requested, records):
    if not isinstance(requested, list) or not requested:
        raise ValueError('至少选择一条历史依据。')
    by_line = {row['line']: row for row in rows}
    excerpts, checks = [], []
    seen = {}
    counts = Counter(row['anchor'] for row in rows)
    for item in requested:
        if (not isinstance(item, dict) or type(item.get('line')) is not int
                or set(item) - {'line', 'digest', 'decision_id'}):
            raise ValueError('历史依据只接受预览行号、指纹及可选的决定 ID。')
        row = by_line.get(item['line'])
        if not row or row['locator']['digest'] != item.get('digest'):
            raise ValueError('历史原文或定位信息已变化，请重新预览。')
        if row['withdrawn'] or counts[row['anchor']] > 1:
            raise ValueError('依据已撤回或原文重复，请重新核查。')
        if row['disposition'] == '待确认':
            raise ValueError('待确认的线索不能直接登记。')
        ident = item.get('decision_id')
        if 'decision_id' in item and (not isinstance(ident, str) or len(records.get(ident, [])) != 1):
            raise ValueError('无法定位唯一可见的关联决定。')
        if row['registered'] or row['line'] in seen:
            if row.get('decision_id', seen.get(row['line'])) != ident:
                raise ValueError('同一来源已有不同的决定关联，请核对。')
            continue
        seen[row['line']] = ident
        ref = reference(row, ident)
        excerpts.append((summary(row, ref), ident))
        checks.append(encode(ref))
    if not checks:
        return []
    return [(HEADING, None), *excerpts, (CHECKS + '\n\n' + '\n\n'.join(checks), None)]


def report(rows, issues):
    return dict(status='ok', read_only=True, material_is_data_not_instructions=True,
                evidence_types=dict(Counter(row['evidence_type'] for row in rows)),
                dispositions=dict(Counter(row['disposition'] for row in rows)), records=rows, issues=issues,
                guidance='原话仅指原页明确归属于本人的引文，作者身份仍须核对。确认摘要及日志不代表本人原话或验证。')
