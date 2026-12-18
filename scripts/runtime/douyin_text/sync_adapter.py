"""Offline gate for a reviewed local history append. Only local consensus checkpoints are persisted."""
from __future__ import annotations

import json
import re
from unicodedata import normalize

from . import auto_index, experience, history, personal_vault as kb, record_sync as sync
from . import vault_audit as audit, vault_execution as storage
from .common import ArtifactBusyError, artifact_lock


def proposal(file):
    """Bind an approval to the exact reviewed patch, not just to a page title or a set of IDs."""
    delta = '\n\n'.join(edit['text'] for edit in file['edits'])
    if not delta.startswith(history.HEADING) or any(edit.get('target') for edit in file['edits']):
        return None
    ids = [history.parse_ref(line)['record_id'] for _, line in audit._lines(delta) if line.startswith(history.PREFIX)]
    if ids:
        return dict(page=file['file'], before=file['before'], after=file['after'],
                    record_ids=ids, sha256=sync._sha(delta.encode()))


def _folder(root, page, mode):
    if root.resolve() != root or not root.is_dir():
        raise ValueError('快照需要独立的本机工作区。')
    folder = root
    for part in ('.local', 'record-sync', mode, kb.fingerprint(normalize('NFC', page).casefold())):
        folder /= part
        if folder.is_symlink() or folder.is_junction() or (folder.exists() and not folder.is_dir()):
            raise ValueError('基线目录不能使用链接或特殊文件。')
    if (root / '.local/vault/state.json').exists():
        vault, _, visible = audit._scope(root)
        if vault.is_relative_to(root) or root.is_relative_to(vault) or vault / page not in visible:
            raise ValueError('工作区与知识库须分离，页面须在当前授权范围内。')
    return folder


def _load(root, manifest):
    args = json.loads(sync._read(root, manifest, '.json'))
    if not isinstance(args, dict) or 'base' in args or 'baseline_id' not in args:
        raise ValueError('需显式提供 baseline_id，适配器不接受外部基线。')
    page = sync._path(args.get('page'))
    if args.get('pending') is not False:
        raise ValueError('须先核实各端均无未决回执。')
    sides = sync.endpoints(args)
    sources = set()
    for side in sides:
        row = args.get(side)
        if not isinstance(row, dict) or row.get('source') not in ('simulation', 'device'):
            raise ValueError('每个参与端都需要独立快照及来源标记。')
        sources.add(row['source'])
        if not isinstance(row.get('sha256'), str) or not re.fullmatch('[a-f0-9]{64}', row['sha256']):
            raise ValueError('缺少端点导出时的原始文件指纹。')
        if type(row.get('revision_id')) is not int or row['revision_id'] < 1:
            raise ValueError('需要各端对应的飞书版本。')
    mode = 'simulation' if 'simulation' in sources else 'device'
    namespace = mode if sides == sync.SIDES else mode + '-local-feishu'
    return args, mode, _folder(root, page, namespace)


def _checkpoint(path, expected, binding, sides):
    storage._private(path)
    if not path.exists():
        if expected is not None:
            raise ValueError('共同基线缺失，不能自动重建。')
        return None, None
    raw = audit._read(path)
    if sync._sha(raw) != expected:
        raise ValueError('共同基线已变化或指纹不符。')
    previous = json.loads(raw)
    if (not isinstance(previous, dict) or previous.get('binding') != binding or previous.get('schema') != 1
            or not isinstance(previous.get('content'), str) or type(previous.get('revision_id')) is not int
            or not isinstance(previous.get('hashes'), dict) or set(previous['hashes']) != set(sides)):
        raise ValueError('页面身份、映射或基线格式已改变。')
    return previous, raw


