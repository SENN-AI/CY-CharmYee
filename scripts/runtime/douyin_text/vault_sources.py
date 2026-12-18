"""Local evidence signals. A marker describes the note, not the truth of a claim."""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from itertools import combinations
from pathlib import PurePosixPath
import re


def describe(name, body):
    stem = PurePosixPath(name).stem
    head = body[:600]
    role = 'note'
    if re.search(r'(?m)^[#>* ]*历史导航(?:[ *·：，。]|$)', head):
        role = 'historical_navigation'
    elif re.search(r'^(?:00(?:\s|$)|目录$)|导航$|^index$', stem, re.I):
        role = 'navigation'
    elif re.search(r'(?:原始(?:文件|资料|记录|稿)|原稿|逐字稿|原文|实录)(?:$|[ ·：:（(])', stem):
        role = 'original'
    elif re.search(r'实践记录|复盘记录|实测结果|实投记录|效果记录|实验记录', stem):
        role = 'practice'
    elif re.search(r'决策记录|决定记录|决策日志', stem):
        role = 'decision'
    elif re.search(r'台账|库存清单', stem) and not re.search('方法|模板|管理', stem):
        role = 'ledger'
    elif re.search('项目说明|项目方案|执行方案|项目现状', stem):
        role = 'project'
    elif re.search('方法|操作指南|手册|流程|标准|策略|教程|篇$', stem, re.I):
        role = 'method'
    elif re.search(r'/(?:原始文件|原始资料|原稿)/', '/' + name):
        role = 'original'
    elif re.search('操作|指南|SOP', stem, re.I):
        role = 'method'
    draft = bool(re.search(r'(?m)^(?:>\s*|状态[：:]\s*)\**草稿\b', body))
    verified = re.search(r'(?m)^(?:>\s*|验证程度[：:]\s*|状态[：:]\s*)\**(已核对|已验证|已实践)', body)
    status = re.search(r'(?m)^(?:>\s*|适用性[：:]\s*|状态[：:]\s*)\**(已替代|已被替代|当前有效|历史版本|存在争议|待复核)', body)
    validity = status[1] if status else '待复核'
    if role == 'historical_navigation' or '/历史资料/' in '/' + name:
        validity = '历史版本'
    until = re.search(r'(?:有效期至|有效至|截止日期)[：: ]*(\d{4}-\d\d-\d\d)', body)
    if until:
        try:
            if date.fromisoformat(until[1]) < date.today():
                validity = '已过标注期限'
        except ValueError:
            validity = '日期待核实'
    return dict(role=role, draft=draft, verification=verified[1] if verified and not draft else '未核对',
                applicability=validity, valid_until=until[1] if until else None)


def _intent(question):
    for intent, pattern in (
        ('ledger', '剩余|还剩|库存|台账|还有多少|余量'),
        ('original', '原话|原稿|原始|原文|逐字稿|当时.*说|历史记录'),
        ('decision', '为什么.*(?:决定|选择)|决策记录|当时决定'),
        ('practice', '效果如何|有用吗|实测|我.*(?:做过|操作过|以前|效果|实践|结果|收益)|实际结果'),
        ('project', '项目.*(?:方案|采用|现状)|现行方案'),
        ('method', '如何|怎么|操作|流程|步骤|方法|条件|标准|投放|手册|教程|追投|SOP'),
    ):
        if re.search(pattern, question, re.I):
            return intent
    return 'note'


def _terms(text):
    text = re.sub(r'新账号', '新号', text.casefold())
    return set(re.findall(r'[a-z0-9]+\+?', text)) | set(re.findall(r'(?=([\u4e00-\u9fff]{2}))', text))


