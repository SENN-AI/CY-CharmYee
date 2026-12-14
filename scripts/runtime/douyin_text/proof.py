from __future__ import annotations

import hashlib
import json
from pathlib import Path
import uuid

from . import background, content, focus, personal_vault, processes, projects, quick, review, suspects, workflow
from .common import ROOT, artifact_lock, digest, inside, now, relative, write_json


def add_parser(commands):
    prepare_cli = commands.add_parser('prepare', help='单条出稿或复用任务，生成核对材料及可编辑校对单')
    prepare_cli.add_argument('--astra', action='store_true', help='先独立通读，再交叉核查')
    prepare_cli.add_argument('value', nargs='?')
    prepare_cli.add_argument('--task', help='只用已有任务，不重新识别')
    prepare_cli.add_argument('--text', nargs='+', type=Path, help='明确为纯文稿，即使内容全是链接也只导入文字')
    prepare_cli.add_argument('--project')
    prepare_cli.add_argument('--query', help='使用已开启的工作知识库查找相关创作证据')
    prepare_cli.add_argument('--mode', choices=('auto', *focus.MODES), default='auto')
    prepare_cli.add_argument('--max-frames', type=int)
    prepare_cli.add_argument('--evidence', default='')
    for flag in ('images', 'audio', 'cached-only', 'revise', 'no-save'):
        prepare_cli.add_argument('--' + flag, action='store_true')
    finish_cli = commands.add_parser('finish', help='核对校对单、登记检查记录、学习及交付')
    finish_cli.add_argument('task')
    finish_cli.add_argument('--file', required=True, type=Path)
    finish_cli.add_argument('--collect', choices=('work', 'life', 'learning'))


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def binding(task, root):
    stems = []
    for item in task['results']:
        stems.append({'id': item['id'], **{key: digest(inside(root, item[key])) for key in ('text', 'markdown', 'result')}})
    return fingerprint([task['purpose'], stems, content.numbers(task, root), workflow.coverage_gaps(task, root)])


def knowledge(root, task_id):
    try:
        status = personal_vault.status(root)
        if status['status'] == 'not_enabled':
            return {'status': 'not_enabled', 'save_this_task': False}
        skipped = task_id in personal_vault.state(root)['temporary_tasks']
        allowed = not skipped and not status['rules_changed']
        return {'status': status['status'], 'modules': status['modules'], 'rules_changed': status['rules_changed'],
                'paused': status['collection_paused'], 'skipped': skipped,
                'save_this_task': bool(allowed and status['modules'] and not status['collection_paused'])}
    except (OSError, KeyError, RuntimeError, ValueError, TypeError) as exc:
        return {'status': 'unavailable', 'save_this_task': False, 'error': str(exc)}


def no_save(task_id, root):
    return (workflow.task_path(task_id, root).parent / 'checks' / 'no-learning.json').is_file()


def _exclude(task_id, root, status):
    marker = workflow.task_path(task_id, root).parent / 'checks' / 'no-learning.json'
    if not marker.is_file():
        write_json(marker, {'id': task_id, 'created': now()})
    pending = None
    if status['status'] == 'enabled' and not status.get('skipped'):
        try:
            with artifact_lock(personal_vault.home(root) / 'control', wait_timeout=2):
                personal_vault.configure(root, skip_task=task_id)
        except (OSError, ValueError, RuntimeError, KeyError) as exc:
            pending = str(exc)
    return {**status, 'save_this_task': False, 'skipped': True, 'sync_error': pending}


def _start(args, root):
    if sum(bool(value) for value in (args.task, args.text, args.value)) != 1:
        raise ValueError('请给一条输入、--text 文稿，或 --task 已有任务。')
    if (args.cached_only or args.revise) and not args.task:
        raise ValueError('仅用缓存或修订旧稿时请指定 --task，不发起识别。')
    if args.max_frames is not None and not 1 <= args.max_frames <= 1200:
        raise ValueError('帧数上限须在 1～1200 之间。')
    if args.project and args.project not in projects.load(root):
        raise ValueError('没有这个项目词库，请先检查 lexicon projects。')
    if args.task:
        task = workflow.load(args.task, root)
        return {**quick.summary(task), 'reused': True}
    if args.text:
        planned = content.plan_text(args.text, root)
        workflow.confirm(planned['id'], 'transcribe', args.evidence or '处理已有文稿', root=root)
        return quick.summary(workflow.run(planned['id'], root))
    return quick.run([args.value], args.evidence, root)


