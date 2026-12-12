from __future__ import annotations

from collections import Counter, defaultdict
from difflib import SequenceMatcher
from functools import lru_cache
from itertools import chain
import re

from . import measures
from .measures import normalized_amount as normalized_amount
from .common import SKILL_ROOT, read_json


HAN = re.compile(r'[\u4e00-\u9fff]+')
ENGLISH = re.compile(r'(?<![A-Za-z0-9])[A-Za-z][A-Za-z0-9]{2,31}(?![A-Za-z0-9])')
MIXED = re.compile(r'(?<![A-Za-z0-9])([A-Za-z]{1,6})[ \t]*([\u4e00-\u9fff]{1,6})')
MARKERS = ('到手价', '到手', '售价', '原价', '单价', '总价', '重量', '净含量', '总计', '版本号', '型号', '容量', '时长', '充电功率', '功率', '电压', '电流', '帧率', '刷新率', '净重', '内存')
NEGATIONS = re.compile(r'不得|不要|不能|不会|没有|并非|并不|从未|禁止|无需|不应|不可|并未')
NAME_CUE = re.compile(r'(?:名叫|叫做|邀请了|创始人|主持人|英文名|产品名|品牌名|选手)([\u4e00-\u9fff]{2,6}?)(?=作为|表示|参加|的|是|[，。！？\s]|$)')


@lru_cache(maxsize=65536)
def syllables(word):
    from pypinyin import Style, lazy_pinyin
    return tuple(lazy_pinyin(word, style=Style.NORMAL, errors='default'))


@lru_cache(maxsize=2048)
def _sounds_like(syllable):
    short = re.sub(r'^([zcs])h', r'\1', syllable)
    short = re.sub(r'^(n|l)', 'l', short)
    return re.sub(r'([aei])ng$', r'\1n', short)


@lru_cache(maxsize=8192)
def _transliteration(sounds):
    parts = [re.sub(r'^(ke|ge|te|de|bu|pu|si|zi|fu|li|mu|ni|le)$', lambda m: m[0][0], s) for s in sounds]
    return ''.join(parts).replace('ao', 'aw').replace('ou', 'o').replace('ai', 'i')


def _latin(word):
    return re.sub(r'[^a-z0-9]', '', word.casefold()).replace('ck', 'k').replace('c', 'k').replace('ph', 'f')


def _compact(word):
    return re.sub(r'([a-z])\1+', r'\1', _latin(word))


def _similar(left, right):
    if abs(len(left) - len(right)) > 2 or min(len(left), len(right)) < 4 or left[0] != right[0]:
        return False
    if re.findall(r'\d+', left) != re.findall(r'\d+', right):
        return False
    if left[-1] == right[-1] and len(left) >= 6 and _compact(left) == _compact(right):
        return True
    ratio = SequenceMatcher(None, left, right, autojunk=False).ratio()
    return ratio >= (0.82 if max(len(left), len(right)) >= 6 else 0.86)


def _pins(sounds):
    return [sounds[:i] + sounds[i+1:] for i in range(len(sounds))]


def _entry(word, source, provenance, **details):
    return {'word': word, 'source': source, 'provenance': provenance, **details}


@lru_cache(maxsize=1)
def _domains():
    return read_json(SKILL_ROOT / 'assets/term-domains.json')


def domains(context, text):
    body = ' '.join([context['title'], context['description'], *context['tags'], text]).casefold()
    found = []
    for domain in _domains():
        signals = []
        for word in domain['signals']:
            if word.isascii():
                if re.search(r'(?<![a-z0-9])' + re.escape(word.casefold()) + r'(?![a-z0-9])', body):
                    signals.append(word)
            elif word in body:
                signals.append(word)
        if len(signals) >= 2:
            found.append({**domain, 'signals': signals})
    return sorted(found, key=lambda d: -len(d['signals']))[:2]


LETTERS = {'a': ('ei', 'ai'), 'b': ('bi',), 'c': ('xi', 'si'), 'd': ('di',), 'e': ('yi',),
           'g': ('ji',), 'p': ('pi',), 'q': ('qiu',), 't': ('ti',), 'u': ('you',), 'v': ('wei',)}
DIGITS = {'0': ('ling',), '1': ('yi', 'wan'), '2': ('er', 'tu'), '3': ('san',), '4': ('si', 'fo'),
          '5': ('wu',), '6': ('liu',), '7': ('qi',), '8': ('ba',), '9': ('jiu',)}