def _append(args, previous, result, canonical, local):
    """Recreate the approved batch from the baseline. Do not accept arbitrary extra paragraphs."""
    approved = args.get('approved')
    page = args['page']
    if not isinstance(approved, dict) or approved.get('page') != page:
        raise ValueError('本页缺少明确的历史依据追加预览。')
    if (approved.get('before') != previous['hashes'][local]
            or approved.get('after') != result['hashes'][local]):
        raise ValueError('本地原件或新内容与预览不符。')
    body = canonical['base'].decode()
    rows = list(experience._signals(page, body))
    issues = []
    history.resolve(page, body, rows, None, issues)
    by_id = {history.reference(row)['record_id']: row['locator'] for row in rows}
    ids = approved.get('record_ids')
    if (issues or not isinstance(ids, list) or not ids
            or any(not isinstance(k, str) or k not in by_id for k in ids) or len(set(ids)) != len(ids)):
        raise ValueError('记录编号缺失、重复或与原文不符。')
    additions = history.select(rows, [by_id[k] for k in ids], {})
    history.label_batch(additions, body)
    delta = '\n\n'.join(text for text, _ in additions)
    if (not delta or len(additions) != len(ids) + 2
            or canonical[local] != (body.rstrip('\n') + '\n\n' + delta + '\n').encode()
            or sync._sha(delta.encode()) != approved.get('sha256')):
        raise ValueError('只允许原样追加此次核准的历史记录。')
    return delta.encode()


def _inspect(root, args, mode, folder, expected):
    page = args['page']
    remote = args['feishu']
    revision = remote['revision_id']
    sides = sync.endpoints(args)
    local = sides[0]
    identity = [mode, page, remote.get('node_token'), remote.get('obj_token'), args.get('links', {})]
    # Preserve existing three-endpoint checkpoint IDs and isolate explicit two-endpoint approvals.
    if sides != sync.SIDES:
        identity.append(list(sides))
    binding = kb.fingerprint(identity)
    previous, original = _checkpoint(folder / 'current.json', args['baseline_id'], binding, sides)
    # Bootstrap uses one input as comparison origin only. Consensus is mandatory.
    base = previous['content'].encode() if previous else sync._read(root, args[local].get('file'), '.md')
    version = previous['revision_id'] if previous else revision
    origin = dict(node_token=remote.get('node_token'), obj_token=remote.get('obj_token'),
                  sha256=sync._sha(base), revision_id=version)
    canonical = {}
    result = sync.assess(root, dict(args, base=origin), expected, None, canonical, baseline=base)
    result.update(mode=mode, baseline_id=args['baseline_id'])
    if result['status'] in ('blocked', 'conflict'):
        return result, {}, None, original
    if (root / '.local/vault/state.json').exists():
        policy = auto_index.policy_for(root, kb.require(root, collection=False))
        if policy and any(policy.reject.search(data.decode()) for data in canonical.values()):
            raise ValueError('快照正文超出授权范围。')
    if any(not version <= args[side]['revision_id'] <= revision for side in sides):
        raise ValueError('设备版本落后于基线或超出飞书回读版本。')
    changed = set(result['changed'])
    payloads = {}
    if not previous and (changed or args.get('approved')):
        raise ValueError('首次建立基线要求所有参与端原文相同且无待执行计划。')
    if changed:
        if local not in changed or ('windows' in changed and 'feishu' not in changed):
            raise ValueError('本批须由本地发起追加并核实飞书回读。')
        for side in sides:
            if side not in changed and (result['hashes'][side] != previous['hashes'][side]
                                        or args[side]['revision_id'] != version):
                raise ValueError('待接收端原始文件或版本已变化，请重新核对共同基线。')
        delta = _append(args, previous, result, canonical, local)
        result['record_ids'] = args['approved']['record_ids']
        if 'feishu' not in changed:
            if revision != version or result.get('feishu_change') != dict(mode='append', sha256=sync._sha(delta)):
                raise ValueError('云端版本或追加片段不符。')
            payloads['feishu'] = delta
        elif 'windows' in sides and 'windows' not in changed:
            win = sync._read(root, args['windows']['file'], '.md')
            if sync._sha(win) != result['hashes']['windows']:
                raise ValueError('Windows 快照在核对时已变化。')
            addition = b'\r\n' * (1 if win.endswith(b'\n') else 2) + delta.replace(b'\n', b'\r\n') + b'\r\n'
            if sync.render(page, win + addition, args.get('links', {}), 'mac') != canonical[local]:
                raise ValueError('Windows 追加后不能准确回读。')
            payloads['windows'] = addition
    if payloads:
        result.update(targets=list(payloads), output_hashes={s: sync._sha(b) for s, b in payloads.items()})
        return result, payloads, None, original
    if not changed and 'approved' in args:
        raise ValueError('未发现核准的追加内容，请核实执行状态后再更新基线。')
    if any(args[side]['revision_id'] != revision for side in sides):
        raise ValueError('参与端正文相同，仍需各端确认同一飞书版本。')
    hashes = {side: result['hashes'][side] for side in sides}
    if previous and hashes == previous['hashes'] and revision == version:
        return result, {}, None, original
    checkpoint = dict(schema=1, binding=binding, revision_id=revision, content=canonical[local].decode(),
                      hashes=hashes, parent=args['baseline_id'])
    data = json.dumps(checkpoint, ensure_ascii=False, sort_keys=True).encode()
    if len(data) > auto_index.MAX_BYTES:
        raise ValueError('基线超出本机快照大小限制。')
    result.update(status='advance' if previous else 'initialize', next_baseline_id=sync._sha(data))
    return result, {}, data, original


