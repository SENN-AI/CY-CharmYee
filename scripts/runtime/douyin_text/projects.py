from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re

from .common import artifact_lock, now, read_json, write_json


def _label(value: str, limit: int) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit or any(ord(c) < 32 for c in value):
        raise ValueError(f'项目名称、关键词或词条限 1～{limit} 个可打印字符。')
    return value.strip()


def _names(values, limit):
    if not isinstance(values, list):
        raise ValueError('关键词和别名须为字符串列表。')
    return list(dict.fromkeys(_label(x, limit) for x in values))


def load(root: Path) -> dict:
    path = root / '.local/lexicon/projects.json'
    if not path.exists():
        return {}
    data = read_json(path)
    if not isinstance(data, dict) or data.get('schema') != 1 or not isinstance(data.get('projects'), dict):
        raise ValueError('项目词库无法读取，保留现有文件。')
    return data['projects']


def store(file: Path, root: Path) -> dict:
    data = read_json(file)
    if not isinstance(data, dict) or not isinstance(data.get('terms'), list):
        raise ValueError('需要包含 name 和 terms 的词库清单。')
    name = _label(data.get('name'), 60)
    keywords = _names(data.get('keywords', []), 60)
    accounts = _names(data.get('accounts', []), 100)
    terms, aliases = {}, {}
    for entry in data['terms']:
        if not isinstance(entry, dict):
            raise ValueError('每个项目词条需要 word 和 provenance。')
        word = _label(entry.get('word'), 64)
        kind = entry.get('provenance')
        if kind not in {'user', 'reference', 'candidate'}:
            raise ValueError('provenance 必须是 user、reference 或 candidate。')
        evidence = _label(entry.get('evidence'), 500)
        variants = _names(entry.get('aliases', []), 64)
        if word.casefold() in terms:
            raise ValueError('标准词条重复。')
        for variant in [word, *variants]:
            if aliases.setdefault(variant.casefold(), word) != word:
                raise ValueError('同一写法对应多个不同词条。')
        terms[word.casefold()] = {'word': word, 'aliases': variants, 'provenance': kind, 'evidence': evidence}
    body = {'name': name, 'keywords': keywords, 'accounts': accounts, 'terms': list(terms.values())}
    version = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
    directory = root / '.local/lexicon'
    with artifact_lock(directory, wait_timeout=2):
        items = load(root)
        old = items.get(name)
        if old and old['revision'] == version:
            return {'status': 'unchanged', 'name': name, 'revision': version}
        if (old['revision'] if old else '-') != data.get('expected_revision', '-'):
            raise ValueError('项目词库已变动，请读取当前清单并合并后提交对应 expected_revision。')
        if old:
            write_json(directory / 'project-history' / (old['revision'] + '.json'), old)
        items[name] = {**body, 'revision': version, 'updated': now()}
        write_json(directory / 'projects.json', {'schema': 1, 'projects': items})
    return {'status': 'saved', 'name': name, 'revision': version, 'terms': len(terms)}


def learned(events, selected, source_id):
    if not selected:
        return []
    pairs = {}
    for event in events.values():
        if event['project'] != selected['name'] or event['item'] == source_id:
            continue
        for change in event['changes']:
            if not change['can_suggest'] or not change['original'] or not change['replacement']:
                continue
            key = change['original'], change['replacement']
            pairs.setdefault(key, set()).add(event['item'])
    entries = []
    for (original, replacement), items in pairs.items():
        entries.append({'word': replacement, 'source': '本项目历史校对', 'project': selected['name'],
                        'aliases': [original], 'provenance': 'repeated' if len(items) >= 2 else 'candidate',
                        'independent_items': len(items)})
    return sorted(entries, key=lambda x: -x['independent_items'])


def _hits(phrase, text):
    if phrase.isascii():
        return bool(re.search(r'(?<![a-z0-9])' + re.escape(phrase.casefold()) + r'(?![a-z0-9])', text))
    return phrase.casefold() in text


def choose(catalog: dict, context: dict, text: str, requested: str | None) -> tuple[dict | None, dict]:
    if requested:
        if requested not in catalog:
            raise ValueError('没有这个项目词库，请先检查 lexicon projects。')
        return catalog[requested], {'mode': 'explicit', 'name': requested}
    metadata = ' '.join([context['title'], context['description'], *context['tags']]).casefold()
    body = text.casefold()
    ranked = []
    for name, item in catalog.items():
        account = context['account'] and context['account'] in item['accounts']
        keywords = [x for x in item['keywords'] if len(x) >= 2]
        anchors = [x for x in keywords if _hits(x, metadata)]
        matches = [x for x in keywords if _hits(x, body)]
        if not account and not anchors and len(matches) < 2:
            continue
        score = (8 if account else 0) + 3 * len(anchors) + min(4, len(matches))
        ranked.append((score, name, sorted(set(anchors + matches))))
    ranked.sort(reverse=True)
    if not ranked:
        return None, {'mode': 'general'}
    if len(ranked) > 1 and ranked[0][0] == ranked[1][0]:
        return None, {'mode': 'ambiguous', 'names': [name for score, name, _ in ranked if score == ranked[0][0]]}
    _, name, signals = ranked[0]
    return catalog[name], {'mode': 'matched', 'name': name, 'signals': signals}
