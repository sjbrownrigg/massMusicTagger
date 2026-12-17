# -*- coding: utf-8 -*-
"""A preparation that fails must not leave anything behind, and must not
be retried every poll.

Seen on a live server (2026-12-15..17): two multi-disc CUE albums failed to
prepare every 50 seconds for a day and a half. Each attempt decoded or copied
a disc image into a new ``mmt-prep-*`` staging directory and then failed
without removing it, so the staging area grew by roughly a gigabyte a minute
until the disk was full, mkdtemp itself raised, the watcher died and the
startup sweep cleared it all -- taking a Minecraft server on the same disk
down with it, every few hours.

Three faults, one test class each:
  1. the failed attempt's directory was never removed;
  2. watch mode tried the same album again on every poll;
  3. the failure itself: a one-track sheet in a multi-disc set wrote
     ``01.flac`` where the tagger looked for ``1-01.flac``.
"""

import os
import sys
import tempfile
import unittest
from unittest.mock import patch

parentdir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(parentdir, 'src'))


class _Options:
    forceUpdate = False
    releaseid = None
    dry_run = False


def _fileutils():
    from massmusictagger.core.files import FileUtils
    from massmusictagger.core.tagger_config import TaggerConfig
    from massmusictagger import roots
    cfg = TaggerConfig(os.path.join(roots.BUNDLED_CONF, 'config_sample.yaml'))
    return FileUtils(cfg, _Options())


def _task(origin, kind='cue', files=('a.cue',)):
    from massmusictagger.core.files import PrepTask
    return PrepTask(origin, kind, list(files))


