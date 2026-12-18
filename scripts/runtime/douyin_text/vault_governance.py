"""Governance recommendations and deterministic in-memory edits for reviewed plans."""
from collections import defaultdict
import posixpath
import re
from urllib.parse import quote


def _link(owner, target):
    relative = posixpath.relpath(target, posixpath.dirname(owner) or '.')
    label = posixpath.splitext(posixpath.basename(target))[0].replace('[', '【').replace(']', '】')
    return f'[{label}]({quote(relative)})'


def _owner(target, choices):
    candidates = [name for name in choices if target.startswith(posixpath.dirname(name) + '/')]
    if not candidates:
        return None
    depth = max(name.count('/') for name in candidates)
    closest = [name for name in candidates if name.count('/') == depth]
    return closest[0] if len(closest) == 1 else None


def _routes(owner, graph, states):
    # Use an existing handbook and its linked topic index to limit suggestions to the same subject.
    linked = graph[owner]
    manuals = {n for n in linked if n.startswith(posixpath.dirname(owner) + '/')
               and re.search('操作手册|操作指南|使用手册', posixpath.basename(n))}
    choices = set()
    for manual in manuals:
        for target in graph[manual]:
            if re.search('入门|新手|新号|起步|初级|快速开始', posixpath.basename(target)):
                choices.add((target, '入门场景'))
        for index in linked:
            if states[index]['role'] == 'navigation' and manual in graph[index]:
                for target in graph[index]:
                    if re.search('标准|决策|判定条件|验收条件', posixpath.basename(target)):
                        choices.add((target, '判断条件与数据标准'))
        for index, edges in graph.items():
            if states[index]['role'] == 'navigation' and manual in edges:
                originals = [n for n in edges if states[n]['role'] == 'original']
                if len(originals) == 1:
                    choices.add((originals[0], '核对原话与来源'))
    return sorted((target, reason) for target, reason in choices if target not in linked)


def plan(report, pages, graph, start, hashes, reachable):
    nav, states = report['navigation'], report['states']
    edits, review = defaultdict(list), []
    projected = {name: edges.copy() for name, edges in graph.items()}
    if nav['status'] == 'checked':
        if not nav['usage_rules']:
            edits[nav['file']].append(dict(reason='未识别资料使用规则标题', position='在总标题后插入',
                suggestion='## 资料使用规则\n\n查做法先核对方法和近期实践，查原话回到原件。个人经历以本人记录为准。'
                           '有分歧时对照日期、来源、适用条件和验证结果，保留双方待核实。历史导航和旧路径仅供追溯。'))
        reached = reachable(graph, start)
        available = {n for n in reached if states[n]['role'] == 'navigation'}
        for target in nav['unreachable']:
            owner = _owner(target, available & start) or _owner(target, available)
            if not owner:
                review.append(dict(file=target, reason='没有唯一的同目录上级入口，人工选择分类'))
                continue
            suggestion = _link(owner, target)
            if re.search('画像|项目背景|角色说明', target):
                suggestion += '　判断项目定位与合作方向时先核对角色和业务背景。'
            edits[owner].append(dict(reason='从当前导航经授权页面无法到达', position='在对应分类增加直接入口',
                                     target=target, suggestion=suggestion))
            projected[owner].add(target)
    for item in report['devices']:
        if item['status'] == 'active_reference':
            edits[item['file']].append(dict(line=item['line'], reason='将设备路径用作当前清单，未核实可用性',
                position='保留原路径并核实后改写该行',
                suggestion='这里记录管理方法。原设备路径保留供追溯，当前台账位置待核实。查询数量或状态先核对现行台账，无法访问时说明缺口。'))
    for pair in report['similarity']['candidates']:
        if pair['relation'] != 'similar':
            continue
        left, right = pair['files']
        owners = [n for n, links in graph.items() if states[n]['role'] == 'navigation' and {left, right} <= links]
        if len(owners) != 1:
            review.append(dict(files=pair['files'], reason='核对来源和版本，保留两份原件'))
            continue
        owner = owners[0]
        if not re.search('(?:来源|版本|重合|相似).{0,25}(?:待核实|待确认|未确认|保留各自)', pages[owner]):
            edits[owner].append(dict(reason='两份资料高度相似，无法推断原稿' + ('，附件引用不同' if pair['different_attachments'] else ''),
                files=[left, right], position='在两条现有链接下方说明',
                suggestion='《{}》与《{}》正文有重合，来源及版本关系待核实，保留各自出处和附件。'.format(
                    *[posixpath.splitext(posixpath.basename(n))[0] for n in pair['files']])))
    for owner in sorted(start):
        if states[owner]['role'] != 'navigation':
            continue
        for target, reason in _routes(owner, graph, states):
            edits[owner].append(dict(reason='现有手册关联资料缺少场景直达入口', position='在手册所在主题下补充，先核对日期和适用条件',
                                     target=target, suggestion=_link(owner, target) + '　' + reason))
            projected[owner].add(target)
    for signal in report['broken'] + report['ambiguous']:
        review.append(dict(**signal, reason='核实目标位置或恢复原件，不能猜测替代地址'))
    for group in report['duplicates']:
        review.append(dict(files=group, reason='正文指纹相同，先核对文档身份和权限，保留双方'))
    for name in report['scope']['missing_from_index']:
        review.append(dict(file=name, reason='符合配置但未入索引，核实后单独刷新'))
    for item in report['conflicts']:
        review.append(dict(evidence=item['evidence'], reason=item['action']))
    for name, state in states.items():
        if state['applicability'] in {'日期待核实', '已过标注期限', '存在争议'}:
            review.append(dict(file=name, reason=state['applicability'] + '，保留原文，核对依据和适用条件'))
    for name in report['review_categories']:
        review.append(dict(file=name, reason='标题角色与目录用途可能不一致，先核对归属，不移动文件'))
    files = [dict(file=name, sha256=hashes.get(name, nav.get('sha256')), changes=changes,
                  priority='high' if name == nav.get('file') or any('line' in v for v in changes) else 'normal',
                  impact='仅建议局部改正文。若已同步，可能传播至其他设备，需先核对原页身份、权限与独立修改。')
             for name, changes in sorted(edits.items())]
    return dict(files=files, review=review, requires_confirmation=True, applied=False,
                projected_reachable=len(reachable(projected, start)) if nav['status'] == 'checked' else None,
                preserve=dict(drafts=report['draft_count'], historical_references=len(report['historical_links']),
                              guidance='草稿保持原标记。历史引用保留供追溯，查当前情况从现行入口进入。'),
                constraints='仅预览。不得移动、删除、合并、改附件或扩大权限。另行授权后先备份并复核版本和指纹。',
                sync='未连接云端或其他设备，未验证远端状态。')


