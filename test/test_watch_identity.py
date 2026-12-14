# -*- coding: utf-8 -*-
"""Watch mode must not reprocess an album it has already handled.

An album that needs preparing (.m4a converted, CUE split) is tagged from a
staging directory with a new random name on every scan. Watch mode remembered
albums by that path, so one that failed to match looked new on every poll and
was converted and searched for again every cycle, forever.
"""

import os
import sys
import unittest
from unittest.mock import MagicMock, patch

parentdir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(parentdir, 'src'))


class Identity(unittest.TestCase):

    def test_a_prepared_album_is_known_by_its_origin(self):
        from massmusictagger.__main__ import _unseen
        origins = {'/cache/staging/mmt-prep-aaa': '/incoming/Album'}
        first = _unseen(['/cache/staging/mmt-prep-aaa'], origins, set())
        self.assertEqual(first, [('/cache/staging/mmt-prep-aaa', '/incoming/Album')])
        seen = {ident for _, ident in first}
        # Next poll: same album, new staging directory.
        again = _unseen(['/cache/staging/mmt-prep-bbb'],
                        {'/cache/staging/mmt-prep-bbb': '/incoming/Album'}, seen)
        self.assertEqual(again, [])

    def test_an_unprepared_album_is_known_by_its_path(self):
        from massmusictagger.__main__ import _unseen
        self.assertEqual(_unseen(['/incoming/A/'], {}, {'/incoming/A'}), [])
        self.assertEqual(len(_unseen(['/incoming/B'], {}, {'/incoming/A'})), 1)


class SkipAvoidsPreparing(unittest.TestCase):

    def test_a_skipped_origin_is_not_prepared(self):
        import tempfile
        from massmusictagger.__main__ import _get_source_dirs
        from massmusictagger.core.files import PrepTask
        with tempfile.TemporaryDirectory() as tmp:
            album = os.path.join(tmp, 'Album')
            os.makedirs(album)
            task = MagicMock(spec=PrepTask)
            task.dirpath = album + '/'
            cfg = MagicMock()
            cfg.get.side_effect = lambda s, k, *a, **kw: {
                ('common', 'source_dir'): tmp, ('batch', 'id_file'): 'id.txt',
            }.get((s, k))
            cfg.has_option.return_value = True
            cfg.getboolean.return_value = True
            with patch('massmusictagger.core.files.FileUtils') as FU:
                FU.return_value.scan.return_value = ([album], [task])
                FU.return_value.prepare.return_value = ([], [])
                FU.return_value.walk_dir_tree.return_value = []
                dirs, _, _ = _get_source_dirs(cfg, tmp, skip={album})
            FU.return_value.prepare.assert_not_called()
            self.assertNotIn(album, dirs)


if __name__ == '__main__':
    unittest.main()