class FailedPreparationLeavesNothingBehind(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.origin = os.path.join(self._tmp.name, 'incoming', 'Album')
        self.staging = os.path.join(self._tmp.name, 'staging')
        os.makedirs(self.origin)
        os.makedirs(self.staging)
        open(os.path.join(self.origin, 'image.flac'), 'wb').write(b'x' * 64)

    def _prepare(self, fake_split):
        fu = _fileutils()

        def fake(dirpath, files, outdir=None):
            # What a real attempt does before it fails: write into outdir.
            open(os.path.join(outdir, 'partial.flac'), 'wb').write(b'x' * 1024)
            return fake_split()

        with patch.object(fu, '_processCueFiles', side_effect=fake):
            return fu.prepare([_task(self.origin)], staging_root=self.staging)

    def test_a_returned_failure_removes_its_directory(self):
        prepared, failed = self._prepare(lambda: 1)
        self.assertEqual((prepared, len(failed)), ([], 1))
        self.assertEqual(os.listdir(self.staging), [])

    def test_a_raised_failure_removes_its_directory(self):
        def boom():
            raise FileNotFoundError(2, 'No such file or directory')
        prepared, failed = self._prepare(boom)
        self.assertEqual((prepared, len(failed)), ([], 1))
        self.assertEqual(os.listdir(self.staging), [])

    def test_a_success_keeps_its_directory(self):
        """The processor needs it, and removes it when the album is done."""
        prepared, failed = self._prepare(lambda: 0)
        self.assertEqual((len(prepared), failed), (1, []))
        self.assertTrue(os.path.isdir(prepared[0].outdir))
        self.assertEqual(len(os.listdir(self.staging)), 1)

    def test_the_source_is_never_removed(self):
        """With no staging configured the 'outdir' is the source itself."""
        fu = _fileutils()
        with patch.object(fu, '_processCueFiles', return_value=1):
            fu.prepare([_task(self.origin)], staging_root='')
        self.assertTrue(os.path.isfile(os.path.join(self.origin, 'image.flac')))

    def test_only_directories_with_our_prefix_are_removed(self):
        from massmusictagger.core.files import FileUtils
        other = os.path.join(self.staging, 'something-else')
        os.makedirs(other)
        FileUtils._discard_prep_outdir(other, self.origin)
        self.assertTrue(os.path.isdir(other))

    def test_a_full_disk_at_mkdtemp_does_not_kill_the_run(self):
        fu = _fileutils()
        with patch.object(fu, '_prep_outdir',
                          side_effect=OSError(28, 'No space left on device')):
            prepared, failed = fu.prepare([_task(self.origin)],
                                          staging_root=self.staging)
        self.assertEqual((prepared, len(failed)), ([], 1))


class WatchModeDoesNotRetryEveryPoll(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.album = os.path.join(self._tmp.name, 'Album')
        os.makedirs(self.album)
        open(os.path.join(self.album, 'image.flac'), 'wb').write(b'x' * 8)

    def _retry(self, seconds=100):
        from massmusictagger.__main__ import _PrepRetry
        return _PrepRetry(retry_seconds=seconds)

    def test_a_failed_album_is_skipped_until_the_wait_is_over(self):
        r = self._retry(100)
        self.assertEqual(r.record({self.album}, now=0), [self.album])
        self.assertEqual(r.skip(now=1), {self.album})
        self.assertEqual(r.skip(now=99), {self.album})
        self.assertEqual(r.skip(now=101), set())

    def test_it_is_tried_again_when_its_folder_changes(self):
        r = self._retry(100)
        r.record({self.album}, now=0)
        self.assertEqual(r.skip(now=1), {self.album})
        open(os.path.join(self.album, 'fixed.cue'), 'w').write('FILE')
        self.assertEqual(r.skip(now=2), set())

    def test_only_the_first_failure_is_reported(self):
        r = self._retry(100)
        self.assertEqual(r.record({self.album}, now=0), [self.album])
        self.assertEqual(r.skip(now=101), set())
        # Tried again after the wait, failed again: reported again, once.
        self.assertEqual(r.record({self.album}, now=101), [self.album])
        self.assertEqual(r.record({self.album}, now=102), [])

    def test_get_source_dirs_reports_what_failed(self):
        import inspect
        from massmusictagger import __main__ as mmt_main
        self.assertIn('failed_prep',
                      inspect.signature(mmt_main._get_source_dirs).parameters)
        src = inspect.getsource(mmt_main._get_source_dirs)
        self.assertIn('failed_prep.update(unprepared)', src)


class MultiDiscSingleTrackSheets(unittest.TestCase):
    """One image per disc, one track per sheet: the failing Ka-Spel case."""

    CUE = ('PERFORMER "Artist"\nTITLE "Album"\n'
           'FILE "{img}" WAVE\n  TRACK 01 AUDIO\n    TITLE "T"\n'
           '    INDEX 01 00:00:00\n')

    def _album(self, tmp, discs):
        album = os.path.join(tmp, 'album')
        os.makedirs(album)
        for n in range(1, discs + 1):
            img = 'disc%d.flac' % n
            open(os.path.join(album, img), 'wb').write(b'x' * 64)
            open(os.path.join(album, 'disc%d.cue' % n), 'w').write(
                self.CUE.format(img=img))
        return album

    def _run(self, discs):
        fu = _fileutils()
        tmp = tempfile.mkdtemp()
        self.addCleanup(__import__('shutil').rmtree, tmp, True)
        album = self._album(tmp, discs)
        out = os.path.join(tmp, 'out')
        os.makedirs(out)
        seen = []
        with patch.object(fu, '_tagFiles',
                          side_effect=lambda cue, outdir=None: seen.append(
                              cue.discnumber)):
            rc = fu._processCueFiles(
                album, sorted(f for f in os.listdir(album) if f.endswith('.cue')),
                outdir=out)
        found = sorted(os.path.relpath(os.path.join(d, f), out)
                       for d, _, fs in os.walk(out) for f in fs)
        return rc, found

    def test_two_discs_are_named_the_way_the_tagger_looks_for_them(self):
        rc, found = self._run(2)
        self.assertEqual(rc, 0)
        self.assertEqual(found, [os.path.join('cd1', '1-01.flac'),
                                 os.path.join('cd2', '2-01.flac')])

    def test_one_disc_keeps_the_plain_name(self):
        rc, found = self._run(1)
        self.assertEqual(rc, 0)
        self.assertEqual(found, ['01.flac'])

    def test_writer_and_reader_agree_on_every_name(self):
        from massmusictagger.core.files import FileUtils
        from types import SimpleNamespace as NS
        multi = NS(discnumber='2')
        single = NS(discnumber=None)
        self.assertEqual(FileUtils._cue_track_filename(multi, 7), '2-07.flac')
        self.assertEqual(FileUtils._cue_track_filename(single, 7), '07.flac')


if __name__ == '__main__':
    unittest.main()
