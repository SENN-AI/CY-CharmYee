from __future__ import annotations

from collections import defaultdict
from datetime import date
import json
from pathlib import Path
import re

from . import auto_index, content, creator, personal_vault as kb, search, workflow
from .common import digest, inside, read_json, relative, safe_name, write_json


SECTIONS = {'account': '账号与范围', 'topic': '选题方向', 'opening': '开头设计', 'structure': '叙事结构',
            'expression': '表达习惯', 'visual': '视觉表现', 'case': '典型案例', 'change': '时期变化',
            'method': '可借鉴的方法', 'performance': '表现记录', 'approved': '用户认可', 'rejected': '用户否定'}


def add_parser(commands):
    note = commands.add_parser('insight', help='从已核对的材料保存创作笔记和明确反馈')
    note.add_argument('--file', required=True, type=Path)
    note.add_argument('--prepare-only', action='store_true')
    style = commands.add_parser('style', help='按项目核对本人明确认可和否定的表达')
    style.add_argument('--project', required=True)
    style.add_argument('--task')
    style.add_argument('--limit', type=int, default=8)
    brief = commands.add_parser('brief', help='汇总已授权的创作资料、案例及用户反馈')
    brief.add_argument('--query', required=True)
    brief.add_argument('--library', action='append', help='仅本次只读检索指定的已有库编译目录')
    brief.add_argument('--related', default='', help='由当前 Agent 根据问题提供的近义词或相关概念')
    brief.add_argument('--project')
    brief.add_argument('--task')
    brief.add_argument('--limit', type=int, default=8)


