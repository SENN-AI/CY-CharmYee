"""Score actual deliveries from the fixed Astra comparison set, after blinded review."""
import argparse
import hashlib
import json
from pathlib import Path

from support import SKILL_ROOT
from douyin_text.astra import BASELINE, PROTOCOL
from douyin_text.common import digest, inside, read_json


SUITE_ID = 'd453abdca8236cd188e2dd3c5b84c4d0a585e3a64f38d496c3bb1daad76d6705'


def baseline_cases():
    frozen = SKILL_ROOT / 'tests/data/astra-1.json'
    if hashlib.sha256(frozen.read_bytes()).hexdigest() != SUITE_ID:
        raise ValueError('Astra 1 固定样本已变化。新增样本请另建测试组。')
    return read_json(frozen)


def export_inputs(folder):
    cases = baseline_cases()
    folder.mkdir(parents=True, exist_ok=False)
    for number, case in enumerate(cases, 1):
        (folder / f'{number:02}.txt').write_text(case['text'], encoding='utf-8')
    return {'directory': str(folder), 'count': len(cases), 'steps': [
        '按文件名顺序用 plan-text 导入全部文稿，确认 transcribe 后执行 run。',
        '用 prepare --astra --task <任务> --cached-only --no-save 开始，按日常流程交付。']}


def evaluate(workspace, task, model, effort, independent):
    cases = baseline_cases()
    record = read_json(inside(workspace, f'runs/{task}/task.json'))
    delivery = record['delivery']
    checked = record['review']['files']
    if (not delivery['complete'] or delivery['gaps'] or len(cases) != len(checked)
            or delivery['numbers'] != list(range(1, len(cases) + 1))):
        raise ValueError('样本覆盖不全或顺序错误。')
    receipt = checked[0]['check']
    for field in ['file', 'data']:
        expected = receipt['sha256' if field == 'file' else 'data_sha256']
        if digest(inside(workspace, receipt[field])) != expected:
            raise ValueError('检查记录已发生变化。')
    report = read_json(inside(workspace, receipt['data']))
    scores = {'errors': 0, 'controls': 0, 'exact_corrections': 0, 'modified_controls': 0,
              'unresolved': 0, 'first_pass_flagged': 0, 'program_flags': 0}
    mismatches, paragraphs = [], []
    for i, (row, check, case) in enumerate(zip(checked, report['items'], cases, strict=True), 1):
        raw, draft = inside(workspace, check['source']), inside(workspace, row['file'])
        if (row['check'] != receipt or check['id'] != row['id'] or digest(raw) != check['source_hash']
                or digest(draft) != row['sha256'] or digest(draft) != check['draft_hash']
                or raw.read_text(encoding='utf-8-sig').strip() != case['text']):
            raise ValueError(f'第 {i} 项输入或版本不符。')
        if independent and check.get('independent', {}).get('read') is not True:
            raise ValueError('缺少独立首读记录。')
        text = draft.read_text(encoding='utf-8-sig').strip()
        paragraphs.append(f'{i}.{text}')
        erroneous = case['text'] != case['expected']
        scores['errors' if erroneous else 'controls'] += 1
        scores['exact_corrections'] += int(erroneous and text == case['expected'])
        scores['modified_controls'] += int(not erroneous and text != case['text'])
        scores['unresolved'] += len(check['unresolved'])
        scores['program_flags'] += check['hint_count']
        scores['first_pass_flagged'] += bool(check.get('independent', {}).get('questions'))
        if text != case['expected']:
            mismatches.append(i)
    output = inside(workspace, delivery['file'])
    if digest(output) != delivery['sha256'] or output.read_text(encoding='utf-8-sig').strip() != '\n\n'.join(paragraphs):
        raise ValueError('实际交付与逐条正文不符。')
    return {'baseline': BASELINE, 'protocol': PROTOCOL if independent else 'legacy', 'requested_model': model,
            'requested_effort': effort, 'active_model': None, 'task': task,
            'suite': SUITE_ID, 'delivery_sha256': delivery['sha256'],
            'scores': scores, 'mismatches': mismatches, 'passed': not mismatches and not scores['unresolved']}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('workspace', type=Path, nargs='?')
    parser.add_argument('task', nargs='?')
    parser.add_argument('--model')
    parser.add_argument('--effort')
    parser.add_argument('--legacy', action='store_true')
    parser.add_argument('--export-inputs', type=Path, help='生成一组无答案的独立文稿，目录必须是新路径。')
    args = parser.parse_args()
    scoring = (args.workspace, args.task, args.model, args.effort)
    if args.export_inputs:
        if any(scoring) or args.legacy:
            parser.error('生成题面和评分分开执行。')
        print(json.dumps(export_inputs(args.export_inputs.resolve()), ensure_ascii=False, indent=2))
        raise SystemExit(0)
    if not all(scoring):
        parser.error('请给工作区和任务号，指定 --model 和 --effort。')
    result = evaluate(args.workspace.resolve(), args.task, args.model, args.effort, not args.legacy)
    print(json.dumps(result, indent=2))
    raise SystemExit(int(not result['passed']))
