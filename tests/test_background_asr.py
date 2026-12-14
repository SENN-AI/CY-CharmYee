import os
from types import SimpleNamespace
from unittest.mock import Mock, patch

from support import WorkspaceCase, read_json, write_json
from douyin_text import common


class JsonWriteTests(WorkspaceCase):
    def clock(self):
        ticks, delays = [0.0], []

        def sleep(delay):
            delays.append(delay)
            ticks[0] += delay

        return SimpleNamespace(monotonic=lambda: ticks[0], sleep=sleep), delays

    def test_windows_permission_errors_retry_then_atomically_replace(self):
        path = self.root / 'state.json'
        write_json(path, {'old': True})
        replace = Mock(side_effect=[PermissionError('占用'), PermissionError('占用'), None])
        actual_replace = os.replace

        def attempt(source, target):
            replace(source, target)
            actual_replace(source, target)

        clock, delays = self.clock()
        with patch.object(common, 'os', SimpleNamespace(name='nt', replace=attempt)), patch.object(common, 'time', clock):
            write_json(path, {'new': True})
        self.assertEqual(3, replace.call_count)
        self.assertEqual([.02, .04], delays)
        self.assertEqual({'new': True}, read_json(path))
        self.assertEqual([], list(self.root.glob('*.tmp')))

    def test_windows_persistent_denial_is_bounded_and_cleans_temporary(self):
        path = self.root / 'state.json'
        write_json(path, {'old': True})
        clock, delays = self.clock()
        replace = Mock(side_effect=PermissionError('持续占用'))
        with patch.object(common, 'os', SimpleNamespace(name='nt', replace=replace)), patch.object(common, 'time', clock):
            with self.assertRaisesRegex(PermissionError, '持续占用'):
                write_json(path, {'new': True})
        self.assertGreater(replace.call_count, 1)
        self.assertLessEqual(sum(delays), 2.0)
        self.assertAlmostEqual(2.0, sum(delays))
        self.assertTrue(all(a <= b for a, b in zip(delays[:-2], delays[1:-1])))
        self.assertEqual({'old': True}, read_json(path))
        self.assertEqual([], list(self.root.glob('*.tmp')))

    def test_non_windows_permission_error_and_other_errors_do_not_retry(self):
        for platform, error in [('posix', PermissionError('拒绝')), ('nt', OSError('磁盘失败'))]:
            with self.subTest(platform=platform, error=error):
                clock, delays = self.clock()
                replace = Mock(side_effect=error)
                with patch.object(common, 'os', SimpleNamespace(name=platform, replace=replace)), patch.object(common, 'time', clock):
                    with self.assertRaises(type(error)):
                        write_json(self.root / 'failed.json', {})
                self.assertEqual(1, replace.call_count)
                self.assertEqual([], delays)
                self.assertEqual([], list(self.root.glob('*.tmp')))

    def test_serialization_failure_also_cleans_temporary(self):
        with self.assertRaises(TypeError):
            write_json(self.root / 'invalid.json', {'invalid': object()})
        self.assertEqual([], list(self.root.glob('*.tmp')))