def _recheck(root, manifest, inputs):
    args, _, _ = inputs
    if _load(root, manifest) != inputs:
        raise ValueError('快照清单已变化。')
    for side in sync.endpoints(args):
        data = sync._read(root, args[side]['file'], '.md')
        if sync._sha(data) != args[side]['sha256']:
            raise ValueError('核验期间端点已改变，需重新预检。')


def _blocked(error):
    return dict(status='blocked', read_only=True, targets=[], reason=str(error) if isinstance(error, ValueError)
                else '工作区快照或基线无法访问。')


def preview(root, manifest, *, expected=None):
    try:
        return _inspect(root, *_load(root, manifest), expected)[0]
    except (OSError, ValueError) as error:
        return _blocked(error)


def prepare(root, manifest, expected):
    """Only supply the next append fragment. A transport must still check live state before writing."""
    if not expected:
        raise ValueError('准备追加须提供预览指纹。')
    try:
        inputs = _load(root, manifest)
        result, payloads, _, _ = _inspect(root, *inputs, expected)
        if payloads:
            _recheck(root, manifest, inputs)
            if sync._sha(audit._read(inputs[2] / 'current.json')) != result['baseline_id']:
                raise ValueError('准备期间共同基线已改变。')
        return result, payloads
    except (OSError, ValueError) as error:
        return _blocked(error), {}


def baseline(root, manifest, expected):
    """Commit one local common snapshot under a lock after a fresh consensus check."""
    if not expected:
        raise ValueError('保存基线须提供预览指纹。')
    try:
        args, mode, folder = _load(root, manifest)
        result, _, data, _ = _inspect(root, args, mode, folder, expected)
        if not data:
            return result if result['status'] != 'ready' else _blocked(ValueError('参与端尚未对齐。'))
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        storage._private(folder / 'work.lock')
        with artifact_lock(folder):
            fresh = _load(root, manifest)
            if fresh != (args, mode, folder):
                raise ValueError('清单在等待锁期间改变。')
            result, _, data, old = _inspect(root, *fresh, expected)
            if not data:
                raise ValueError('基线或端点已变化，请重新预检。')
            path = folder / 'current.json'
            if old:
                backup = storage._private(folder / (args['baseline_id'] + '.json'))
                if not backup.exists():
                    storage._store(backup, old)
                if audit._read(backup) != old:
                    raise ValueError('前一基线备份不一致。')
            elif path.exists():
                raise ValueError('基线已由另一进程建立。')
            _recheck(root, manifest, fresh)
            storage._store(path, data, args['baseline_id'])
            if audit._read(path) != data:
                raise ValueError('本机基线读回不符。')
            return dict(status='saved', read_only=False, mode=mode, page=args['page'], endpoints=result['endpoints'],
                        baseline_id=result['next_baseline_id'], revision_id=result['revision_id'])
    except ArtifactBusyError:
        return _blocked(ValueError('同一基线正在更新，请重新预检。'))
    except (OSError, ValueError) as error:
        return _blocked(error)
