# -*- coding: utf-8 -*-
"""A release that lists one disc, against a rip in several disc folders.

The Orb's Adventures Beyond The Ultraworld (Deluxe) arrived as four disc
folders of 5, 5, 7 and 6 files. The only Discogs release whose track total
matches lists all 23 on one disc. MMT tagged "Disc 1" against 23 tracks, skipped
the other three folders and failed with "number of audio files (5) does not
match number of tracks (23)" -- for a release whose total was right.

Layout is weighed when candidates are ranked, so a release with the right discs
outranks this one. When this is the release that was chosen, and the folders'
audio adds up to its track total, they are read in order as one sequence, and
the tracks are commented to say so. A total that does not add up still skips
the surplus folders, as before.
"""

import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

parentdir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(parentdir, 'src'))


def _tracks(n):
    return [SimpleNamespace(orig_file=None, full_path=None) for _ in range(n)]


def _utils(tmp, layout, discs):
    from massmusictagger.core.taggerutils import TaggerUtils
    for folder, n in layout.items():
        os.makedirs(os.path.join(tmp, folder))
        for i in range(1, n + 1):
            open(os.path.join(tmp, folder, '%02d. T.flac' % i), 'wb').write(b'\0')
    open(os.path.join(tmp, 'cover.jpg'), 'wb').write(b'\0')
    tu = object.__new__(TaggerUtils)
    tu.config = SimpleNamespace()
    tu.album = SimpleNamespace(
        sourcedir=tmp, target_dir=tmp, copy_files=[], notes='Release notes.',
        has_multi_disc=len(discs) > 1,
        discs=[SimpleNamespace(discnumber=i + 1, tracks=_tracks(n),
                               sourcedir=None, copy_files=[])
               for i, n in enumerate(discs)])
    return tu


class FlattenDiscFolders(unittest.TestCase):

    def run_it(self, layout, discs):
        with tempfile.TemporaryDirectory() as tmp, \
                patch('massmusictagger.core.taggerutils.ignored_source_dirs',
                      return_value=set()), \
                patch('massmusictagger.core.taggerutils.TaggerUtils.'
                      '_set_target_discs_and_tracks'):
            tu = _utils(tmp, layout, discs)
            err = None
            try:
                tu._get_target_list()
            except Exception as e:     # noqa: BLE001 - the test reports it
                err = e
            return tu.album, err

    def test_four_folders_read_as_one_disc_when_the_total_matches(self):
        album, err = self.run_it(
            {'Disc 1': 5, 'Disc 2': 5, 'Disc 3': 7, 'Disc 4': 6}, [23])
        self.assertIsNone(err)
        tracks = album.discs[0].tracks
        order = [os.path.relpath(t.full_path, album.sourcedir) for t in tracks]
        self.assertEqual(len(order), 23)
        self.assertEqual(order[0], os.path.join('Disc 1', '01. T.flac'))
        self.assertEqual(order[5], os.path.join('Disc 2', '01. T.flac'))
        self.assertEqual(order[22], os.path.join('Disc 4', '06. T.flac'))
        self.assertIsNone(album.discs[0].sourcedir)

    def test_the_album_says_what_was_done(self):
        album, _ = self.run_it(
            {'Disc 1': 5, 'Disc 2': 5, 'Disc 3': 7, 'Disc 4': 6}, [23])
        self.assertIn('Release notes.', album.notes)
        self.assertIn('5 + 5 + 7 + 6', album.notes)
        self.assertIn('4 disc folders', album.notes)

    def test_folders_are_not_copied_as_files(self):
        album, _ = self.run_it(
            {'Disc 1': 5, 'Disc 2': 5, 'Disc 3': 7, 'Disc 4': 6}, [23])
        self.assertEqual(album.discs[0].copy_files, ['cover.jpg'])
        self.assertFalse([f for f in album.discs[0].copy_files
                          if f.startswith('Disc')])

    def test_the_files_can_be_copied_from_their_folders(self):
        """The first live run found every file present but unreachable: the
        copy step looked for them at the album root."""
        from massmusictagger.core.taggerutils import FileHandler
        with tempfile.TemporaryDirectory() as tmp, \
                tempfile.TemporaryDirectory() as out, \
                patch('massmusictagger.core.taggerutils.ignored_source_dirs',
                      return_value=set()), \
                patch('massmusictagger.core.taggerutils.TaggerUtils.'
                      '_set_target_discs_and_tracks'):
            tu = _utils(tmp, {'Disc 1': 2, 'Disc 2': 3}, [5])
            tu._get_target_list()
            tu.album.target_dir = out
            for i, t in enumerate(tu.album.discs[0].tracks, 1):
                t.new_file = '%02d.flac' % i
            tu.album.discs[0].target_dir = None
            fh = object.__new__(FileHandler)
            fh.album = tu.album
            fh.copy_files()
            self.assertEqual(sorted(os.listdir(out)),
                             ['01.flac', '02.flac', '03.flac', '04.flac', '05.flac'])

    def test_a_total_that_does_not_add_up_is_still_refused(self):
        album, err = self.run_it(
            {'Disc 1': 5, 'Disc 2': 5, 'Disc 3': 7, 'Disc 4': 6}, [20])
        self.assertIsNotNone(err)
        self.assertEqual(album.notes, 'Release notes.')

    def test_matching_layouts_are_untouched(self):
        album, err = self.run_it({'Disc 1': 5, 'Disc 2': 5}, [5, 5])
        self.assertIsNone(err)
        self.assertEqual(album.notes, 'Release notes.')
        self.assertEqual(album.discs[1].sourcedir, 'Disc 2')


if __name__ == '__main__':
    unittest.main()
