from __future__ import annotations

from collections import Counter, defaultdict
from difflib import SequenceMatcher
from functools import lru_cache
import re

from . import measures, term_match as tm


TRIM = frozenset('的得地了着过是把在从将用有和与就跟给让来去我你他她它这那个吗啊呢呀吧都也又')
NUMERIC = re.compile(r'[零〇一二两三四五六七八九十百千万亿点]')
CUES = re.compile(r'(?:打开|使用|换成|选择|点击|叫做|名叫|给|把|用|到|在|选|叫)([\u4e00-\u9fff]{2})')
CLASSIFIER = re.compile(r'(?:这|那|上一|下一|再来一|多加一|换一)(?:一种|种|个|款|套|层|件|款式|双|张|把|台|条|根|支|本|片|盒|块|杯|瓶)$')
DESCRIPTOR = re.compile(r'(?:这种|那种|这款|那款|这个|那个|选用|换成|买个|买了个)([\u4e00-\u9fff]{3,5}?)(?=比较|更|来|能|很|就|最|是|的|有|真|用|[，。！？ ]|$)')
COMMAND = re.compile(r'(?<![\w.])([a-zA-Z]{2,5})([ \t]+[a-z][a-z0-9-]{1,20})(?![a-z0-9_-])', re.ASCII)
TERMINAL = re.compile(r'终端|命令行|命令是|命令为|命令里|命令提示符|控制台|shell|terminal|powershell|cmd|执行命令', re.I)


OBJECT = re.compile(r'(?:打开|关掉|关闭|点击|选中|使用|按下|换成|加上|选|把|装|按|填入|叫|做|买|用|调|拿|给|交|点|换|切到|设成|切换到)$')
MEASURE_NAME = re.compile(r'([零〇一二两三四五六七八九十百千万亿\d]+)(像素|厘米|毫米|分米|千米|公斤|千克|毫升|赫兹|分钟|小时|毫秒|千瓦|瓦特|安培|伏特|分贝|摄氏度)')
CONNECTOR = re.compile(r'(?<![a-zA-Z0-9])([a-zA-Z0-9]{2,12})[-‐‑ ]([A-Za-z0-9])(?![a-zA-Z0-9])')


def _boundary(raw, word, known):
    offset = next((i for i, pair in enumerate(zip(raw, word)) if pair[0] != pair[1]), len(raw))
    return any(OBJECT.search(word[:i]) and len(word)-i >= 2 and word[i-1:i+1] not in known
               for i in range(1, offset+1))


def _object(text, start, end, word, heading):
    prior = text[max(0,start-6):start]
    if OBJECT.search(prior) or CLASSIFIER.search(prior):
        return True
    return end < len(text) and text[end]+word in heading and bool(OBJECT.fullmatch(text[end]))


@lru_cache(maxsize=4096)
def _variants(char):
    from pypinyin import Style, pinyin
    return tuple(pinyin(char, style=Style.NORMAL, heteronym=True)[0][:3])


def _numeral(text):
    hit = NUMERIC.search(text)
    return hit and (len(text) <= 3 or NUMERIC.search(text, hit.end()))


def _entry(word, field):
    return {'word': word, 'source': '本视频上下文', 'provenance': 'reference', 'fields': [field]}


def _ngrams(heading):
    for match in tm.HAN.finditer(heading):
        text = match[0]
        sounds = tm.syllables(text)
        if len(text) != len(sounds):
            continue
        for i in range(len(text)):
            if text[i] in TRIM:
                continue
            for n in range(2, min(10, len(text)-i)+1):
                word = text[i:i+n]
                if word[-1] in TRIM or _numeral(word) or any(c in '的了把给和与是' for c in word[1:-1]):
                    continue
                yield sounds[i:i+n], word


def _echo(title, sentence):
    return any(title[i:i+2] in sentence for i in range(len(title)-1))