def _entries(project, personal, context, raw, learned, active):
    if project:
        for data in project['terms']:
            yield _entry(data['word'], '项目词库', data['provenance'], aliases=data['aliases'],
                         project=project['name'], evidence=data['evidence'])
    yield from learned
    heading = ' '.join([context['title'], context['account'], context['description'], *context['tags']])
    for match in ENGLISH.finditer(heading):
        yield _entry(match[0], '本条标题或文案', 'reference')
    for match in re.finditer(r'[「“《【"]([^」”》】"\n]{3,48})[」”》】"]', heading):
        value = match[1].strip()
        if value:
            yield _entry(value, '本条明确标出的名称', 'reference')
    for match in re.finditer(r'\b[A-Za-z]{2,20}(?:[ -][A-Za-z]{2,20}){1,4}\b', heading, re.ASCII):
        yield _entry(match[0], '本条英文词组', 'reference')
    for word, record in personal.items():
        explicit = any(entry['kind'] in {'manual', 'import'} for entry in record['origins'])
        independent = {entry.get('item') for entry in record['origins'] if entry.get('item')}
        if explicit or len(independent) >= 2:
            yield _entry(word, '个人词库', 'reference' if explicit else 'repeated')
    for domain in active:
        for word in domain['terms']:
            yield _entry(word, '领域参考词', 'domain', domain=domain['label'])
    common = Counter(m[0] for m in ENGLISH.finditer(raw))
    for word, count in common.most_common():
        if count >= 2 and len(word) >= 6 and re.search(r'[A-Z]', word):
            yield _entry(word, '本稿多次出现', 'consistency', count=count)
    names = Counter(m[1] for m in NAME_CUE.finditer(raw))
    for name, count in names.items():
        if count >= 2 and len(name) >= 3:
            yield _entry(name, '本稿多次出现', 'consistency', count=count)


