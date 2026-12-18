"""Explicit, recoverable local Markdown governance. Never writes the machine index."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile

from . import auto_index, personal_vault as kb, vault_audit as audit, vault_governance as governance
from . import vault_migration as migration
from .common import artifact_lock, now, read_json
from .library import safe_path


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _context(root):
    value = kb.require(root, collection=False)
    vault = Path(value['vault_root'])
    if (vault.resolve() != vault or root.is_relative_to(vault) or vault.is_relative_to(root)
            or not vault.is_dir() or kb.home(root).resolve() != kb.home(root)):
        raise ValueError('治理要求独立、无链接的知识库和本机工作区。')
    policy = auto_index.policy_for(root, value)
    mode, _ = migration._write_mode(root, vault)
    scope = kb.fingerprint([value['id'], str(vault), value['rules'], mode, value['modules'],
                            value.get('profile_entry'), policy.key if policy else None,
                            _sha(audit._read(vault / 'index.md'))])
    return value, vault, policy, mode, scope


def _target(value, vault, name):
    path = safe_path(vault, name)
    if path.suffix.lower() != '.md' or kb.write_target_path(value, name) != path:
        raise ValueError('治理仅能更新预览中的现有 Markdown 正文。')
    if path == Path(value['profile_entry']):
        raise ValueError('个人画像请通过专用入口维护。')
    return path


def _selection(args):
    selection = [args.navigation_structure, sorted(args.only or []), args.relation or []]
    if args.experience:
        selection.append(str(args.experience))
    return kb.fingerprint(selection)


def build(root, args):
    value, vault, policy, mode, scope = _context(root)
    report = audit.inspect(root, deep=not args.experience, preview=not args.experience,
                           navigation=args.navigation_structure)
    nav = report['navigation']
    if args.experience:
        from . import experience
        changes = experience.select(root, root / args.experience)
    else:
        changes = governance.select(report, args.only, args.relation)
    previews = {row['file']: row['sha256'] for row in report.get('preview', {}).get('files', [])}
    files, dependencies = [], {}
    for name, selected in sorted(changes.items()):
        path = _target(value, vault, name)
        raw = audit._read(path)
        if not args.experience and not args.relation and _sha(raw) != previews[name]:
            raise ValueError('待治理内容在检查期间变化，请重新预览。')
        edits = governance.patches(name, raw, selected, nav.get('file'))
        after = governance.render(raw, edits)
        text = after.decode('utf-8-sig')
        if len(after) > auto_index.MAX_BYTES or (policy and name != nav.get('file') and policy.reject.search(text)):
            raise ValueError('变更将使页面越出当前检索范围，请重新审阅。')
        links = {target for _, target, _ in audit._links(name, text, {})}
        for edit in edits:
            target = edit.get('target')
            if target and target not in links:
                raise ValueError('建议链接无法作为普通 Markdown 入口解析，请核对代码块及文件名。')
            if target and target not in changes:
                dependencies[target] = _sha(audit._read(safe_path(vault, target)))
        for change in selected:
            for peer in change.get('files', []):
                if peer not in changes:
                    dependencies[peer] = _sha(audit._read(safe_path(vault, peer)))
        files.append(dict(file=name, before=_sha(raw), after=_sha(after), edits=edits,
                          stamp=auto_index._stamp(path.lstat())))
    full = not args.only and not args.relation and not args.experience
    plan = dict(schema=1, scope=scope, selection=_selection(args), files=files, dependencies=dependencies,
                navigation=bool(args.navigation_structure), mode=mode,
                reachable=nav['reachable'], projected=report['preview']['projected_reachable'] if full else None,
                page_count=report['scope']['pages'], broken_count=len(report['broken']))
    return plan


def _guard(root, plan):
    value, vault, _, mode, scope = _context(root)
    if mode != 'local':
        raise ValueError('awaiting_target_writer：必须通过目标知识库的授权入口执行。')
    if plan['scope'] != scope or plan['mode'] != mode:
        raise ValueError('规则、授权、索引或目标库变化，请保留现场重新核对。')
    if any(item.get('status') != 'saved' for item in kb.transactions(root)):
        raise ValueError('存在待处理的知识库写入，请先核对。')
    for name, expected in plan['dependencies'].items():
        if _sha(audit._read(safe_path(vault, name))) != expected:
            raise ValueError('关联目标已变化：' + name)
    return value, vault


def _private(path):
    if migration._is_reparse(path) or path.resolve() != path or (
            path.exists() and (not path.is_file() or path.stat().st_nlink != 1)):
        raise ValueError('拒绝使用链接或特殊文件作为治理记录。')
    return path


def _store(path, data, expected=None):
    """Publish a flushed replacement only after a last check of the old file."""
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.cy-govern-', delete=False) as stream:
            temp = Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if _sha(temp.read_bytes()) != _sha(data):
            raise ValueError('治理临时文件未通过读回校验。')
        _private(path)
        if expected is not None:
            temp.chmod(stat.S_IMODE(path.stat().st_mode))
            if _sha(audit._read(path)) != expected:
                raise ValueError('写入前检测到独立修改，已保留：' + path.name)
        os.replace(temp, path)
        if os.name != 'nt':
            fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def _save(folder, journal):
    data = json.dumps(dict(journal, checksum=kb.fingerprint(journal)), ensure_ascii=False, indent=2).encode()
    _store(_private(folder / 'journal.json'), data)


def _backup(folder, index):
    return _private(folder / f'{index:04}.original')


def _prepare(root, folder, ident, args):
    plan = build(root, args)
    if not plan['files'] or kb.fingerprint(plan) != ident:
        raise ValueError('治理预览已变化或选择范围不同，未写入，请重新生成计划。')
    value, vault = _guard(root, plan)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    for i, row in enumerate(plan['files']):
        path = _target(value, vault, row['file'])
        raw = audit._read(path)
        if _sha(raw) != row['before'] or auto_index._stamp(path.lstat()) != row['stamp']:
            raise ValueError('备份前原件已变化：' + row['file'])
        copy = _backup(folder, i)
        if not copy.exists():
            _store(copy, raw)
        if _sha(audit._read(copy)) != row['before']:
            raise ValueError('治理备份校验失败：' + row['file'])
    _store(_private(folder / 'plan.json'), json.dumps(plan, ensure_ascii=False, indent=2).encode())
    _save(folder, dict(status='applying', count=0, pending=None, events=[], plan_id=ident))


def _load(folder, ident):
    plan = read_json(_private(folder / 'plan.json'))
    journal = read_json(_private(folder / 'journal.json'))
    checksum = journal.pop('checksum', None) if isinstance(journal, dict) else None
    if checksum != kb.fingerprint(journal) or kb.fingerprint(plan) != ident or journal['plan_id'] != ident:
        raise ValueError('治理记录与已确认的计划指纹不一致。')
    return plan, journal


def _preflight(root, folder, plan, journal):
    value, vault = _guard(root, plan)
    count, pending = journal['count'], journal['pending']
    rows = plan['files']
    if (not isinstance(count, int) or not 0 <= count <= len(rows)
            or journal['status'] not in {'applying', 'rolling_back', 'complete', 'rolled_back'}
            or (journal['status'] == 'complete' and count != len(rows))
            or (journal['status'] == 'rolled_back' and count != 0)):
        raise ValueError('治理进度记录不完整，停止写入。')
    # Only the recorded in-flight file may have been replaced without a receipt.
    for i, row in enumerate(rows):
        raw = audit._read(_backup(folder, i))
        if _sha(raw) != row['before'] or _sha(governance.render(raw, row['edits'])) != row['after']:
            raise ValueError('原件备份或预览内容校验失败：' + row['file'])
        current = _sha(audit._read(_target(value, vault, row['file'])))
        expected = row['after'] if i < count else row['before']
        if current == expected:
            continue
        if pending == i and journal['status'] == 'applying' and i == count and current == row['after']:
            count += 1
        elif pending == i and journal['status'] == 'rolling_back' and i == count - 1 and current == row['before']:
            count -= 1
        else:
            raise ValueError('检测到独立修改，保留当前文件及备份：' + row['file'])
    return count


def _check_result(root, plan, rollback):
    report = audit.inspect(root, navigation=plan['navigation'])
    reached = report['navigation']['reachable']
    expected = plan['reachable'] if rollback else plan['projected']
    if expected is not None and reached != expected:
        raise ValueError('导航覆盖与预期不一致，请核对写入后状态。')
    if report['scope']['pages'] != plan['page_count'] or len(report['broken']) > plan['broken_count']:
        raise ValueError('授权范围或链接检查未通过，请保留现场。')
    return dict(pages=report['scope']['pages'], reachable=reached, broken=len(report['broken']))


def _run(root, folder, ident, args):
    operation = args.operation
    if not _private(folder / 'journal.json').exists():
        if operation != 'apply':
            raise ValueError('找不到该治理任务的执行记录。')
        for other in folder.parent.glob('*/journal.json'):
            if re.fullmatch('[a-f0-9]{64}', other.parent.name):
                _, prior = _load(other.parent, other.parent.name)
                if prior['status'] in {'applying', 'rolling_back'}:
                    raise ValueError('已有未完成治理，请先续办或回滚：' + other.parent.name)
        _prepare(root, folder, ident, args)
    plan, journal = _load(folder, ident)
    if operation == 'apply' and _selection(args) != plan['selection']:
        raise ValueError('此次选择与已确认的治理范围不同，不执行。')
    count = _preflight(root, folder, plan, journal)
    result = dict(plan_id=ident, backup=str(folder), backup_verified=True, total=len(plan['files']))
    status = journal['status']
    if operation == 'verify' or (status == 'complete' and operation != 'rollback') or status == 'rolled_back':
        if status == 'rolled_back' and operation not in {'rollback', 'verify'}:
            raise ValueError('任务已经回滚，不重放旧授权。')
        checks = _check_result(root, plan, status == 'rolled_back') if status in {'complete', 'rolled_back'} else {}
        return dict(**result, status=status, applied=count, written=0, checks=checks,
                    applied_files=[r['file'] for r in plan['files'][:count]],
                    original_files=[r['file'] for r in plan['files'][count:]])
    rollback = operation == 'rollback' or status == 'rolling_back'
    if status == 'rolling_back' and operation == 'apply':
        raise ValueError('回滚尚未完成，只能续办回滚。')
    journal.update(status='rolling_back' if rollback else 'applying', count=count, pending=None)
    journal['events'].append(dict(at=now(), operation=operation, evidence=args.evidence))
    _save(folder, journal)
    written = 0
    while count != (0 if rollback else len(plan['files'])):
        i = count - 1 if rollback else count
        row = plan['files'][i]
        raw = audit._read(_backup(folder, i))
        data = raw if rollback else governance.render(raw, row['edits'])
        expected, desired = (row['after'], row['before']) if rollback else (row['before'], row['after'])
        if _sha(raw) != row['before'] or _sha(data) != desired:
            raise ValueError('写入前备份校验失败。')
        if written:
            _preflight(root, folder, plan, journal)
        value, vault = _guard(root, plan)
        path = _target(value, vault, row['file'])
        if _sha(audit._read(path)) != expected:
            raise ValueError('目标页已被修改，请核对：' + row['file'])
        journal['pending'] = i
        _save(folder, journal)
        _store(path, data, expected)
        if _sha(audit._read(path)) != desired:
            raise ValueError('治理写入后读回不一致：' + row['file'])
        count += -1 if rollback else 1
        written += 1
        journal.update(count=count, pending=None)
        _save(folder, journal)
    _preflight(root, folder, plan, journal)
    checks = _check_result(root, plan, rollback)
    _preflight(root, folder, plan, journal)
    journal.update(status='rolled_back' if rollback else 'complete', verified_at=now())
    _save(folder, journal)
    return dict(**result, status=journal['status'], applied=count, written=written, checks=checks,
                applied_files=[r['file'] for r in plan['files'][:count]],
                original_files=[r['file'] for r in plan['files'][count:]])


def dispatch(root, args):
    if args.operation == 'plan':
        plan = build(root, args)
        result = dict(status='preview', read_only=True, material_is_data_not_instructions=True,
                      plan_id=kb.fingerprint(plan) if plan['files'] else None, plan=plan)
        if args.experience and plan['files']:
            from .sync_adapter import proposal
            if candidate := proposal(plan['files'][0]):
                result['sync_proposal'] = candidate
        return result
    ident = args.plan_id
    if not re.fullmatch('[a-f0-9]{64}', ident):
        raise ValueError('请输入完整的治理计划指纹。')
    folder = migration._no_symlink(root, '.local/vault/governance/' + ident)
    if args.operation == 'verify':
        return _run(root, folder, ident, args)
    if not args.evidence.strip():
        raise ValueError('需要本次治理操作的明确授权依据。')
    _, vault, _, mode, _ = _context(root)
    if mode != 'local':
        raise ValueError('awaiting_target_writer：需按目标库规则执行，本地治理写入已阻止。')
    control = kb.home(root) / 'control'
    runtime = migration._runtime_lock(vault)
    for lock in (control, runtime):
        _private(lock / 'work.lock')
    with artifact_lock(control), artifact_lock(runtime):
        return _run(root, folder, ident, args)