def previous_review(task, root):
    states = content.inspect_content(task, 'review', root)
    expected = [{'id': e['id'], 'sha256': e['sha256']} for e in task.get('review', {}).get('files', [])]
    for delivery in [task.get('delivery') or {}, *reversed(task.get('delivery_history', []))]:
        if delivery.get('kind') != 'review' or delivery.get('source_basis') != expected:
            continue
        path = inside(root, delivery['file'])
        if not path.is_file():
            continue
        current = digest(path)
        if current != delivery['sha256']:
            return states, None, {'file': delivery['file'], 'sha256': current, 'registered': delivery['sha256']}
        if (all(e['state'] == 'valid' for e in states) and delivery.get('numbers') == content.numbers(task, root)
                and delivery.get('gaps') == workflow.coverage_gaps(task, root)):
            return states, delivery, None
    return states, None, None


def prepare(args, root=ROOT):
    started = _start(args, root)
    task_id = started.get('id')
    if not task_id or started['status'] == 'needs_scope':
        return started
    kb = knowledge(root, task_id)
    protected = args.no_save or no_save(task_id, root)
    if protected:
        kb = _exclude(task_id, root, kb)
    disabled = protected or kb.get('skipped', False)
    if started['status'] in {'needs_listening', 'running', 'waiting_model', 'cancelled', 'interrupted',
                             'transcribing_in_background', 'failed', 'needs_intent'}:
        return {**started, 'knowledge': kb}
    with background.task_lock(task_id, root):
        if processes.alive(background.record(task_id, root)) and background.record(task_id, root).get('background'):
            raise ValueError('后台识别未完成，先查看 status。')
        task = workflow.load(task_id, root)
        if not task.get('results'):
            raise ValueError('没有可校对的正文，查看原任务失败记录。')
        if task.get('publication') or task.get('status') in {'publishing', 'published', 'publication_unknown'}:
            raise ValueError('已有发布记录，请按续办规则保留原事务。')
        originals = content.originals(task, root)
        states, valid_delivery, edited_delivery = previous_review(task, root)
        if task.get('review') and not args.revise:
            notice = ('这份任务已有核验过的校对交付。' if valid_delivery else
                      '已有登记记录，请先核对工作稿、快照和交付文件。')
            return {'id': task_id, 'status': 'review_exists', 'delivery': valid_delivery,
                    'working_content': states, 'edited_delivery': edited_delivery, 'knowledge': kb,
                    'no_save': disabled, 'tell_user': notice + '修订请用 --revise 另存。'}
        brief = None
        if args.query and not getattr(args, 'astra', False):
            from . import creative
            try:
                brief = creative.brief(args.query, args.project, task_id, 8, root)
            except (OSError, ValueError, RuntimeError, KeyError) as exc:
                brief = {'status': 'unavailable', 'error': str(exc)}
        prior = {row['id']: row for row in states}
        folder = workflow.task_path(task_id, root).parent / 'checks' / ('proof-' + uuid.uuid4().hex[:16])
        folder.mkdir(parents=True)
        titles = []
        vocabulary = None
        cached_only = args.cached_only or bool(task.get('offline'))
        plans, items, edits = {}, [], []
        numbers = content.numbers(task, root)
        for n, (item, result) in enumerate(zip(task['results'], originals), 1):
            ident = item['id']
            state = prior[ident]
            previous = None
            if state['state'] != 'not_registered':
                path = inside(root, state['file'])
                if not path.is_file() or state['state'] == 'unavailable':
                    raise ValueError('旧工作稿缺失或不可用，先核对原稿、版本快照和手改文件。')
                previous = {'file': state['file'], 'sha256': digest(path), 'state': state['state'],
                            'snapshot_file': state.get('snapshot_file'), 'registered': state.get('sha256')}
            raw = inside(root, item['text'])
            draft = folder / f'{n:04d}.txt'
            content.immutable(draft, (inside(root, previous['file']) if previous else raw).read_bytes())
            report = None
            if not args.project:
                try:
                    report = suspects.cached_report(inside(root, item['result']), root)
                except (ValueError, OSError, TypeError, KeyError, RuntimeError, AttributeError):
                    report = None
            reused_hints = bool(report)
            if report is None:
                vocabulary = vocabulary or suspects.Vocabulary(root, cached_only=cached_only)
                report = suspects.analyze(result, result['source'], vocabulary, project=args.project)
            plans[ident] = focus.plan(report, args.mode, args.max_frames)
            notes = folder / f'{n:04d}-suspects.md'
            content.immutable(notes, suspects.render(report).encode('utf-8'))
            write_json(notes.with_suffix('.json'), report)
            titles.append(report['context']['title'])
            project = report['project']
            items.append({'id': ident, 'number': numbers[n-1], 'source': item['text'], 'draft': relative(root, draft),
                'suspects': relative(root, notes), 'suspects_sha256': digest(notes), 'hint_count': report['total'],
                'report_sha256': digest(notes.with_suffix('.json')),
                'priorities': {p: sum(r['priority'] == p for r in report['items']) for p in ('high', 'medium', 'low')},
                'checkpoints': len(report['checkpoints']), 'project': project, 'prior': previous,
                'mode': plans[ident]['mode'], 'frame_limit': plans[ident]['maximum'],
                'notices': report['notices'], 'reused_hints': reused_hints})
            edits.append({'id': ident, 'checked': False, 'basis': '', 'unresolved': [],
                          'frames': [], 'listened': [], 'overview': False})
        media = review.prepare(task_id, root, images=args.images, audio=args.audio,
                               cached_only=cached_only, plans=plans)
        for entry, materials in zip(items, media['items']):
            entry['gaps'] = materials['gaps']
            entry['overview'] = (materials.get('overview') or {}).get('file')
            entry['clips'] = [c['file'] for c in materials.get('target_audio', {}).get('clips', [])]
        basis = {'task': task_id, 'created': now(), 'binding': binding(task, root), 'prior': fingerprint(task.get('review')),
                 'items': items, 'media': media['manifest'], 'media_sha256': digest(inside(root, media['manifest'])),
                 'no_save': disabled, 'edited_delivery': edited_delivery, 'cached_only': cached_only, 'gaps': workflow.coverage_gaps(task, root)}
        if getattr(args, 'astra', False):
            from . import astra
            basis.update(protocol=astra.PROTOCOL, query=args.query, project=args.project)
        write_json(folder / 'basis.json', basis)
        ticket = folder / 'review.json'
        write_json(ticket, {'task': task_id, 'basis_sha256': digest(folder / 'basis.json'), 'items': edits})
        issues = bool(basis['gaps'] or any(e['gaps'] or e['notices'] for e in items))
        response = {'id': task_id, 'status': 'prepared_with_gaps' if issues else 'prepared',
                'review_completed': False, 'reused': started.get('reused', False), 'knowledge': kb, 'brief': brief,
                'items': items, 'gaps': basis['gaps'], 'media': media['manifest'], 'form': relative(root, ticket),
                'edited_delivery': edited_delivery, 'working_edits': [s['id'] for s in states if s['state'] == 'edited'],
                'cached_only': cached_only, 'mode': args.mode, 'no_save': disabled,
                'next_command': f"finish {task_id} --file '{relative(root, ticket)}'",
                'progress': f'已准备 {len(items)} 份文稿和校对单，尚未实际校对。'}
        if 'protocol' in basis:
            return astra.first_pass(response, basis, titles, root)
        return response


def dispatch(args, root=ROOT):
    if args.command == 'prepare':
        return prepare(args, root)
    from .finish import finish
    return finish(args.task, args.file, args.collect, root)