class Index:
    def __init__(self, project, personal, context, raw, learned, denied):
        self.denied = set(denied)
        self.english = defaultdict(list)
        self.chinese = defaultdict(list)
        self.shorter = defaultdict(list)
        self.single = defaultdict(list)
        self.aliases = defaultdict(list)
        self.phrases = defaultdict(list)
        self.confirmed = set()
        self.codes = defaultdict(list)
        self.active = domains(context, raw)
        self.occurrences = Counter(m[0].casefold() for m in ENGLISH.finditer(raw))
        acronyms = {m[0].upper() for m in ENGLISH.finditer(raw) if m[0].isupper() and len(m[0]) <= 5}
        acronyms.update(w for domain in self.active for w in domain['terms'] if w.isupper() and len(w) <= 5)
        self.acronyms = {w: self.occurrences[w.casefold()] for w in sorted(acronyms)
                         if self.occurrences[w.casefold()] >= 2}
        self.terms = set()
        self.inferred = set()
        self.sizes = set()
        for entry in _entries(project, personal, context, raw, learned, self.active):
            word = entry['word']
            key = word.casefold()
            if word in self.denied:
                continue
            for alias in entry.get('aliases', []):
                if alias not in self.denied and alias.casefold() != key:
                    self.aliases[alias[0].casefold()].append((alias, entry))
                    if entry.get('project') and entry.get('provenance') == 'user':
                        self.confirmed.add(alias.casefold())
            if key in self.terms:
                continue
            self.terms.add(key)
            if entry['provenance'] == 'consistency':
                self.inferred.add(key)
            if len(word) == 2 and key[0] in LETTERS and key[1] in DIGITS:
                for initial in LETTERS[key[0]]:
                    for digit in DIGITS[key[1]]:
                        self.codes[initial, digit].append(entry)
            if re.fullmatch(r'[A-Za-z]{2,}(?:[ -][A-Za-z]{2,}){1,5}', word):
                pieces = tuple(re.split('[ -]', key))
                for slot in range(len(pieces)):
                    self.phrases[slot, _pins(pieces)[slot]].append((entry, pieces[slot]))
            if ENGLISH.fullmatch(word):
                self.english[key[0]].append(entry)
            if not (HAN.fullmatch(word) and 2 <= len(word) <= 12):
                continue
            if len(word) == 2 and not entry.get('project') and entry['provenance'] != 'domain':
                continue
            sounds = syllables(word)
            self.chinese[sounds].append(entry)
            self.sizes.add(len(sounds))
            if len(word) >= 3:
                for i, variant in enumerate(_pins(sounds)):
                    self.single[i, variant].append(entry)
                    if len(word) >= 4 and 0 < i < len(word)-1:
                        self.shorter[variant].append(entry)
                        self.sizes.add(len(variant))
                self.sizes.add(len(word) + 1)

    def _han(self, raw, sounds, known):
        if raw in known and len(raw) <= 2 and sounds not in self.codes:
            for entry in self.chinese.get(sounds, ()):
                if entry.get('project') and entry['provenance'] == 'user' and entry['word'] != raw:
                    yield entry, '本项目已确认的同音词', 70
            return
        if len(sounds) == 2:
            for entry in self.codes.get(sounds, ()):
                if raw not in known or raw.endswith('万'):
                    yield entry, '字母与数字混读', 74
        for entry in self.chinese.get(sounds, ()):
            if entry['word'] != raw and (len(raw) >= 3 or entry.get('project') or entry['provenance'] == 'domain'):
                yield entry, '场景同音', 86
        for entry in self.shorter.get(sounds, ()):
            if raw[0] == entry['word'][0] and raw[-1] == entry['word'][-1]:
                yield entry, '疑似漏字', 78
        if len(raw) < 3 or raw in known:
            return
        for i, variant in enumerate(_pins(sounds)):
            for entry in self.single.get((i, variant), ()):
                target = entry['word']
                if sounds[i] == syllables(target)[i]:
                    continue
                same = sum(a == b for a, b in zip(raw, target))
                near = _sounds_like(sounds[i]) == _sounds_like(syllables(target)[i])
                if entry['provenance'] == 'domain' and not near:
                    continue
                if same >= len(raw) - 1 and (near or 0 < i < len(raw) - 1 or len(raw) >= 4):
                    yield entry, '近音或一字差异', 76 if near else 69
            if 0 < i < len(raw)-1 and len(raw) >= 4:
                for entry in self.chinese.get(variant, ()):
                    if raw[:i] + raw[i+1:] == entry['word']:
                        yield entry, '疑似多字', 75

    def _proposals(self, text, known):
        for a, char in enumerate(text):
            for alias, entry in self.aliases.get(char.casefold(), ()):
                b = a + len(alias)
                if text[a:b].casefold() != alias.casefold():
                    continue
                if alias[0].isascii() and a and text[a-1].isascii() and text[a-1].isalnum():
                    continue
                if alias[-1].isascii() and b < len(text) and text[b].isascii() and text[b].isalnum():
                    continue
                yield a, b, entry, '已登记别名', 96
        if self.phrases:
            for phrase in re.finditer(r'(?<![a-zA-Z])[a-zA-Z]{2,}(?:[ \t-]+[a-zA-Z]{2,})+', text):
                words = list(re.finditer('[a-zA-Z]+', phrase[0]))
                for start in range(len(words)-1):
                    for length in range(2, min(6, len(words)-start)+1):
                        group = words[start:start+length]
                        parts = tuple(word[0].casefold() for word in group)
                        for slot, others in enumerate(_pins(parts)):
                            for entry, word in self.phrases.get((slot, others), ()):
                                variant = parts[slot]
                                if word == variant or min(len(word), len(variant)) < 2:
                                    continue
                                similarity = SequenceMatcher(None, variant, word, autojunk=False).ratio()
                                anchored = any(len(key) >= 4 for key in others)
                                phonetic = (anchored and word[0] == variant[0] and word[-1] == variant[-1]
                                            and len(word) == len(variant) and len(word) >= 4)
                                if similarity >= 0.65 or phonetic or (word[0] == variant[0] and len(parts) >= 3):
                                    yield (phrase.start()+group[0].start(), phrase.start()+group[-1].end(),
                                           entry, '英文词组中有一词与参考写法相近', 76)
        if self.english or self.acronyms:
            for match in ENGLISH.finditer(text):
                raw = match[0].casefold()
                if match[0].isupper() and 3 <= len(raw) <= 5 and raw not in self.terms:
                    for key, count in self.acronyms.items():
                        if (count >= max(2, 2*self.occurrences[raw]) and len(key) == len(raw)
                                and sum(x != y for x, y in zip(key, match[0])) == 1):
                            yield *match.span(), _entry(key, '同稿缩写', 'consistency', count=count), '缩写前后不一致', 82
                if raw in self.terms and raw not in self.inferred:
                    continue
                for entry in self.english.get(raw[0], ()):
                    if raw == entry['word'].casefold() or (raw in self.inferred and entry['provenance'] == 'consistency'):
                        continue
                    target = entry['word'].casefold()
                    if _similar(raw, target):
                        yield *match.span(), entry, '英文拼写或前后写法不一致', 81
                    elif (entry['source'] == '本条标题或文案' and not self.occurrences[target]
                          and re.fullmatch(r'[A-Z][a-z]{2,}[A-Z][a-z]+', entry['word'])
                          and re.fullmatch(r'[A-Z][a-z]{2,}[A-Z][a-z]+', match[0])
                          and raw[:3] == target[:3]
                          and (SequenceMatcher(None, raw, target, autojunk=False).ratio() >= 0.75
                               or (min(len(raw), len(target)) >= 6 and abs(len(raw)-len(target)) <= 1
                                   and (Counter(raw) & Counter(target)).total() >= min(len(raw), len(target))))):
                        yield *match.span(), entry, '与本条标题中的混合大小写名称近似', 66
                    elif (entry['provenance'] in {'domain', 'reference', 'user'} and self.occurrences[raw] >= 2
                          and re.search(r'[a-z][A-Z]', entry['word']) and 6 <= len(raw) <= len(target)
                          and len(target) - len(raw) <= 3 and raw[:5] == target[:5]
                          and SequenceMatcher(None, raw, target, autojunk=False).ratio() >= 0.6):
                        yield *match.span(), entry, '品牌名后半段可能被拆读', 68
            for match in MIXED.finditer(text):
                prefix = match[1].casefold()
                for entry in self.english.get(prefix[0], ()):
                    target = entry['word'].casefold()
                    if len(target) < 4 or not target.startswith(prefix) or len(target) - len(prefix) < 2:
                        continue
                    tail = _latin(target[len(prefix):])
                    for n in range(1, len(match[2]) + 1):
                        sounds = _transliteration(syllables(match[2][:n]))
                        if tail == sounds or (len(tail) >= 5 and _similar(sounds, tail)):
                            yield match.start(), match.start(2) + n, entry, '中英混读', 77
                            break
        if self.codes:
            self.sizes.add(2)
        if not self.sizes:
            return
        for match in HAN.finditer(text):
            sounds = syllables(match[0])
            if len(sounds) != len(match[0]):
                continue
            for offset in range(len(sounds)):
                for size in self.sizes:
                    if offset + size > len(sounds):
                        continue
                    a = match.start() + offset
                    raw = text[a:a+size]
                    if raw in self.terms:
                        continue
                    for entry, reason, score in self._han(raw, sounds[offset:offset+size], known):
                        yield a, a+size, entry, reason, score

    def suggestions(self, text, known, occupied, contextual):
        proposals, protected, existing = [], set(occupied), set()
        for run in HAN.finditer(text):
            for a in range(run.start(), run.end()):
                for size in self.sizes:
                    if a+size <= run.end() and text[a:a+size] in self.terms:
                        existing.add((a, a+size))
        for a, b, entry, reason, score in chain(self._proposals(text, known), contextual):
            if text[a:b] in self.denied or entry['word'] in self.denied:
                continue
            provenance = entry['provenance']
            weight = {'user': 12, 'reference': 4, 'repeated': 6, 'candidate': -35,
                      'consistency': -5}.get(provenance, 0)
            proposals.append((score + weight, a, b, entry, reason))
        for score, a, b, entry, reason in sorted(proposals, key=lambda p: (-p[0], p[1], -p[2], p[3]['word'])):
            if any(a < y and x < b for x, y in protected):
                continue
            if (text[a:b].casefold() not in self.confirmed
                    and any(a < y and x < b and not (entry['source'] == '本视频上下文' and a <= x and y <= b
                       and text[x:y] == entry['word'][x-a:y-a]) for x, y in existing)):
                continue
            protected.add((a, b))
            yield a, b, entry, reason, score


def checkpoints(text: str) -> list[dict]:
    points = []
    for hit in measures.AMOUNTS.finditer(text):
        token = hit[0]
        if not any(c.isdigit() for c in token) and not re.search(r'[^零〇一二两三四五六七八九十百千万亿点]', token):
            continue
        if hit.start() and text[hit.start()-1].isascii() and text[hit.start()-1].isalpha() and token[0].isdigit():
            continue
        prior = text[max(0, hit.start()-8):hit.start()]
        label = next((x for x in MARKERS if re.search(x + r'[为是约共：: ]*$', prior)), None)
        points.append({'offset_start': hit.start(), 'offset_end': hit.end(), 'text': token,
                       'label': label, 'kind': 'quantity'})
    for regex, kind in ((NEGATIONS, 'negation'), (NAME_CUE, 'name'), (ENGLISH, 'latin')):
        for hit in regex.finditer(text):
            a, b = hit.span(1 if kind == 'name' else 0)
            points.append({'offset_start': a, 'offset_end': b, 'text': text[a:b], 'kind': kind})
    return sorted(points, key=lambda point: point['offset_start'])
