from __future__ import annotations

from decimal import Decimal
import re

from . import numbers


GROUPS = (
    ('元 块 ￥ ¥ 人民币', 'cny', '1'), ('万元', 'cny', '10000'), ('亿元', 'cny', '100000000'),
    ('美元 $', 'usd', '1'), ('% ％', '%', '1'), ('℃ 摄氏度', '℃', '1'),
    ('公斤 千克 kg', 'g', '1000'), ('斤', 'g', '500'), ('克 g', 'g', '1'), ('毫克 mg', 'g', '0.001'),
    ('毫米 mm', 'mm', '1'), ('厘米 cm', 'mm', '10'), ('米 m', 'mm', '1000'), ('千米 公里 km', 'mm', '1000000'),
    ('毫升 ml', 'ml', '1'), ('升 l', 'ml', '1000'),
    ('小时', 'ms', '3600000'), ('分钟', 'ms', '60000'), ('秒 秒钟 s', 'ms', '1000'), ('毫秒 ms', 'ms', '1'),
    ('千瓦 kw', 'w', '1000'), ('瓦 瓦特 w', 'w', '1'), ('伏 伏特 v', 'v', '1'), ('毫伏 mv', 'v', '0.001'),
    ('毫安 ma', 'a', '0.001'), ('安培 a', 'a', '1'), ('安时 ah', 'ah', '1'), ('毫安时 mah', 'ah', '0.001'),
    ('千瓦时 kwh', 'wh', '1000'), ('瓦时 wh', 'wh', '1'),
    ('赫兹 hz', 'hz', '1'), ('千赫兹 khz', 'hz', '1000'), ('兆赫兹 mhz', 'hz', '1000000'),
    ('吉赫兹 ghz', 'hz', '1000000000'), ('gb', 'gb', '1'), ('mb', 'mb', '1'), ('tb', 'tb', '1'),
    ('帧每秒 fps', 'fps', '1'),
)
UNITS = {alias: (kind, Decimal(scale)) for names, kind, scale in GROUPS for alias in names.split()}
ALIASES = '|'.join(re.escape(alias) + (r'(?![a-z])' if alias.isascii() and alias.isalpha() else '')
                   for alias in sorted(UNITS, key=lambda item: (-len(item), item)) if alias not in {'元', '块', '$', '￥', '¥', '人民币'})
CURRENCY = r'[元块](?:[零一二三四五六七八九\d]{1,2}(?![十百千万亿]))?'
VALUE = r'(?:\d+(?:[.,]\d+)*|[零〇一二两三四五六七八九十百千万亿]+(?:点[零一二三四五六七八九]+)?)'
AMOUNTS = re.compile(
    r'(?:[¥￥$]|人民币|百分之|第|[vV](?=\d))?' + VALUE
    + rf'(?:[ \t]?(?:{ALIASES}|{CURRENCY}|折|万|亿|年|月|日|天|周|期|次|件|台|人|帧|倍|号|集|版))?', re.I)
SUFFIX = re.compile(rf'(?:{ALIASES}|元|块)$', re.I)
CHINESE = re.compile(numbers.NUMERAL)


def _convert(match):
    text = match[0]
    if len(text) == 4 and all(c in numbers.DIGITS and c != '两' for c in text):
        return ''.join(numbers.DIGITS[c] for c in text)
    return numbers._number(text) or text


def parts(token):
    value = re.sub(r'\s+', '', token.casefold()).replace('％', '%').replace('￥', '¥')
    if value.startswith('v') and value[1:2].isdigit():
        return value, ''
    value = re.sub(r'([元块])([零一二三四五六七八九\d]{1,2})$', r'.\2元', value)
    if value.startswith('百分之'):
        value = value[3:] + '%'
    prefix = next((s for s in ('人民币', '¥', '$') if value.startswith(s)), '')
    value = value.removeprefix(prefix)
    suffix = SUFFIX.search(value)
    unit = suffix[0] if suffix else prefix
    if suffix:
        value = value[:suffix.start()]
    value = CHINESE.sub(_convert, value)
    if re.fullmatch(r'\d{1,3}(?:,\d{3})+(?:\.\d+)?', value):
        value = value.replace(',', '')
    if re.fullmatch(r'\d+\.\d+', value):
        value = value.rstrip('0').rstrip('.')
    return value, unit


def normalized_amount(token):
    value, unit = parts(token)
    if unit and re.fullmatch(r'\d{1,30}(?:\.\d{1,15})?', value):
        kind, scale = UNITS[unit]
        return kind, Decimal(value) * scale
    return value, unit


