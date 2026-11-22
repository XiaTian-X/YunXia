from pathlib import Path
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'tooling/src'))
from yunxia import latest
from yunxia.common import CatalogError, exclusive_guard, json_bytes, sha256


class LatestReleaseDirectory(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)/'sample'
        self.root.mkdir()
        self.target = self.root/'latest'
        self.old = self.package('1.0', b'old\n', body_name='text.txt')
        self.new = self.package('2.0', b'new\r\n')
        self.known = {sha256(self.old['manifest.json']), sha256(self.new['manifest.json'])}

    def package(self, version, content, aid='sample', *, body_name='LICENSE.txt'):
        files = {body_name: content, 'notes.md': b'notes\n'}
        manifest = {'agreement': {'agreement_id': aid, 'version': version, 'sha256': sha256(content)},
                    'files': {name: sha256(data) for name, data in files.items()}}
        return dict(files, **{'manifest.json': json_bytes(manifest)})

    def update(self, files):
        return latest.update_latest(self.target, files, self.known)

    def assert_package(self, files):
        self.assertEqual({p.name: p.read_bytes() for p in self.target.iterdir()}, files)

    def test_unregistered_manifest_cannot_create_latest(self):
        with self.assertRaises(CatalogError) as rejected:
            latest.update_latest(self.target, self.old, set())
        self.assertEqual(rejected.exception.code, 'LATEST_MANIFEST_INVALID')
        self.assertFalse(self.target.exists())

    def test_initial_update_replacement_and_withdrawal(self):
        self.assertFalse(self.update(None))
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertTrue(self.update(self.old))
        self.assert_package(self.old)
        self.assertFalse(self.update(self.old))
        self.assertTrue(self.update(self.new))
        self.assert_package(self.new)
        self.assertTrue(self.update(None))
        self.assertFalse(self.target.exists())
        self.assertEqual([p.name for p in self.root.iterdir()], ['.yunxia-latest.guard'])

    def test_preserves_unrelated_and_edited_directories_and_links(self):
        self.target.mkdir()
        with self.assertRaises(CatalogError):
            self.update(self.old)
        self.target.rmdir()
        self.update(self.old)
        path = self.target/'text.txt'
        path.write_text('hand edit')
        for desired in (self.new, None):
            with self.assertRaises(CatalogError):
                self.update(desired)
            self.assertEqual(path.read_text(), 'hand edit')
        path.write_bytes(self.old['text.txt'])
        (self.target/'extra').mkdir()
        with self.assertRaises(CatalogError):
            self.update(self.new)
        self.assertTrue((self.target/'extra').is_dir())
        (self.target/'extra').rmdir()
        path.unlink()
        outside = Path(self.temp.name)/'outside'
        outside.write_bytes(self.old['text.txt'])
        path.symlink_to(outside)
        with self.assertRaises(CatalogError):
            self.update(None)
        self.assertTrue(path.is_symlink())
        self.assertEqual(outside.read_bytes(), self.old['text.txt'])

    def test_another_agreements_release_cannot_be_replaced(self):
        wrong = self.package('1.0', b'old\n', 'another')
        latest.put_new_tree(self.target, wrong)
        self.known.add(sha256(wrong['manifest.json']))
        with self.assertRaises(CatalogError):
            self.update(self.new)
        self.assert_package(wrong)

    def test_special_file_and_oversized_journal_are_preserved(self):
        self.update(self.old)
        notice = self.target/'notes.md'
        notice.unlink()
        os.mkfifo(notice)
        with self.assertRaises(CatalogError):
            self.update(None)
        self.assertTrue(notice.is_fifo())
        notice.unlink()
        notice.write_bytes(self.old['notes.md'])
        journal = self.root/'.yunxia-latest-transaction.json'
        with journal.open('wb') as stream:
            stream.truncate(32 * 1024 * 1024)
        with self.assertRaises(CatalogError):
            self.update(self.new)
        self.assert_package(self.old)
        self.assertEqual(journal.stat().st_size, 32 * 1024 * 1024)

    def test_process_lock_serializes_updates(self):
        self.update(self.old)
        with exclusive_guard(self.root/'.yunxia-latest.guard'):
            with self.assertRaises(CatalogError) as err:
                self.update(self.new)
        self.assertEqual(err.exception.code, 'LATEST_LOCKED')
        self.assert_package(self.old)

    def test_interruption_after_move_recovers_before_next_update(self):
        self.update(self.old)
        with patch.object(latest, 'put_new_tree', side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.update(self.new)
        self.assert_package(self.old)
        self.assertTrue(self.update(self.new))
        self.assert_package(self.new)
        self.assertFalse((self.root/'.yunxia-latest-previous').exists())

    def test_hard_process_exit_after_move_is_recovered_on_retry(self):
        self.update(self.old)
        child = os.fork()
        if child == 0:
            try:
                with patch.object(latest, 'put_new_tree', side_effect=lambda *args: os._exit(42)):
                    self.update(self.new)
            finally:
                os._exit(1)
        _, status = os.waitpid(child, 0)
        self.assertEqual(os.waitstatus_to_exitcode(status), 42)
        self.assertFalse(self.target.exists())
        self.assertTrue(self.update(self.new))
        self.assert_package(self.new)

    def test_interruption_after_activation_can_resume_partial_cleanup(self):
        self.update(self.old)
        def interrupt(previous, hashes):
            (previous/'text.txt').unlink()
            raise KeyboardInterrupt()
        with patch.object(latest, '_discard_previous', side_effect=interrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.update(self.new)
        self.assert_package(self.new)
        self.update(self.new)
        self.assert_package(self.new)
        self.assertFalse((self.root/'.yunxia-latest-previous').exists())

    def test_withdrawal_cleanup_preserves_concurrent_changes(self):
        self.update(self.old)
        def interrupt(previous, hashes):
            (previous/'text.txt').write_text('changed after moving')
            raise KeyboardInterrupt()
        with patch.object(latest, '_discard_previous', side_effect=interrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.update(None)
        with self.assertRaises(CatalogError):
            self.update(None)
        self.assertEqual((self.target/'text.txt').read_text(), 'changed after moving')
        self.assertTrue((self.root/'.yunxia-latest-transaction.json').is_file())
