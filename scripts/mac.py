"""Run the checkout in a separate, registered macOS workspace."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from brain import select_workspace
from runtime.douyin_text.identity import ENTRYPOINT, SKILL_ID, state_root, venv_python
from suite_manifest import validate_routes

ROOT = Path(__file__).resolve().parents[1]
BRAIN = ROOT / 'scripts/brain.py'


def guide(workspace):
    routes = json.loads((ROOT / 'assets/skill-suite.json').read_text(encoding='utf-8'))
    references = {file.stem: str(file) for file in (ROOT / 'references').glob('*.md') if file.is_file()}
    required = ('SKILL.md', ENTRYPOINT, 'references/suite.md', 'references/runtime.md')
    for name in required:
        if not (ROOT / name).is_file():
            raise ValueError(f'源码入口或指南缺失：{name}')
    validate_routes(routes, {*required, *(f'references/{name}.md' for name in references)})
    modules = {item['name']: str(ROOT / item['source']) for item in routes['members']}
    return {'status': 'ready', 'skill': SKILL_ID, 'public_skill': SKILL_ID, 'layout': 'source',
            'version': (ROOT / 'VERSION').read_text().strip(), 'shared_root': str(ROOT),
            'entrypoint': str(ROOT / ENTRYPOINT), 'modules': modules, 'references': references,
            'workspace': str(workspace) if workspace else None}


def setup(workspace, arguments):
    parser = argparse.ArgumentParser(prog='./scripts/invoke.sh setup',
                                     usage='%(prog)s [--workspace PATH] [--link [--skills-root PATH]]')
    parser.add_argument('--link', action='store_true', help='将源码链接到 ~/.agents/skills/cy-charmyee')
    parser.add_argument('--skills-root', type=Path, help='自定义 Skill 父目录，同时指定 --link')
    options = parser.parse_args(arguments)
    if options.skills_root and not options.link:
        parser.error('--skills-root 需要同时指定 --link')
    skills = (options.skills_root or Path.home() / '.agents/skills').expanduser().resolve()
    link = skills / SKILL_ID
    if options.link:
        if (link.is_symlink() or link.exists()) and link.resolve() != ROOT:
            raise ValueError(f'已存在其他 Skill 或链接，保留原件：{link}')
        if skills.is_relative_to(ROOT) or skills.is_relative_to(workspace) or workspace.is_relative_to(skills):
            raise ValueError('Skill 发现目录不能在源码或工作区内，工作区也不能放在发现目录内')
    if workspace.is_relative_to(ROOT) or ROOT.is_relative_to(workspace) or workspace == Path.home().resolve():
        raise ValueError('请在源码目录外选择独立的工作区')
    if (workspace.exists() and not (workspace / '.local/workspace-layout.json').is_file()
            and any(file.name != '.DS_Store' for file in workspace.iterdir())):
        raise ValueError('工作区非空且无法确认归属，请指定独立目录 --workspace <路径>')
    if any((workspace / part).is_symlink() for part in ('.venv', '.local', '.local/browsers')):
        raise ValueError('运行环境或浏览器目录是链接，请先核对工作区')
    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
        raise ValueError('缺少 ffmpeg 或 ffprobe，请安装 FFmpeg 后重试（brew install ffmpeg）')
    guide(workspace)
    workspace.mkdir(parents=True, exist_ok=True, mode=0o700)
    python = venv_python(workspace)
    os.environ['PLAYWRIGHT_BROWSERS_PATH'] = str(workspace / '.local/browsers')
    command = [python, '-B', '-X', 'utf8', BRAIN, '--workspace', workspace]

    def run(*args):
        subprocess.run(args, check=True, stdout=sys.stderr)

    # Initialize first so an interrupted dependency download can reuse this workspace.
    run(sys.executable, '-B', '-X', 'utf8', BRAIN, '--workspace', workspace, 'init')
    run(sys.executable, '-m', 'venv', workspace / '.venv')
    run(python, '-m', 'pip', 'install', '--disable-pip-version-check', '-r', ROOT / 'scripts/runtime/requirements.lock.txt')
    run(python, '-m', 'playwright', 'install', 'chromium')
    run(*command, 'doctor')
    run(*command, 'init', '--register')
    if options.link:
        skills.mkdir(parents=True, exist_ok=True)
        if not link.exists():
            link.symlink_to(ROOT, target_is_directory=True)
        if link.resolve() != ROOT:
            raise ValueError(f'发现目录已变化，保留现有入口：{link}')
    return {'status': 'configured', 'entrypoint': str(ROOT / ENTRYPOINT), 'workspace': str(workspace),
            'skill_file': str(ROOT / 'SKILL.md'), 'runtime_python': str(python),
            'settings': str(state_root() / 'settings.json'), 'link': str(link) if options.link else None}


def main():
    if sys.version_info < (3, 12):
        raise ValueError('请先安装 Python 3.12 或更高版本，可用 brew install python@3.12 ffmpeg')
    _, remaining, workspace = select_workspace()
    if remaining == ['guide']:
        if workspace:
            from runtime.douyin_text.auto_index import refresh
            refresh(workspace)
        return guide(workspace)
    if remaining[:1] == ['setup']:
        return setup(workspace or (Path.home() / 'CY-CharmYee-Data').resolve(), remaining[1:])
    if not workspace or not venv_python(workspace).is_file():
        raise ValueError('未找到工作区运行环境，请先运行 ./scripts/invoke.sh setup')
    python = venv_python(workspace)
    if remaining == ['test']:
        with tempfile.TemporaryDirectory(prefix='cy-tests-') as area:
            env = {k: v for k, v in os.environ.items() if not k.startswith(('CY_', 'DYB_', 'DOUBAO_'))}
            env.update(CY_STATE_DIR=str(Path(area) / 'state'), CY_MODEL_DIR=str(Path(area) / 'models'),
                       CY_UPDATE_CHECK='0')
            result = subprocess.run([python, '-B', '-X', 'utf8', '-m', 'unittest', 'discover', '-s', 'tests'],
                                    cwd=ROOT, env=env)
            raise SystemExit(result.returncode)
    os.environ['CY_WORKSPACE'] = str(workspace)
    os.execv(python, [python, '-B', '-X', 'utf8', BRAIN, *sys.argv[1:]])


if __name__ == '__main__':
    try:
        print(json.dumps(main(), ensure_ascii=False, indent=2))
    except (ValueError, RuntimeError, OSError, KeyError, subprocess.CalledProcessError) as exc:
        print(json.dumps({'status': 'error', 'error': str(exc)}, ensure_ascii=False))
        raise SystemExit(1) from None
