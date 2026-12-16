"""Filesystem and entrypoint checks using real child processes and isolated paths."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from support import SKILL_ROOT
from douyin_text.common import artifact_lock
from douyin_text.vault_migration import _atomic_new


class PortableRuntimeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()

    def test_migration_never_replaces_an_existing_destination(self):
        target = self.base / '工作/手改.md'
        _atomic_new(target, b'original', 'first')
        with self.assertRaises(FileExistsError):
            _atomic_new(target, b'new', 'second')
        self.assertEqual(b'original', target.read_bytes())
        self.assertEqual([target], list(target.parent.iterdir()))

    def test_child_cannot_take_an_active_lock_and_can_retry_after_release(self):
        directory = self.base / '锁 with spaces'
        code = """
from douyin_text.common import artifact_lock, ArtifactBusyError
from pathlib import Path
import sys
try:
    with artifact_lock(Path(sys.argv[1]), wait_timeout=.1):
        print('acquired')
except ArtifactBusyError:
    print('busy')
"""
        def attempt():
            return subprocess.check_output([sys.executable, '-B', '-X', 'utf8', '-c', code, directory],
                                           cwd=SKILL_ROOT / 'scripts/runtime', timeout=5).strip()

        with artifact_lock(directory):
            self.assertEqual(b'busy', attempt())
        self.assertEqual(b'acquired', attempt())

    @unittest.skipIf(os.name == 'nt', 'POSIX shell and links')
    def test_setup_rejects_foreign_entries_and_workspaces_before_writing(self):
        entry = SKILL_ROOT / 'scripts/invoke.sh'
        state = self.base / 'state'
        env = {key: val for key, val in os.environ.items() if not key.startswith(('CY_', 'DYB_'))}
        env.update(CY_STATE_DIR=str(state), HOME=str(self.base))
        skills = self.base / '.agents/skills'
        link = skills / 'cy-charmyee'
        skills.mkdir(parents=True)
        data = self.base / '已有数据'
        data.mkdir()
        note = data / '文稿.txt'
        note.write_bytes(b'original')

        def blocked(*args):
            response = subprocess.run([entry, 'setup', *args], cwd=self.base, env=env,
                                      capture_output=True, timeout=8)
            self.assertEqual(1, response.returncode, response.stderr)
            self.assertFalse(state.exists())
            return json.loads(response.stdout)['error']

        self.assertIn('独立', blocked('--workspace', SKILL_ROOT / 'runs'))
        self.assertIn('非空', blocked('--workspace', data))
        self.assertEqual([note], list(data.iterdir()))
        link.symlink_to(data, target_is_directory=True)
        self.assertIn('保留原件', blocked('--link'))
        self.assertEqual(data, link.resolve())
        self.assertEqual(b'original', note.read_bytes())
        self.assertFalse((self.base / 'CY-CharmYee-Data').exists())
