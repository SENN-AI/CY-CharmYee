from __future__ import annotations

import json
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import time
import unittest

from support import SKILL_ROOT
import export_sync
import package
import release_assets
import updates


class MaintenanceFlow(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.workspace = Path(temp.name).resolve()
        self.state = self.workspace / 'state'

    def test_previous_delivery_only_moves_after_verified_copy(self):
        source = self.workspace / 'src'
        (source / 'scripts').mkdir(parents=True)
        for name in ('SKILL.md', 'INSTALL.md', 'LICENSE', 'scripts/install.ps1', 'scripts/brain.py'):
            (source / name).write_text(name)
        (source / 'VERSION').write_text('1.9.0')
        old = package.build(source, self.workspace / 'exports', '1.9.0')
        registry = self.workspace / '.local/cy-releases/current.json'
        updates.save_json(registry, {'version': '1.9.0', 'sha256': old['sha256']})
        (source / 'VERSION').write_text('1.10.0')
        new = package.build(source, self.workspace / 'download', '1.10.0')
        for built in (old, new):
            archive = Path(built['zip'])
            archive.with_suffix('.zip.sha256').write_text(built['sha256'] + '  ' + archive.name)
        path = Path(new['zip'])
        original = path.read_bytes()
        path.write_bytes(original[:-10])
        with self.assertRaises(ValueError):
            export_sync.sync(self.workspace, path, '1.10.0')
        self.assertTrue(Path(old['zip']).exists())
        path.write_bytes(original)
        updated = export_sync.sync(self.workspace, path, '1.10.0')
        self.assertEqual(new['sha256'], updated['sha256'])
        self.assertEqual(2, len(updated['archived']))
        self.assertFalse(Path(old['zip']).exists())
        self.assertEqual('verified', export_sync.inspect(self.workspace, source)['exports'])
        self.assertEqual([], export_sync.sync(self.workspace, path, '1.10.0')['archived'])
        self.assertEqual(updated['archived'], json.loads(registry.read_text())['archived'])
        self.assertEqual(2, len(list((self.workspace / 'exports').iterdir())))

    def test_transfer_and_legacy_archive_identity(self):
        name = 'cy-charmyee-windows-v1.9.0.zip'
        base = 'https://github.com/SENN-AI/CY-CharmYee/releases/download/v1.9.0/'
        release = {'tag_name': 'v1.9.0', 'assets': [
            {'name': n, 'browser_download_url': base + n} for n in (name, name + '.sha256')]}
        self.assertEqual(base + name, release_assets.release_info(release)['zip_url'])
        release['assets'][0]['browser_download_url'] = 'https://github.com/unrelated/CY-CharmYee/' + name
        with self.assertRaises(ValueError):
            release_assets.release_info(release)

    def test_stale_snapshot_cannot_certify_latest_install(self):
        (self.workspace / 'VERSION').write_text('1.9.0')
        updates.save_json(self.state / 'update-cache.json', {
            'checked_at': time.time(), 'error': 'offline',
            'release': {'version': '1.9.0', 'url': 'https://github.com/SENN-AI/CY-CharmYee/releases/tag/v1.9.0'}})
        prior = os.environ.pop('CY_UPDATE_CHECK', None)
        try:
            result = updates.check_updates(self.workspace, self.state)
        finally:
            if prior is not None:
                os.environ['CY_UPDATE_CHECK'] = prior
        self.assertEqual('unavailable', result['status'])
        self.assertTrue(result['stale'])

    def test_no_sales_pitch_in_unconfigured_task_context(self):
        for _ in range(2):
            output = subprocess.check_output(
                [sys.executable, '-B', '-X', 'utf8', SKILL_ROOT / 'scripts/brain.py',
                 '--workspace', self.workspace, 'kb', 'context', '--task', 'reading'],
                env={**os.environ, 'CY_STATE_DIR': str(self.state), 'CY_UPDATE_CHECK': '0'})
            info = json.loads(output)
            self.assertEqual(('not_enabled', ''), (info['status'], info['tell_user']))
            self.assertIn('可选', info['next'])
