import hashlib
from pathlib import Path
from unittest.mock import patch

from support import WorkspaceCase
from douyin_text import lexicon


class FrequencyCacheTests(WorkspaceCase):
    def test_multiple_lookups_share_one_verified_read(self):
        data = '直接 1000 d\n元气 100 n\n承意 1 nz\n'.encode()
        path = self.root / 'dict.txt'
        path.write_bytes(data)
        spec = {'id': 'jieba', 'version': 'fixture', 'revision': 'fixed',
                'files': [{'category': 'general', 'path': 'dict.txt', 'size': len(data),
                           'sha256': hashlib.sha256(data).hexdigest()}]}
        read_bytes = Path.read_bytes
        reads = []
        def read(p):
            if p == path:
                reads.append(p)
            return read_bytes(p)
        with patch.object(lexicon, 'general_manifest', return_value=spec), \
             patch.object(lexicon, 'public_folder', return_value=self.root), \
             patch.object(lexicon.general_frequencies, '_cache', {}, create=True), \
             patch.object(Path, 'read_bytes', read):
            for _ in range(2):
                lexicon.general_frequencies()
            self.assertEqual([path], reads)
            freq, status = lexicon.general_frequencies()
            self.assertTrue(status['ready'])
            self.assertEqual(1000, freq['直接'])
            with self.assertRaises(TypeError):
                freq['直接'] = 0
            updated = data.replace(b'1000', b'2000')
            path.write_bytes(updated)
            spec['files'][0]['sha256'] = hashlib.sha256(updated).hexdigest()
            self.assertEqual(2000, lexicon.general_frequencies()[0]['直接'])
            self.assertEqual([path, path], reads)

    def test_bad_dictionary_hash_is_not_cached(self):
        path = self.root / 'dict.txt'
        path.write_text('错误 2 n\n', encoding='utf-8')
        data = '正确 2 n\n'.encode()
        spec = {'id': 'jieba', 'version': 'fixture', 'revision': 'fixed',
                'files': [{'category': 'general', 'path': 'dict.txt', 'size': len(data),
                           'sha256': hashlib.sha256(data).hexdigest()}]}
        with patch.object(lexicon, 'general_manifest', return_value=spec), \
             patch.object(lexicon, 'public_folder', return_value=self.root), \
             patch.object(lexicon.general_frequencies, '_cache', {}, create=True):
            self.assertFalse(lexicon.general_frequencies()[1]['ready'])
            path.write_bytes(data)
            self.assertEqual({'正确': 2}, lexicon.general_frequencies()[0])


if __name__ == '__main__':
    import unittest
    unittest.main()