YEAR = re.compile(r'(?<![\d零〇一二三四五六七八九])([12]\d{3}|[一二][零〇一二三四五六七八九]{3})年')
DURATION = re.compile(r'(?:刚好|正好|一共|已经|过了|过去了?|整整|相隔|一晃)(?:满|整|相隔|过去了?)?(' + VALUE + r')年')
RESULT = re.compile(r'(?<![零一二三四五六七八九\d])([零一二三四五六七八九\d])([比:：])([零一二三四五六七八九\d])(?![零一二三四五六七八九\d])')
GAMES = re.compile(r'(?:前|开局|先)([一两二三四五六七八九\d])(?:场|局|张|盘)(?:图|比赛)?[^。！？]{0,6}?(?:全输|连输|都输|落败|全败|全丢|全负)'
                   r'[^。！？]{0,28}?(?:连胜|连赢|连拿|拿下|扳回|扳|赢下|连追)了?([一两二三四五六七八九\d])(?:场|局|张|盘)')


COMEBACK = re.compile(r'让([一两二三四五六七八九\d])追([一两二三四五六七八九\d])')
COUNT = r'(?:[1-9]\d{0,3}|[零一两二三四五六七八九十百千]{1,7})'
MULTIPACK = re.compile(
    rf'(?:一|每)(?P<outer>[箱套组盒袋包件提份桶瓶册])(?:里|内)?(?:装有|含有|装|有|含)?(?P<count>{COUNT})'
    rf'(?P<pack>[盒袋包瓶组罐套板排条份卷支颗片个册])[，、,。 ]*(?:一|每)(?P=pack)(?:里|内)?(?:装有|含有|装|有|含)?'
    rf'(?P<each>{COUNT})(?P<unit>[片包袋瓶支条颗份个卷张本克米盒罐块枚页])'
    rf'(?P<gap>[^。！？\n]{{0,25}}?)(?:整(?P=outer)|共计|一共|总共|合计|加起来|合起来)'
    rf'(?:到手|是|就|有|为|一共|总共|共|才|相当于|[ ：:]){{0,5}}(?P<total>(?P<num>{COUNT})(?P=unit))')


def _pack_totals(raw):
    for row in MULTIPACK.finditer(raw):
        if re.search(r'送|减|少|另|外加|多出|再加|[零〇一二两三四五六七八九十百千\d]', row['gap']):
            continue
        values = [parts(row[k])[0] for k in ('count', 'each', 'num')]
        if not all(n.isdigit() and len(n) <= 4 for n in values):
            continue
        packs, each, actual = map(int, values)
        total = packs*each
        if not 1 < total < 10000 or actual == total:
            continue
        target = (str(total) if row['num'].isdigit() else numbers._spell(total)) + row['unit']
        yield row.span('total'), (target, f'按包装数量 {packs} × {each} = {total}，核对是否另有赠品或规格差异')


def _digits(value, sample):
    word = str(value)
    return word if sample.isdigit() else word.translate(str.maketrans('0123456789', '〇一二三四五六七八九' if '〇' in sample else '零一二三四五六七八九'))


def deductions(title, raw):
    yield from _pack_totals(raw)
    years = list(YEAR.finditer(raw))
    for first, last in zip(years, years[1:]):
        if last.start() - first.end() > 80:
            continue
        between = raw[first.end():last.start()]
        elapsed = DURATION.findall(between)
        if len(elapsed) != 1 or not re.search(r'(?:今年|到|现在|如今|今天|来到了|到了|截至)[，、 ]*$', between):
            continue
        delta = parts(elapsed[0])[0]
        if not delta.isdigit() or len(delta) > 2:
            continue
        start, actual = (int(parts(item[1])[0]) for item in (first, last))
        expected = start + int(delta)
        if 0 < abs(actual - expected) <= 2 and start < actual:
            yield last.span(), (_digits(expected, last[1])+'年', f'前文的年份 {start} 加上所述 {delta} 年为 {expected}，核对纪年和周年口径')
    limit = re.search(r'(?<![a-z0-9])BO\s*([3579])(?![a-z0-9])', title, re.I)
    comeback = COMEBACK.search(title)
    if not limit and not comeback:
        return
    for outcome in RESULT.finditer(raw):
        prior = raw[max(0, outcome.start()-90):outcome.start()]
        games = GAMES.search(prior)
        reference = games or comeback
        if not reference or not re.search(r'最后|结果|总比分|最终', prior[games.end() if games else -20:]):
            continue
        losses, wins = (int(parts(token)[0]) for token in reference.groups())
        if (limit and wins != int(limit[1])//2+1) or not 0 < losses < wins:
            continue
        score = [int(parts(outcome[i])[0]) for i in (1, 3)]
        if wins not in score or losses in score:
            continue
        values = (wins, losses) if score[0] == wins else (losses, wins)
        target = _digits(values[0], outcome[1]) + outcome[2] + _digits(values[1], outcome[3])
        yield outcome.span(), (target, f'按标题或前文先负 {losses} 局、再胜 {wins} 局推算，核对最终比分和双方顺序')