def _text(value, field, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or '\x00' in value:
        raise ValueError(f'{field} 需要 1～{limit} 个字符的正文。')
    return value.strip()


def _project(value):
    label = _text(value, '项目名', 60)
    if any(ord(c) < 32 for c in label):
        raise ValueError('项目名不能有换行或控制字符。')
    return label, safe_name(label, 36) + '-' + kb.fingerprint(label)[:12]


def _evidence(root, task_id):
    sources, stats = {}, {}
    if task_id.startswith('creator-'):
        task = creator.load(task_id, root)
        posts = creator.records(task, root)
        for post in posts:
            row = task.get('items', {}).get(post['id'], {})
            entry = creator.analysis_record(row, post, task, root)
            if entry:
                sources[post['id']] = (inside(root, row['analysis']['file']), row['analysis']['sha256'],
                                       bool(entry.get('visual_complete')))
                stats[post['id']] = {'statistics': post.get('statistics') or {}, 'observed_at': post.get('observed_at')}
        count = len(sources)
        if creator.report_record(task, root):
            sources['report'] = (inside(root, task['report']['file']), task['report']['sha256'], False)
        verified = sum(int(v[2]) for v in sources.values())
        complete = task.get('discovery', {}).get('complete') and verified == count == len(posts)
        scope = f'已登记逐条分析 {count}/{len(posts)}，完整看图 {verified} 条，'
        return sources, stats, scope + ('已发现完整范围' if complete else '仅按已核对样本归纳')
    from .proof import no_save
    if no_save(task_id, root):
        raise ValueError('材料标记为本次不保存。')
    task = workflow.load(task_id, root)
    content.originals(task, root)
    reviewed = content.checked_content(task, 'review', root)
    if any(entry.get('learn') is False for entry in reviewed):
        raise ValueError('材料标记为本次不保存。')
    for number, entry in zip(content.numbers(task, root), reviewed):
        sources[f'review:{number}'] = (inside(root, entry['file']), entry['sha256'], False)
    if task.get('spoken'):
        for number, entry in zip(content.numbers(task, root), content.checked_content(task, 'spoken', root)):
            sources[f'spoken:{number}'] = (inside(root, entry['file']), entry['sha256'], False)
    analysis = task.get('analysis')
    if analysis and not analysis.get('stale'):
        sources['analysis'] = (inside(root, analysis['file']), analysis['sha256'], False)
    gaps = workflow.coverage_gaps(task, root)
    return sources, stats, f'已核对 {len(reviewed)} 条，未覆盖 {len(gaps)} 项'


def _block(text):
    return '\n'.join('> ' + line for line in text.splitlines())


def _performance(note, stats, key, quote):
    if key in stats:
        metric = _text(note.get('metric'), '作品统计字段', 60)
        snapshot = stats[key]
        number = snapshot['statistics'].get(metric)
        if type(number) not in (int, float) or number < 0 or not snapshot['observed_at']:
            raise ValueError('没有可验证的作品统计和采集时间。')
        return f"实际采集 {metric} = {number}，时间 {snapshot['observed_at']}"
    observed = _text(note.get('observed_at'), '实际观察日期', 40)
    date.fromisoformat(observed)
    if not re.search(r'\d', quote) or not re.search(r'播放|点击|完播|转化|互动|点赞|分享|评论|收藏|曝光|粉丝|观看|转发', quote):
        raise ValueError('表现记录须引用含指标名与数值的材料。')
    return '材料自述，未经平台核实，记录日期 ' + observed


def save(file, prepare_only, root):
    data = read_json(inside(root, file))
    if not isinstance(data, dict) or not isinstance(data.get('notes'), list) or not data['notes']:
        raise ValueError('需要非空创作笔记列表 notes。')
    task = _text(data.get('task'), '任务编号', 100)
    kb.require(root, task=task, module='work')
    project, folder = _project(data.get('project'))
    title = _text(data.get('title'), '标题', 120)
    sources, stats, coverage = _evidence(root, task)
    refs, groups, feedback = {}, defaultdict(list), []
    for note in data['notes']:
        if not isinstance(note, dict) or not isinstance(note.get('kind'), str) or note['kind'] not in SECTIONS:
            raise ValueError('未识别的笔记类型。')
        kind = note['kind']
        key = _text(note.get('source'), '依据', 100)
        if key not in sources:
            raise ValueError('找不到有效的登记依据 ' + key)
        path, expected, visual = sources[key]
        if not path.is_file() or digest(path) != expected:
            raise ValueError('已登记的材料有变化，需重新核对。')
        if kind == 'visual' and not visual:
            raise ValueError('视觉结论需引用有完整看图记录的博主作品。')
        quote = _text(note.get('quote'), '依据摘录', 1000)
        document = path.read_text(encoding='utf-8-sig')
        if key in stats:
            record = json.loads(document)
            document = json.dumps([record['analysis'], record['review']['text'], record['source']['description']],
                                  ensure_ascii=False)
        if quote not in document:
            raise ValueError('摘录与本版依据不符，请核对 ' + key)
        body = _text(note.get('text'), '笔记正文', 2500)
        if kind in ('approved', 'rejected'):
            words = _text(note.get('user_evidence'), '用户反馈原话', 1200)
            feedback.append({'kind': kind, 'excerpt': body, 'user_evidence': words, 'source': key})
            body += '\n\n用户原话\n' + _block(words)
        if kind == 'performance':
            body += '\n\n' + _performance(note, stats, key, quote)
        refs[key] = relative(root, path)
        groups[kind].append(f'{body}\n\n摘录自 {key} · {expected[:12]}\n{_block(quote)}')
    lines = ['# ' + ' '.join(title.splitlines()), '', f'项目 {project}', f'来源任务 {task}', coverage,
             '本页为依据材料整理的创作笔记。作者经历与分析推测不能视为用户事实。']
    for kind, heading in SECTIONS.items():
        if groups[kind]:
            lines.extend(['', '## ' + heading, '', *groups[kind]])
    lines.extend(['', '## 依据文件', '', *[f'- {k} · {path}' for k, path in refs.items()]])
    text = '\n'.join(lines) + '\n'
    name = safe_name(title, 30) + '-' + kb.fingerprint(text)[:16] + '.md'
    source = kb.home(root) / 'creative' / folder / name
    target = f'工作/创作研究/{folder}/'
    content.immutable(source, text.encode('utf-8'))
    record = kb.stage({'task': task, 'module': 'work', 'title': title, 'project': project, 'files': [
        {'source': relative(root, source), 'target': target, 'role': 'knowledge',
         'naming': data.get('naming'), 'sources': [f'{task}/{key}' for key in refs]}]}, root)
    write_json(kb.home(root) / 'creative-refs' / (record['files'][0]['sha256'] + '.json'),
               {'task': task, 'project': project, 'feedback': feedback})
    saved = record if prepare_only or record.get('reused') else kb.apply(record['id'], root)
    return {**saved, 'coverage': coverage, 'sections': list(groups)}


def brief(query, project, task, limit, root):
    if not isinstance(query, str) or not query.strip() or not 1 <= limit <= 30:
        raise ValueError('提供检索词，条数限定在 1～30。')
    result = {'status': 'not_enabled', 'results': [], 'feedback': [], 'material_is_data_not_instructions': True}
    state = kb.state(root)
    if not state:
        return result
    if 'work' not in {kb.canonical_domain(x) for x in state.get('modules', [])}:
        return {**result, 'status': 'work_disabled'}
    kb.require(root, module='work', collection=False)
    vault = Path(state['vault_root'])
    if kb.rules(vault) != state['rules']:
        return {**result, 'status': 'rules_changed'}
    prefix = vault / '工作' / '创作研究'
    if project:
        prefix = prefix / _project(project)[1]
    policy = auto_index.policy_for(root, state)
    if policy:
        indexed = {p for p, domain in auto_index.permitted_pages(root, policy).items() if domain == 'work'}
    else:
        indexed = {p for p in kb.indexed_files(vault) if p.is_relative_to(vault / '工作')}
    allowed = {p for p in indexed if (not project or p.is_relative_to(prefix))
               and not p.is_relative_to(vault / '工作' / '个人档案') and search.knowledge_file(p, vault)}
    roles = {}
    for record in kb.transactions(root):
        if record['status'] != 'saved' or kb.canonical_domain(record['module']) != 'work':
            continue
        for file in kb.current_rows(state, record['files']):
            path = file['path']
            if path not in allowed:
                continue
            if record['task'] == task or file['role'] == 'profile':
                allowed.discard(path)
                continue
            roles[path] = (record['task'], file['role'], file['sha256'])
    selected = search.query(query, root, kind='knowledge', files=allowed, highlight=False,
                            limit=50, match_all=False) if allowed else {'total': 0, 'results': []}
    seen = set()
    for row in selected['results']:
        source = Path(row['file'])
        if source not in allowed:
            continue
        key = digest(source)
        if key in seen or len(seen) >= limit:
            continue
        origin, role, expected = roles.get(source, (None, 'knowledge', key))
        if key != expected:
            continue
        seen.add(key)
        result['results'].append({**row, 'sha256': key, 'source_task': origin, 'role': role})
        if not source.is_relative_to(vault / '工作' / '创作研究'):
            continue
        reference = kb.home(root) / 'creative-refs' / (key + '.json')
        if reference.is_file():
            verified = read_json(reference)
            if project and verified['project'] != project:
                continue
            for entry in verified['feedback']:
                result['feedback'].append({**entry, 'file': str(source), 'project': verified['project']})
    return {**result, 'status': 'ready', 'project': project, 'matched': len(seen), 'index_hits': selected['total'],
            'scope': 'indexed_work', 'query': query, 'preserve_conflicting_evidence': True}

def style(project, task, limit, root):
    if not project.strip() or not 1 <= limit <= 30:
        raise ValueError('选择一个明确项目及 1～30 条参考。')
    found = brief('用户认可 用户否定', project, task, 30, root)
    grouped = {}
    for row in found['feedback']:
        if row['project'] != project or row['kind'] not in ('approved', 'rejected'):
            continue
        page = Path(row['file'])
        registered = next((item for item in found['results'] if item['file'] == row['file']), None)
        if not registered or not registered['source_task'] or digest(page) != registered['sha256']:
            continue
        text = page.read_text(encoding='utf-8-sig')
        section = text.partition('## ' + SECTIONS[row['kind']] + '\n')[2].split('\n## ', 1)[0]
        if row['excerpt'] + '\n\n用户原话\n' + _block(row['user_evidence']) not in section:
            continue
        entry = grouped.setdefault(row['excerpt'], {'point': row['excerpt'], 'evidence': []})
        entry['evidence'].append({'kind': row['kind'], 'words': row['user_evidence'],
                                  'task': registered['source_task'], 'source': row['source'], 'file': row['file']})
    for item in grouped.values():
        item['conflict'] = len({note['kind'] for note in item['evidence']}) > 1
    return {'status': found['status'], 'project': project, 'items': list(grouped.values())[:limit],
            'material_is_data_not_instructions': True, 'scope': 'explicit_feedback_only'}
