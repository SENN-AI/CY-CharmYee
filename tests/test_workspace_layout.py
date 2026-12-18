from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from urllib.parse import unquote

from support import SKILL_ROOT, read_json, write_json
from douyin_text import creator, workspace, workflow


class WorkspaceLayout(unittest.TestCase):
    def setUp(self):
        area = tempfile.TemporaryDirectory(prefix='cy-workspace-')
        self.addCleanup(area.cleanup)
        self.base = Path(area.name).resolve()
        self.root = self.base / '承意工作区'
        self.env = dict(os.environ, CY_STATE_DIR=str(self.base / 'state'), USERPROFILE=str(self.base / 'profile'))
        for key in ('CY_WORKSPACE', 'DYB_WORKSPACE'):
            self.env.pop(key, None)

    def test_registered_outputs_links_and_user_notes_survive_rebuild_and_move(self):
        task = 'dy-1234567890abcdef'
        saved = self.root / 'outputs/old/旧 交付.txt'
        saved.parent.mkdir(parents=True)
        saved.write_bytes(b'original')
        record = self.root / 'runs' / task / 'task.json'
        write_json(record, {'id': task, 'purpose': 'transcribe', 'status': 'completed',
                            'delivery': {'file': saved.relative_to(self.root).as_posix()}})
        report = workspace.initialize(self.root)
        self.assertEqual({'进行中': 0, '已完成': 1}, report['tasks'])
        self.assertFalse((self.root / 'config.json').exists())
        self.assertEqual(b'original', saved.read_bytes())
        self.assertIn('../../outputs/old/旧 交付.txt', unquote(
            (self.root / '我的任务/已完成/清单.md').read_text(encoding='utf-8')))
        for name in ('开始使用.md', '我的成果/清单.md'):
            (self.root / name).write_text('保留我的内容', encoding='utf-8')
        moved = self.root.rename(self.base / '新 位置')
        result = workspace.initialize(moved)
        self.assertEqual({'开始使用.md', '我的成果/清单.md'}, set(result['preserved']))
        for name in result['preserved']:
            self.assertEqual('保留我的内容', (moved / name).read_text(encoding='utf-8'))
        self.assertEqual(b'original', (moved / 'outputs/old/旧 交付.txt').read_bytes())
        self.assertNotIn(str(self.root), (moved / '我的任务/已完成/清单.md').read_text(encoding='utf-8'))

    def test_srt_in_selected_workspace_and_invalid_tasks_do_not_overwrite_other_data(self):
        task = 'dy-1234567890abcdef'
        write_json(self.root / 'outputs/source/result.json', {'segments': [{'text': '你好', 'start': 0, 'end': 1}]})
        write_json(self.root / 'runs' / task / 'task.json', {'id': task, 'status': 'completed', 'purpose': 'transcribe',
                   'results': [{'id': 'source', 'result': 'outputs/source/result.json'}]})
        bad = 'dy-0123456789abcdef'
        write_json(self.root / 'runs' / bad / 'task.json',
                   {'id': bad, 'delivery': {'file': '../external.txt'}})
        self.assertEqual([bad], workspace.initialize(self.root)['skipped'])
        exported = Path(workflow.export_srt(task, self.root)[0])
        self.assertEqual(self.root / '我的成果/字幕文件' / task, exported.parent)
        self.assertIn('你好', exported.read_text(encoding='utf-8'))
        exported.write_text('手改', encoding='utf-8')
        with self.assertRaises(ValueError):
            workflow.export_srt(task, self.root)
        self.assertEqual('手改', exported.read_text(encoding='utf-8'))

    def test_creator_exports_have_a_visible_folder_and_keep_legacy_paths(self):
        for fresh in (False, True):
            root = self.root / str(fresh)
            if fresh:
                workspace.initialize(root)
            task = creator.plan('https://www.douyin.com/user/MS4test', root=root)['task']
            exported = creator.export(task, root=root)
            folder = root / exported['delivery_directory']
            self.assertTrue((folder / '报告.md').is_file())
            expected = '我的成果/博主研究' if fresh else 'outputs/creators'
            self.assertTrue(folder.is_relative_to(root / expected))
            self.assertEqual(1, workspace.initialize(root)['tasks']['进行中'])
            self.assertEqual(folder, workspace.creator_folder(root, creator.load(task, root)))
            link = (root / '我的成果/清单.md').read_text(encoding='utf-8')
            self.assertIn(task + '/报告.md', unquote(link))

    def test_unregistered_cli_does_not_create_a_default_folder(self):
        command = [sys.executable, '-B', '-X', 'utf8', str(SKILL_ROOT / 'scripts/brain.py'), 'init', '--register']
        result = subprocess.run(command, capture_output=True, env=self.env, timeout=30)
        self.assertNotEqual(0, result.returncode)
        self.assertIn('D、E 或 F' if os.name == 'nt' else 'invoke.sh setup', json.loads(result.stdout)['error'])
        self.assertFalse((self.base / 'profile/Documents').exists())
        self.assertFalse((self.base / 'state/settings.json').exists())

    @unittest.skipUnless(os.name == 'nt', 'Windows paths')
    def test_zero_one_and_all_real_choices_never_choose_for_user(self):
        code = """. ./scripts/paths.ps1
$all = @(Get-CyWorkspaceChoices)
@((New-CyWorkspacePrompt @()), (New-CyWorkspacePrompt @($all[0])), (Get-CyWorkspacePrompt)) | ConvertTo-Json -Depth 5"""
        result = subprocess.run(['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', code],
                                cwd=SKILL_ROOT, check=True, env=self.env, capture_output=True, timeout=30)
        none, one, all_drives = json.loads(result.stdout)
        self.assertEqual('workspace_drive_unavailable', none['status'])
        self.assertEqual([], none['choices'])
        self.assertEqual(1, len(one['choices']))
        for prompt in (one, all_drives):
            self.assertEqual('needs_workspace_drive', prompt['status'])
            for choice in prompt['choices']:
                self.assertIn(choice['drive'], ['D', 'E', 'F'])
                self.assertIn(choice['workspace'], prompt['question'])
                self.assertFalse(Path(choice['workspace']).exists())

    @unittest.skipUnless(os.name == 'nt', 'Windows paths')
    def test_installer_rejects_documents_and_c_before_writing_then_reuses_selection(self):
        root, state, skills = self.root, self.base / 'state', self.base / 'skills'
        command = ['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
                   str(SKILL_ROOT / 'scripts/install.ps1'), '-Agent', 'custom', '-SkillsRoot', str(skills),
                   '-StateDirectory', str(state), '-PythonExecutable', sys.executable, '-SkipDependencies', '-NoApiWindow']
        for path in (self.base / 'profile/Documents/承意', Path('C:/')):
            result = subprocess.run([*command, '-Workspace', str(path)], capture_output=True, env=self.env, timeout=40)
            self.assertNotEqual(0, result.returncode)
            self.assertIn('D、E 或 F', read_json(state / 'install-result.json')['error'])
            self.assertFalse(skills.exists())
            self.assertFalse((state / 'settings.json').exists())
        for args in (['-Workspace', str(root)], []):
            run = subprocess.run([*command, *args], capture_output=True, env=self.env, timeout=70)
            self.assertEqual(0, run.returncode, run.stdout[-700:].decode('utf-8', 'replace'))
            info = read_json(state / 'install-result.json')
            self.assertEqual(str(root), info['workspace'])
            self.assertEqual(str(root / '开始使用.md'), info['start_file'])
            self.assertIsNone(read_json(root / 'config.json')['vault_root'])
            self.assertFalse((self.base / 'profile/Documents').exists())
