from __future__ import annotations

import importlib.util
import json
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path

import support  # noqa: F401  # must precede douyin_text: sets the runtime path and a guarded default workspace
from support import SKILL_ROOT


def load_packager():
    spec = importlib.util.spec_from_file_location("package_under_test", SKILL_ROOT / "scripts" / "package.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class PackageTests(unittest.TestCase):
    def test_repository_dist_is_allowed_and_never_reenters_next_package(self):
        with tempfile.TemporaryDirectory() as temp:
            copy = Path(temp) / "cy-charmyee"
            shutil.copytree(SKILL_ROOT, copy, ignore=shutil.ignore_patterns(".git", "dist", ".trash", ".scratch", "__pycache__"))
            package = load_packager()
            first = package.build(copy, copy / "dist", "8.0.0")
            Path(first["zip"]).with_suffix(".zip.sha256").write_text("old checksum")
            second = package.build(copy, copy / "dist", "8.0.1")
            with zipfile.ZipFile(second["zip"]) as archive:
                self.assertFalse(any("/dist/" in name or "/.trash/" in name for name in archive.namelist()))
            self.assertEqual(["cy-charmyee-windows-v8.0.1.zip"], [p.name for p in (copy / "dist").iterdir()])
            self.assertTrue(any(Path(p).suffix == ".sha256" for p in second["moved_to_trash"]))

    def test_migration_package_leaves_out_the_test_suite(self):
        with tempfile.TemporaryDirectory() as temp:
            copy = Path(temp) / "cy-charmyee"
            shutil.copytree(SKILL_ROOT, copy, ignore=shutil.ignore_patterns(".git", ".scratch", ".trash", "dist", "__pycache__"))
            (copy / "references/.DS_Store").write_bytes(b"Finder metadata")
            result = load_packager().build(copy, Path(temp) / "exports", "9.9.9")
            with zipfile.ZipFile(result["zip"]) as archive:
                names = archive.namelist()
                manifest = json.loads(archive.read("cy-charmyee/bundle.json"))
                self.assertEqual(['cy-charmyee/SKILL.md'], [n for n in names if Path(n).name.lower() == 'skill.md'])
                self.assertNotIn('cy-charmyee/references/.DS_Store', names)
                self.assertIn('cy-charmyee/scripts/invoke.sh', names)
                self.assertIn('cy-charmyee/scripts/mac.py', names)
                self.assertNotIn('skill_suite', manifest, 'v2.0 treats this field as mandatory sibling entrypoints')
                routes = json.loads(archive.read('cy-charmyee/assets/skill-suite.json'))
                self.assertEqual(routes, manifest['skill_routes'])
                self.assertEqual(6, len(routes['members']))
                for route in routes['members']:
                    self.assertIn('cy-charmyee/' + route['source'], names)
                retired = {'asr.py', 'credentials.py', 'credential_dialog.py', 'local_asr.py',
                           'local_asr_worker.py', 'models.json', 'silero_vad.onnx', '配置豆包.cmd', '配置豆包旧版.cmd'}
                self.assertFalse({Path(k).name for k in names} & retired)
                self.assertIn('cy-charmyee/scripts/runtime/douyin_text/listen.py', names)
                deps = archive.read('cy-charmyee/scripts/runtime/requirements.lock.txt')
                self.assertNotIn(b'sherpa-onnx', deps)
                self.assertNotIn(b'numpy', deps)
        self.assertIn("cy-charmyee/scripts/brain.py", names)
        self.assertNotIn('assets/silero_vad.onnx', manifest['file_sha256'])
        self.assertFalse([name for name in names if name.startswith("cy-charmyee/tests/")])
        self.assertFalse([name for name in manifest["file_sha256"] if name.startswith("tests/")])

    def test_multiple_discovery_files_and_broken_module_routes_cannot_ship(self):
        package = load_packager()
        files = package.collect(SKILL_ROOT)
        for extra in ('skills/cy-analyze/SKILL.md', 'references/skill.md'):
            with self.subTest(extra=extra), self.assertRaisesRegex(ValueError, 'Only cy-charmyee'):
                package.make_manifest(SKILL_ROOT, '2.0.0', {**files, extra: b'duplicate'})
        catalog = 'assets/skill-suite.json'
        for change in ({'name': 'cy-write'}, {'source': 'references/missing.md'}, {'source': '../SKILL.md'}):
            routes = json.loads(files[catalog])
            routes['members'][0].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                package.make_manifest(SKILL_ROOT, '2.0.0', {**files, catalog: json.dumps(routes).encode()})