class TitleIndex:
    def __init__(self, context, anchors):
        self.words = defaultdict(list)
        self.names = defaultdict(list)
        self.near = defaultdict(list)
        self.variants = defaultdict(list)
        self.commands = set()
        self.latin_tails = defaultdict(list)
        self.pairs = []
        self.connectors = {}
        self.measured = []
        self.heading = context['title'][:160]
        self.sizes = set()
        self.anchors = defaultdict(list)
        if len(self.heading) > 2:
            for item in anchors:
                word = item['word']
                if word in self.heading and word.isalpha() and not _numeral(word):
                    self.anchors[tm.syllables(word)].append(word)
                    self.sizes.add(len(word))
        self.nouns = {c for c, n in Counter(self.heading).items() if n >= 2 and c not in TRIM and tm.HAN.fullmatch(c)}
        self.cues = defaultdict(list)
        self.english = []
        self.quantities = []
        for field, text in [('title', context['title']), ('account', context['account']),
                            *(('tags', t) for t in context['tags'][:12])]:
            if not text:
                continue
            text = text[:160]
            for match in CONNECTOR.finditer(text):
                code = match[2].lower()
                variants = tm.LETTERS.get(code, tm.DIGITS.get(code, ()))
                if variants:
                    self.connectors[match[1].lower()] = (match[0], variants, field)
            for match in MEASURE_NAME.finditer(text):
                self.measured.append((match[0], match[1], match[2], field))
            for key, word in _ngrams(text):
                if len(text) == 2:
                    continue
                self.words[key].append((word, field))
                self.near[tuple(tm._sounds_like(x) for x in key)].append((word, field, key))
                if len(key) >= 3:
                    for i, c in enumerate(word):
                        for variant in _variants(c):
                            if variant != key[i]:
                                self.variants[key[:i]+(variant,)+key[i+1:]].append((word, field))
                self.sizes.add(len(word))
            for match in tm.ENGLISH.finditer(text):
                word = match[0]
                if 2 <= len(word) <= 5 and word.isalpha():
                    self.commands.add(word.lower())
                if word.isupper() and 3 <= len(word) <= 5:
                    self.names[len(word)].append((word, field))
                if len(word) >= 4 and word.isalpha() and not word.islower():
                    self.english.append((tm._latin(word), word, field))
                    if len(word) >= 5:
                        self.latin_tails[word[1:].casefold()].append((word, field))
            if field == 'title':
                for first, second in re.findall(r'([\u4e00-\u9fff]{2})(?:和|与|、|还是|或者)([\u4e00-\u9fff]{2})', text):
                    if first != second and (first[0] == second[0] or first[-1] == second[-1]):
                        self.pairs.extend([(first, second), (second, first)])
                for match in CUES.finditer(text):
                    self.cues[match[0][:-2]].append((match[1], text[match.end():]))
                self.quantities = [p for p in tm.checkpoints(text) if p['kind'] == 'quantity']

    def _anchored(self, text, known):
        for word, partner in self.pairs:
            if partner not in text or word in text or word not in known or partner not in known:
                continue
            common = 0 if word[0] == partner[0] else 1
            target = tm.syllables(word)[common]
            for match in re.finditer(r'[\u4e00-\u9fff]'+word[1] if common == 0 else word[0]+r'[\u4e00-\u9fff]', text):
                raw = match[0]
                sound = tm.syllables(raw)[common]
                if raw != partner and len(sound) >= 3 and target[1:] == sound[1:]:
                    yield *match.span(), _entry(word, 'title'), '标题并列的两个词只复现一个，另一个近音', 66
        for match in tm.ENGLISH.finditer(text) if self.latin_tails else ():
            for word, field in self.latin_tails.get(match[0][1:].casefold(), ()):
                if match[0].casefold() != word.casefold() and word.casefold() not in text.casefold():
                    yield *match.span(), _entry(word, field), '英文名称与标题仅首字母不同', 67
        for match in tm.MIXED.finditer(text) if self.connectors else ():
            if anchor := self.connectors.get(match[1].casefold()):
                word, variants, field = anchor
                if tm.syllables(match[2][0])[0] in variants:
                    yield match.start(), match.start(2)+1, _entry(word, field), '型号后缀可能被识别成汉字', 76
        for word, digits, unit, field in self.measured:
            for number in re.finditer(re.escape(digits), text):
                tail = text[number.end():number.end()+len(unit)]
                if len(tail) != len(unit) or tail == unit or tail in known or not tm.HAN.fullmatch(tail):
                    continue
                if (sum(a != b for a, b in zip(tail, unit)) == 1
                        and tuple(map(tm._sounds_like, tm.syllables(tail))) == tuple(map(tm._sounds_like, tm.syllables(unit)))):
                    yield number.start(), number.end()+len(unit), _entry(word, field), '数值后单位与标题读音接近', 86

    def _phrases(self, text, known):
        for match in COMMAND.finditer(text) if self.commands and TERMINAL.search(text) else ():
            raw = match[1].lower()
            if raw in self.commands or not TERMINAL.search(text[max(0, match.start()-52):match.start()]):
                continue
            for word in sorted(self.commands):
                if len(word) == len(raw) and raw[0] == word[0] and sum(a != b for a, b in zip(word, raw)) == 1:
                    yield *match.span(), _entry(word+match[2], 'title'), '命令名与标题中的工具拼写相近', 76
        for match in DESCRIPTOR.finditer(text) if self.nouns else ():
            raw = match[1]
            if raw in known or raw[0] not in self.heading or raw[-1] in self.heading or raw[-1] in TRIM:
                continue
            for noun in sorted(self.nouns):
                if tm.syllables(noun) == tm.syllables(raw[-1]) and not NUMERIC.search(noun):
                    yield *match.span(1), _entry(raw[:-1]+noun, 'title'), '同一描述的末字与标题反复出现的名称同音', 58

    def _from_title(self, raw, sounds, text, known):
        for word in self.anchors.get(sounds, ()):
            if raw == word or raw in self.heading or _numeral(raw):
                continue
            differences = [(x, y) for x, y in zip(raw, word) if x != y]
            if any(x in TRIM or y in TRIM for x, y in differences):
                continue
            ambiguous = raw in known
            if ambiguous and word in text and re.search(r'不[是同]|区别|相反|对比|分别[是指]|同音|区分', text):
                continue
            entry = _entry(word, 'title')
            if ambiguous:
                entry['ambiguous'] = True
            yield entry, '标题原词和正文同音，两种写法都应结合语境核对', 79+min(len(word), 4)

    def _abbreviations(self, text):
        for match in tm.ENGLISH.finditer(text):
            raw = match[0]
            if not raw.isupper() or raw in self.heading:
                continue
            for word, field in self.names.get(len(raw), ()):
                if word in text:
                    continue
                distance = sum(a != b for a, b in zip(raw, word))
                swap = distance == 2 and sorted(raw) == sorted(word)
                if distance != 1 and not swap:
                    continue
                a, b = match.span()
                prefix = re.search(r'\d+(?:\.\d+)?[ \t]*$', text[max(0,a-18):a])
                if prefix and re.search(r'(?<!\d)' + re.escape(prefix[0].strip()) + r'[ \t]*'+re.escape(word)+r'(?![a-zA-Z])', self.heading):
                    a -= len(prefix[0])
                    word = prefix[0]+word
                yield a, b, _entry(word, field), '缩写中字母次序或拼写与本条资料不同', 80

    def suggest(self, text, known):
        yield from self._anchored(text, known)
        yield from self._phrases(text, known)
        if self.names:
            yield from self._abbreviations(text)
        for match in tm.HAN.finditer(text) if self.words or self.anchors or self.english else ():
            run = match[0]
            seq = tm.syllables(run)
            if len(seq) != len(run):
                continue
            loose = tuple(tm._sounds_like(x) for x in seq) if self.near else ()
            for i in range(len(seq)):
                a = match.start()+i
                for n in self.sizes:
                    if i+n > len(seq):
                        continue
                    raw = run[i:i+n]
                    for entry, reason, score in self._from_title(raw, seq[i:i+n], text, known):
                        yield a, a+n, entry, reason, score
                    if n == 2 and not _numeral(raw):
                        for word, field, sounds in self.near.get(loose[i:i+n], ()):
                            if (word not in known or seq[i:i+n] == sounds
                                    or sum(x == y for x, y in zip(raw, word)) != 1):
                                continue
                            if _object(text, a, a+n, word, self.heading) or word in text:
                                yield a, a+n, _entry(word, field), '动作涉及的词和标题名称近音', 72
                    if n >= 3 and raw not in known:
                        for word, field in self.variants.get(seq[i:i+n], ()):
                            same = sum(a == b for a, b in zip(raw, word))
                            if raw != word and same >= max(2, n-2) and not _numeral(raw) and not _boundary(raw, word, known):
                                yield a, a+n, _entry(word, field), '结合多音字读法与本条名称同音', 71+n
                        for word, field, sounds in self.near.get(loose[i:i+n], ()):
                            if (seq[i:i+n] != sounds and sum(a != b for a, b in zip(raw, word)) == 1
                                    and not _numeral(raw) and not _boundary(raw, word, known)):
                                yield a, a+n, _entry(word, field), '标题和正文有一处读音相近', 69+n
                    for word, field in self.words.get(seq[i:i+n], ()):
                        if raw == word or _numeral(raw) or _boundary(raw, word, known):
                            continue
                        if n == 2 and raw in known:
                            if (field == 'title' and raw not in self.heading and _object(text, a, a+n, word, self.heading)
                                    and not any(x in TRIM or y in TRIM for x, y in zip(raw, word) if x != y)):
                                yield a, a+n, _entry(word, field), '动作或量词后出现与标题同音的另一常用词', 60
                            continue
                        if (raw[-1] != word[-1] and len(run) > i+n and run[i+n-1:i+n+1] in known
                                and not (word in known and _object(text, a, a+n, word, self.heading))):
                            continue
                        if any(x != y and (x in TRIM or y in TRIM) for x, y in zip(raw, word)):
                            continue
                        if n == 2 and word not in known and not any(x == y for x, y in zip(raw, word)):
                            continue
                        yield a, a+n, _entry(word, field), '标题、账号或话题中存在同音写法', 72+n
                for latin, word, field in self.english:
                    if seq[i][0] != latin[0]:
                        continue
                    for n in range(2, min(len(latin), len(run)-i, 8)+1):
                        raw = run[i:i+n]
                        if raw in known or raw[0] in TRIM or raw[-1] in TRIM:
                            continue
                        sound = tm._transliteration(seq[i:i+n])
                        if latin == sound or (len(latin) >= 5 and tm._similar(sound, latin)):
                            quality = round(100 * SequenceMatcher(None, sound, latin, autojunk=False).ratio())
                            yield a, a+n, _entry(word, field), '中文读法与本条英文名称相近', quality-20
        for match in CUES.finditer(text) if self.cues else ():
            raw = match[1]
            for word, rest in self.cues.get(match[0][:-2], ()):
                if word == raw or not _echo(rest, text[match.end():match.end()+20]):
                    continue
                first, second = tm.syllables(raw), tm.syllables(word)
                if len(first) == len(second) == 2 and first[0] == second[0] and first[1][-1] == second[1][-1]:
                    yield *match.span(1), _entry(word, 'title'), '与标题中同一动作、上下文的用词近音', 62

    def conflict(self, point):
        text = point['text']
        if any(tm.normalized_amount(p['text']) == tm.normalized_amount(text) for p in self.quantities):
            return None
        amount, unit = measures.parts(text)
        for expected in self.quantities:
            word = expected['text']
            desired, other = measures.parts(word)
            if expected.get('label') and expected['label'] == point.get('label'):
                return word, '标题和正文的同名参数不同'
            if not unit or not other:
                continue
            scale = measures.UNITS[unit]
            expected_scale = measures.UNITS[other]
            if scale != expected_scale and amount == desired and {scale[0], expected_scale[0]}.isdisjoint({'cny', 'usd'}):
                candidate = word
                if re.fullmatch(r'[零〇一二两三四五六七八九十百千万亿点]+', text.removesuffix(unit)) and other.isascii():
                    spoken = next((name for name, key in measures.UNITS.items() if key == expected_scale and not name.isascii()), None)
                    if spoken:
                        candidate = text.removesuffix(unit) + spoken
                elif text.endswith(unit) and not other.isascii():
                    candidate = text.removesuffix(unit) + other
                return candidate, '数值相同，标题和正文的单位不同'
            if scale == expected_scale and scale[0] == 'cny' and not point.get('label'):
                if ((len(amount) >= 2 and sorted(amount) == sorted(desired))
                        or (len(text) >= 3 and sorted(text) == sorted(word))):
                    return word, '金额与标题的数字次序不同'
        return None