def select(report, only, relations):
    """An explicit relationship request never includes unrelated automatic repairs."""
    from .vault_audit import RELATIONS

    if not relations:
        files = report['preview']['files']
        if only and set(only) - {item['file'] for item in files}:
            raise ValueError('所选文件不在当前治理预览内，请重新核对。')
        return {item['file']: item['changes'] for item in files if not only or item['file'] in only}
    seen = {(r['signal'], r['file'], r['target']) for r in report['relations'] if r['explicit']}
    changes = defaultdict(list)
    for kind, owner, target in relations:
        if kind not in RELATIONS:
            raise ValueError('关系类型必须是' + '、'.join(RELATIONS))
        if owner == target or owner not in report['states'] or target not in report['states']:
            raise ValueError('关联必须指向两篇不同且当前可见的索引正文。')
        key = (kind, owner, target)
        if key not in seen:
            changes[owner].append(dict(relation=kind, target=target, suggestion=kind + '：' + _link(owner, target)))
            seen.add(key)
    return changes


def patches(name, raw, changes, navigation):
    """Resolve suggestions to line positions without including the original text in the plan."""
    from .vault_audit import _links, _lines

    body = raw.decode('utf-8-sig')
    lines = body.split('\n')
    links = {target: line for line, target, _ in _links(name, body, {})}
    result = []
    for change in changes:
        position = len(lines) - int(not lines[-1])
        text = change['suggestion']
        operation = 'insert'
        if name == navigation and not change.get('relation'):
            position = next((number for number, line in _lines(body) if line.startswith('# ')), None)
            if position is None:
                raise ValueError('总导航缺少可定位的一级标题，请人工复核。')
        elif 'line' in change:
            position = change['line']
            operation = 'historical'
        elif 'files' in change:
            position = max((links.get(n, 0) for n in change['files']), default=0) or position
        elif change.get('target') and not change.get('relation'):
            folder = posixpath.dirname(change['target'])
            nearby = [number for target, number in links.items() if target and posixpath.dirname(target) == folder]
            if nearby:
                position = max(nearby)
        patch = dict(operation=operation, line=position, text=text)
        if operation == 'historical':
            patch['prefix'] = '历史引用（原设备路径待核实）：'
        if change.get('target'):
            patch['target'] = change['target']
        if patch not in result:
            result.append(patch)
    return result


def render(raw, edits):
    """Keep the original bytes, BOM and line endings outside the selected insertions."""
    newline = b'\r\n' if b'\r\n' in raw else b'\n'
    rows = raw.split(b'\n')
    groups = defaultdict(list)
    for item in edits:
        offset = item['line']
        if not 1 <= offset <= len(rows):
            raise ValueError('无法定位待修改行，请重新预览。')
        groups[offset].append(item)
    for offset, items in groups.items():
        original = rows[offset - 1]
        suffix = b'\r' if original.endswith(b'\r') else b''
        line = original.removesuffix(b'\r')
        for item in items:
            text = item['text']
            if item['operation'] == 'historical':
                prefix = re.match(rb'^(?:\xef\xbb\xbf)?(?:[ \t]*>[ \t]*)?', line)[0]
                line = prefix + item['prefix'].encode() + line[len(prefix):]
            line += newline * 2 + text.replace('\n', newline.decode()).encode()
        rows[offset - 1] = line + suffix
    return b'\n'.join(rows)
