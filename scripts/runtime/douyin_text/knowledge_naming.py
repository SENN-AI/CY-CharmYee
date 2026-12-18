"""Name new knowledge pages from the supplied subject and topic, never from library paths."""
from __future__ import annotations

from pathlib import PureWindowsPath
import re
import unicodedata

from .common import safe_name


KINDS = ('auto', 'project', 'tool', 'sop', 'method', 'preserve')
_FIXED = re.compile(
    r'^(?:\d{4}[-.／年]\d{1,2}[-.／月]\d{1,2}|\d{8}(?!\d))'
    r'|(?:日记|日志|原文留底|原始记录|原稿|导航|索引|目录|总览)$|^index$', re.I)
_GENERIC = {'', '未命名', '未命名文档', '笔记', '学习笔记', '教程', '操作手册', '经验', '分析', '分析稿', '内容分析', '分析报告'}
_LABELS = (('项目', '主题', 'project'), ('工具', '用途', 'tool'),
           ('流程', '适用场景', 'sop'), ('问题', '解决方法', 'method'))
_PUNCTUATION = str.maketrans('\\/:*?"<>|[]#^', '＼／：＊？＂＜＞｜［］＃＾')


def _clean(value):
    if not isinstance(value, str):
        raise ValueError('知识页的标题、主题和用途应为文字。')
    text = ' '.join(unicodedata.normalize('NFC', value).split())
    if re.search(r'(?i)\w+://|^(?:[a-z]:[\\/]|[~/\\])|[\x00-\x1f]', text):
        raise ValueError('标题应使用可公开展示的文字，路径和链接请保留在来源中。')
    text = re.sub(r'(?i)\.md$', '', text)
    return re.sub(r'\s*：+\s*', '：', text.translate(_PUNCTUATION)).strip(' .：')


def page_title(title='', naming=None, *, project=''):
    fields = {} if naming is None else naming
    if not isinstance(fields, dict) or fields.keys() - {'kind', 'subject', 'topic'}:
        raise ValueError('naming 仅支持 kind、subject 和 topic。')
    kind = fields.get('kind', 'auto')
    if kind not in KINDS:
        raise ValueError('未知知识页命名类型。')
    original = _clean(title)
    if kind == 'preserve' or _FIXED.search(original):
        result = original
    else:
        subject = _clean(fields.get('subject', project))
        topic = _clean(fields.get('topic', '')) or original
        if topic in _GENERIC:
            raise ValueError('缺少具体主题，请先从材料中提取用途、场景或处理方法。')
        if kind == 'sop':
            subject = re.sub(r'(?i)(?<![a-z])SOP$', '', subject).rstrip()
            if not subject:
                raise ValueError('操作流程需要明确的业务主题和适用场景。')
        if subject and topic[:len(subject)].casefold() == subject.casefold():
            rest = topic[len(subject):]
            if kind != 'sop' and rest.startswith(' ') and '：' in rest:
                subject = ''  # A qualified heading already includes the project and a subtopic.
            elif not rest or not re.match(r'[a-zA-Z0-9]', rest) or not subject[-1].isascii():
                topic = rest.lstrip(' ：-—')
        if kind == 'sop':
            subject += ' SOP'
            topic = re.sub(r'(?i)^SOP(?=$|[ ：])', '', topic).lstrip(' ：')
            if not topic:
                raise ValueError('操作流程需要具体适用场景。')
        result = '：'.join(part for part in (subject, topic) if part)
    if not result:
        raise ValueError('缺少知识页标题，请从材料中提取主题和用途。')
    # Bound the Markdown filename on both UTF-8 and UTF-16 file systems.
    if len(result) > 60:
        result = result[:35].rstrip() + '…' + result[-24:].lstrip()
    name = safe_name(result, 60).rstrip(' .：')
    if PureWindowsPath(name + '.md').is_reserved():
        name = '材料-' + name
    return name


def _from_labels(body):
    # Only a leading, explicit pair is evidence. Never mine prose, links or code for a title.
    lines = body.lstrip().splitlines()[:2]
    if len(lines) != 2:
        return None
    first, second = [re.split(r'\s*[：:]\s*', line.strip(), maxsplit=1) for line in lines]
    for subject, topic, kind in _LABELS:
        if (len(first) == len(second) == 2 and (first[0], second[0]) == (subject, topic)
                and first[1] and second[1]):
            return {'kind': kind, 'subject': first[1], 'topic': second[1]}
    return None


def prepare_page(data, *, naming=None, project='', fallback=''):
    """Only edit the title of the new derived copy. Keep front matter and body byte-stable."""
    text = data.decode('utf-8')
    start = int(text.startswith('\ufeff'))
    if re.match(r'---[ \t]*\r?\n', text[start:]):
        end = re.compile(r'^(?:---|\.\.\.)[ \t]*(?:\r?\n|$)', re.M).search(text, start + 3)
        if not end:
            raise ValueError('知识页的 Markdown 元数据缺少结束标记。')
        start = end.end()
    heading = re.match(r'(?:[ \t]*\r?\n)*#[ \t]+([^\r\n]+)', text[start:])
    original = heading[1].strip() if heading else ''
    if original in _GENERIC and naming is None:
        if not project:
            naming = _from_labels(text[start + (heading.end() if heading else 0):])
        if fallback and not naming:
            original = fallback
    name = page_title(original or fallback, naming, project=project)
    if heading:
        text = text[:start + heading.start(1)] + name + text[start + heading.end(1):]
    else:
        newline = '\r\n' if '\r\n' in text else '\n'
        if start and text[start - 1] not in '\ufeff\n':
            raise ValueError('知识页缺少元数据以外的正文。')
        text = text[:start] + '# ' + name + newline * 2 + text[start:]
    return name, text.encode('utf-8')