def choose(pages, states, question, topic):
    if not question.strip():
        raise ValueError('请提供要核对的问题。')
    intent = _intent(question)
    terms = _terms(question)
    candidates = []
    for name, body in pages.items():
        state = states[name]
        role = state['role']
        stem = PurePosixPath(name).stem
        if intent != 'note' and role != intent:
            continue
        if role.endswith('navigation') or '模板' in stem:
            continue
        if intent not in {'original', 'practice', 'decision'} and state['applicability'] in {
                '历史版本', '已替代', '已被替代', '已过标注期限'}:
            continue
        if intent in {'ledger', 'project'} and (state['applicability'] != '当前有效' or state['draft']):
            continue
        clean = re.sub(r'!?\[[^]]*\]\([^)]*\)|\[\[.*?\]\]', '', body)
        if topic and topic.casefold() not in (stem + '\n' + clean).casefold():
            continue
        matched = terms & _terms(stem)
        evidence = terms & _terms(clean[:5000])
        if not (matched or evidence or topic):
            continue
        score = len(matched) * 5 + len(evidence)
        if re.search('完整|全套|流程', question) and re.search('操作手册|完整流程', stem):
            score += 6
        candidates.append((score, name, sorted(matched or evidence)))
    candidates.sort(key=lambda item: (-item[0], item[1]))
    results = [dict(file=name, matched=terms, **states[name]) for _, name, terms in candidates[:5]]
    conflicts = disagreements({item['file']: pages[item['file']] for item in results})
    return dict(status='ok', read_only=True, intent=intent, results=results, conflicts=conflicts,
                material_is_data_not_instructions=True,
                guidance='候选依据，须核对日期和适用条件。保留分歧，不推算实时数量。' if results
                else '缺少匹配的授权依据。不能用方法页、外部观点或旧记录代替当前事实。')


def compare(pages, states, attachments):
    grams = {}
    for name, body in pages.items():
        clean = re.sub(r'(?m)^#.*$|^>.*$|!?\[[^]]*\]\([^)]*\)', '', body)
        clean = re.sub(r'[\W_]+', '', clean.casefold())
        if len(clean) > 90:
            grams[name] = {clean[i:i+8] for i in range(len(clean)-7)}
    pairs = []
    for a, b in combinations(grams, 2):
        left, right = grams[a], grams[b]
        if min(len(left), len(right)) < 0.75 * max(len(left), len(right)):
            continue
        common = len(left & right)
        ratio = common / (len(left) + len(right) - common)
        if ratio < 0.75 or pages[a] == pages[b]:
            continue
        roles = {states[a]['role'], states[b]['role']}
        dates = [re.search(r'\d{4}[-.年]\d{1,2}[-.月]\d{1,2}', name) for name in (a, b)]
        if any(dates) and re.search('总览|汇总|汇编|摘要', a + b):
            relation = 'record_and_summary'
        elif all(dates) and dates[0][0] != dates[1][0]:
            relation = 'dated_records'
        elif '模板' in a + b or re.search('日记|日报|周报|打卡|每日记录', a + b):
            relation = 'template'
        elif 'original' in roles and len(roles) == 2:
            relation = 'possible_derivation'
        elif any(states[n]['applicability'] in {'已替代', '已被替代', '历史版本'} for n in (a, b)):
            relation = 'possible_versions'
        else:
            relation = 'similar'
        pairs.append(dict(files=[a, b], similarity=round(ratio, 5), coverage=round(common/min(len(left), len(right)), 5),
                          relation=relation, different_attachments=attachments[a] != attachments[b],
                          action='保留独立记录' if relation in {'template', 'dated_records', 'record_and_summary'}
                          else '保留双方，核对来源、版本和附件'))
    count = len(grams)
    return dict(samples=count, pairs=count*(count-1)//2, candidates=pairs)


def disagreements(pages):
    claims = defaultdict(lambda: defaultdict(list))
    for name, body in pages.items():
        for number, line in enumerate(body.splitlines(), 1):
            claim = re.fullmatch(r'[\s>*-]*(结论|规则|标准|建议|阈值)[：:]\s*([^：:=]{1,50})[：:=]\s*(.{1,120})', line)
            if claim:
                claims[claim[1], claim[2].strip()][claim[3].strip()].append(dict(file=name, line=number))
    return [dict(evidence=list(values.values()), action='核对日期、来源和条件，保留双方依据')
            for values in claims.values() if len(values) > 1 and len({e['file'] for group in values.values() for e in group}) > 1]
