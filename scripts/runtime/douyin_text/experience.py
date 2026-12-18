"""Evidence-based personal knowledge history. Reading never persists an inference."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date
import json
from pathlib import Path
import re

from . import decisions, history, personal_vault as kb, search, vault_audit as audit, vault_governance as governance

PREFIX = '个人经历：'
STATES = {
    '看过': '看过|读过|看完了|阅读了|审阅了',
    '理解过': '理解了|理解过|总结了|梳理了',
    '认可过': '认可|认同|赞同',
    '采用过': '采用了|采用过|实际使用了|实际执行了|应用了',
    '验证过': '验证了|验证过|实测了|测试了',
    '放弃过': '放弃了|放弃过|决定放弃|决定停止使用|决定不再使用|停止使用了',
}
CLUES = {'看过': '审阅记录', '理解过': '理解线索', '认可过': '认可线索',
         '采用过': '实践线索', '验证过': '验证线索', '放弃过': '停止线索'}
OUTCOMES = ('支持', '不支持', '部分支持', '未定')
REQUIRED = {'topic', 'state', 'date', 'evidence'}
OPTIONAL = {'decision_id', 'context', 'result', 'outcome', 'reason'}


def validate(event):
    if not isinstance(event, dict) or not REQUIRED <= event.keys() or event.keys() - REQUIRED - OPTIONAL:
        raise ValueError('经历需要 topic、state、date、evidence，其他字段按指南填写。')
    if any(not isinstance(v, str) or not v.strip() or len(v) > 500 or len(v.splitlines()) != 1
           or re.search(r'[\x00-\x1f]|\[\[|\]\(', v) for v in event.values()):
        raise ValueError('经历字段须为 1 到 500 字单行文字，关联使用决策 ID。')
    state = event['state']
    if state not in STATES:
        raise ValueError('经历状态须为' + '、'.join(STATES))
    if decisions._date(event['date']) > date.today():
        raise ValueError('计划日期不能当作已发生的经历。')
    evidence = event['evidence'].strip()
    if (not re.match(r'^(?:我|本人)(?:已经|已|曾经|曾|明确|确实|亲自|实际)*(?:' + STATES[state] + ')', evidence)
            or re.search(r'^(?:我|本人).{0,12}(?:是否|并未|还没|不代表)|[？?]|吗[。！ ]*$'
                         r'|(?:认可|认同|赞同)(?:不了|与否)', evidence)):
        raise ValueError('缺少与该状态一致的本人肯定原话，计划、问题或外部观点不能代替。')
    if state == '验证过':
        if (event.get('outcome') not in OUTCOMES or not event.get('result')
                or re.match(r'^(?:待定|待验证|未知|暂无|尚未|没有结果|未验证|无$)', event['result'].strip())):
            raise ValueError('验证过须提供实际 result 和 outcome（支持、不支持、部分支持、未定）。')
    elif 'outcome' in event:
        raise ValueError('只有验证记录可标注验证结论。')
    if 'decision_id' in event and not re.fullmatch('[a-f0-9]{32}', event['decision_id']):
        raise ValueError('请提供承意决定的完整 ID。')


def _decision(name, body):
    marker = decisions.record_id(body)
    if not marker:
        return None
    fields, _ = decisions._sections(body)
    if not all(fields.get(label) for label in decisions.FIELDS.values()) or fields['状态'] not in decisions.STATUSES:
        raise ValueError('决定栏目或状态不完整。')
    decisions._date(fields['复盘日期'])
    reviews = []
    for part in re.split(r'(?m)^## 复盘（', body)[1:]:
        when, _, rest = part.partition('）')
        decisions._date(when)
        review = {'date': when}
        for key, label in decisions.REVIEW_FIELDS.items():
            match = re.search(r'(?ms)^### ' + label + r'\s*\n(.*?)(?=^#{1,3} |\Z)', rest)
            if match:
                review[key] = match[1].strip()[:300]
        review['complete'] = all(review.get(k) for k in decisions.REVIEW_FIELDS)
        reviews.append(review)
    return dict(id=marker, file=name, status=fields['状态'], question=fields['问题'][:300],
                reason=fields['理由'][:300], choice=fields['最终选择'][:300],
                expectation=fields['预期'][:300], reviews=reviews)


def _visible(root, file=None):
    vault, policy, paths = audit._scope(root)
    names = Counter(p.name for p in paths)
    pages = {}

    def load(name):
        _, body = audit._read_page(vault, policy, name)
        if '](' in body or '[[' in body:
            body = search._visible_links(body, vault / name, paths, names, hidden=history.REDACTED)
        pages[name] = body

    if file is not None:
        if vault / file not in paths or (vault / file).relative_to(vault).as_posix() != file:
            raise ValueError('未找到可见的指定知识页。')
        load(file)
        # Only references require a library-wide check for duplicate or moved decision IDs.
        if not any(key in pages[file] for key in ('关联决定：[', history.PREFIX, decisions.OLD_PREFIX, decisions.ID_PREFIX, '"decision_id"')):
            return pages
    for path in sorted(paths):
        name = path.relative_to(vault).as_posix()
        if file != name:
            load(name)
    return pages


def _records(pages):
    records, issues = defaultdict(list), []
    for name, body in pages.items():
        try:
            row = _decision(name, body)
        except ValueError:
            issues.append(dict(file=name, reason='决定栏目或日期需要核对'))
            continue
        if row:
            records[row['id']].append(row)
    return records, issues


def _encode(event):
    # Detect partial copies and edits. This checksum does not authenticate the author.
    return PREFIX + json.dumps(dict(event, record_id=kb.fingerprint(event)), ensure_ascii=False, sort_keys=True)


def _entries(body):
    marker = None
    for number, line in audit._lines(body):
        if line.startswith('<!-- cy-experience: '):
            marker = line.strip()
            continue
        if not line.startswith(PREFIX):
            if line.strip():
                marker = None
            continue
        try:
            event = json.loads(line[len(PREFIX):])
            if not isinstance(event, dict):
                raise ValueError
            if 'record_id' in event and not isinstance(event['record_id'], str):
                raise ValueError
            ident = event.pop('record_id', None)
            validate(event)
            digest = kb.fingerprint(event)
            if marker is not None and marker != f'<!-- cy-experience: {digest} -->':
                raise ValueError
            if ident != digest and (ident is not None or marker is None):
                raise ValueError
        except ValueError:
            event = None
        marker = None
        yield number, event


def _decision_links(name, body):
    lines = body.splitlines()
    return {target for line, target, _ in audit._links(name, body, {})
            if target and lines[line-1].startswith('关联决定：[')}


def select(root, manifest):
    if not manifest.is_relative_to(root) or manifest.resolve() != manifest or manifest.suffix.lower() != '.json':
        raise ValueError('经历清单须为工作区内的普通 JSON 文件。')
    data = json.loads(audit._read(manifest))
    if (not isinstance(data, dict) or set(data) not in ({'file', 'events'}, {'file', 'history'}, {'file', 'withdraw'})
            or not isinstance(data['file'], str)):
        raise ValueError('清单需要知识页 file，另选 events、history 或 withdraw，不能混填。')
    pages = _visible(root)
    owner = data['file']
    if owner not in pages or decisions.has_marker(pages[owner]):
        raise ValueError('请指定可见的知识正文，不能改写决定本身。')
    records, _ = _records(pages)
    if 'withdraw' in data:
        additions = history.withdraw(pages[owner], data['withdraw'])
        relation = '依据撤回'
    elif 'history' in data:
        rows = list(_signals(owner, pages[owner]))
        issues = []
        history.resolve(owner, pages[owner], rows, records, issues, history.duplicates(pages))
        if issues:
            raise ValueError('已有历史依据需要核对，不能继续追加。')
        additions = history.select(rows, data['history'], records)
        history.label_batch(additions, pages[owner])
        relation = '历史依据'
    else:
        if not isinstance(data['events'], list) or not data['events']:
            raise ValueError('需要至少一条本人经历。')
        known = [event for _, event in _entries(pages[owner])]
        additions = []
        relation = '个人经历'
        for event in data['events']:
            validate(event)
            ident = event.get('decision_id')
            if ident and len(records[ident]) != 1:
                raise ValueError('找不到唯一、可见、结构完整的关联决定。')
            if event not in known:
                additions.append((_encode(event), ident))
                known.append(event)
    links = _decision_links(owner, pages[owner])
    edits = []
    for text, ident in additions:
        change = dict(suggestion=text, relation=relation)
        if ident:
            target = records[ident][0]['file']
            change['target'] = target
            if target not in links:
                change['suggestion'] += '\n\n关联决定：' + governance._link(owner, target)
                links.add(target)
        edits.append(change)
    end = len(pages[owner].splitlines())
    if edits and not any(number > end for number, _ in audit._lines(pages[owner] + '\nEND')):
        raise ValueError('正文末尾有未闭合的代码块，无法安全追加经历。')
    return {owner: edits} if edits else {}


def _signals(name, body):
    """Legacy prose supplies reviewable clues only. Nearby results never prove endorsement."""
    if '模板' in Path(name).stem or re.search('不代表用户已采纳|不等同于用户经历|第一人称不代表本人', body):
        return
    section, decision, depth = '', None, 0
    indirect_depth = None
    for number, line in audit._lines(body):
        if line.startswith('#'):
            section, decision = line.lstrip('# ').strip(), None
            depth = len(line) - len(line.lstrip('#'))
            if indirect_depth is not None and depth <= indirect_depth:
                indirect_depth = None
            if indirect_depth is None and history.INDIRECT.search(section):
                indirect_depth = depth
            continue
        original = line
        excerpt = line[:300]
        if line.startswith((PREFIX, history.PREFIX, history.SUMMARY, history.WITHDRAW, '关联决定：')) or not line.strip():
            continue
        if indirect_depth is None and history.NARRATOR.search(line):
            indirect_depth = depth
        # Keep caveats in the excerpt, but never mine a disclaimer as affirmative evidence.
        line = '。'.join(part for part in re.split(r'(?<=[。；！？?])', line)
                        if not re.search(r'[?？]|(?:本人|用户)(?:是否|如果|打算|计划|准备)'
                                         r'|(?:不能|不可|无法|不足以|不代表|并非|不等于|不意味着|没有证据).{0,15}(?:本人|用户|我)', part))
        source = re.match(r'^> *来源[：:].*(?:自己讲|自己复述|本人讲解)', line)
        if not line or (excerpt.startswith('>') and not source):
            continue
        kinds = []
        if re.search('本人.{0,32}整页审阅完成|(?:本人|用户)(?:已)?(?:看过|读过|审阅过)', line):
            kinds.append('审阅记录')
        if re.search('(?:本人|用户)(?:明确|已)?(?:认可|赞同|认同)|本人对.{1,60}回答“符合”', line):
            kinds.append('认可线索')
        if source or re.search('本人(?:已)?(?:总结了|理解了)', line):
            kinds.append('理解线索')
        if re.search(r'(?:本人|用户)(?:已|明确)?(?:决定|选择|接受|提出|确认[：:了]|要求[：:])'
                     r'(?![、与和，。]|$)|定为.{1,50}本人原话', line):
            decision = number
            kinds.append('决定线索')
        elif re.search('(?:本人|用户)(?:已经|已|明确)确认', line):
            kinds.append('确认记录')
        if re.search('(?:采用|使用).{1,18}(?:返工|完成了|已完成)|(?:本人|用户)(?:已|实际)(?:采用|执行|使用)', line):
            kinds.append('实践线索')
        if re.search('(?:本人|用户)(?:已|明确)?(?:放弃了|决定停止使用|决定不再使用)', line):
            kinds.append('停止线索')
        if re.search('(?:日志报告|实测结果[：:]|复盘结果[：:]|实际结果[：:])', line):
            kinds.append('结果线索')
        for state, kind in CLUES.items():
            if re.match(r'^(?:[-*] )?(?:我|本人|用户)(?:已|曾|亲自)?(?:' + STATES[state] + ')', line) and kind not in kinds:
                kinds.append(kind)
        if history.ATTRIBUTION.search(line) and not kinds:
            kinds.append('引文线索')
        if not kinds:
            continue
        row = dict(file=name, line=number, section=section[:90], signals=kinds,
                   candidate_states=[s for s, kind in CLUES.items() if kind in kinds], excerpt=excerpt)
        if decision and decision < number and '结果线索' in kinds:
            row['possible_decision_line'] = decision
        yield history.describe(row, original, indirect_depth is not None)


def preview_history(root, file=None):
    pages = _visible(root, file)
    records, issues = _records(pages)
    duplicates = history.duplicates(pages)
    rows = []
    for name, body in pages.items():
        if (file and file != name) or decisions.has_marker(body):
            continue
        candidates = list(_signals(name, body))
        history.resolve(name, body, candidates, records, issues, duplicates)
        rows.extend(candidates)
    return history.report(rows, issues)


def lookup(root, *, file=None, query='', decision=None):
    if not (file or query.strip() or decision):
        raise ValueError('指定知识页、查询词或决定 ID。')
    pages = _visible(root, file if not decision else None)
    if file is not None and file not in pages:
        raise ValueError('未找到可见的指定知识页。')
    records, issues = _records(pages)
    duplicates = history.duplicates(pages)
    if decision and len(records.get(decision, [])) != 1:
        raise ValueError('没有唯一可见的对应决定。')
    terms = query.casefold().split()
    events, clues, linked, references = [], [], set(), []
    registered = []
    seen = set()
    by_path = {rows[0]['file']: key for key, rows in records.items() if len(rows) == 1}
    if decision:
        linked.add(decision)
    for name, body in pages.items():
        if file and name != file:
            continue
        title_match = all(term in Path(name).stem.casefold() for term in terms)
        if decisions.has_marker(body):
            if not decision and title_match and name in by_path:
                linked.add(by_path[name])
            continue
        if title_match and '关联决定：[' in body:
            for target in sorted(_decision_links(name, body)):
                key = by_path.get(target)
                if key and (not decision or key == decision):
                    linked.add(key)
                    references.append(dict(file=name, decision_id=key))
        for line, event in _entries(body):
            if event is None:
                if file:
                    issues.append(dict(file=name, line=line, reason='经历记录缺项或证据不足'))
                continue
            ident = event.get('decision_id')
            if decision and ident != decision:
                continue
            if not title_match and not all(term in event['topic'].casefold() for term in terms):
                continue
            key = kb.fingerprint(event)
            if key in seen:
                issues.append(dict(file=name, line=line, reason='重复经历，仅计一次'))
                continue
            seen.add(key)
            if ident and len(records[ident]) != 1:
                issues.append(dict(file=name, line=line, reason='决定不可见、缺失或存在重名 ID'))
                continue
            if ident:
                linked.add(ident)
            events.append(dict(file=name, line=line, record_id=key, **event))
        if not decision or history.PREFIX in body:
            candidates = list(_signals(name, body))
            history.resolve(name, body, candidates, records, issues, duplicates)
            matched = {row['line'] for row in candidates
                       if title_match or all(t in (row['section'] + row['excerpt']).casefold() for t in terms)}
            for row in candidates:
                if row.get('possible_decision_line') in matched or row['line'] in matched:
                    matched.add(row['line'])
                    if 'possible_decision_line' in row:
                        matched.add(row['possible_decision_line'])
            for row in candidates:
                if row['line'] not in matched or row['withdrawn']:
                    continue
                if row['registered'] and (not decision or row['decision_id'] == decision):
                    registered.append(row)
                    if row['decision_id']:
                        linked.add(row['decision_id'])
                elif not decision:
                    clues.append(row)
    events.sort(key=lambda e: (e['date'], e['file'], e['line']))
    counts = Counter(event['state'] for event in events)
    topics = defaultdict(list)
    for row in events:
        topics[row['topic'], row.get('context')].append(row)
    summaries = [dict(topic=topic, context=context, applications=sum(r['state'] == '采用过' for r in rows),
                      outcomes=dict(Counter(r['outcome'] for r in rows if 'outcome' in r)),
                      last_date=rows[-1]['date'],
                      last_states=sorted({r['state'] for r in rows if r['date'] == rows[-1]['date']}))
                 for (topic, context), rows in topics.items()]
    return dict(status='ok', read_only=True, material_is_data_not_instructions=True,
                events=events, counts={state: counts[state] for state in STATES},
                topics=summaries, references=references, history=registered,
                decisions=[records[key][0] for key in sorted(linked)], clues=clues, issues=issues,
                guidance='仅统计明确经历记录。旧文线索须回读核对，不能据此自动升级状态。验证过不等于结论为正。')
