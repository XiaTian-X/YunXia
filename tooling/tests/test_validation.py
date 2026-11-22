"""Repository checks never traverse document links into external file contents."""
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tooling/src'))
from yunxia.validation import check
from support import add_protocol, copy_tool


class CheckIsolation(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name).resolve()
        self.root=copy_tool(self.base/'tool')
        self.outside=self.base/'external';self.outside.mkdir()
        (self.outside/'private.md').write_text('Fixture outside the checked repository.\n')
        (self.outside/'private.json').write_text('not a public toolchain document')
        original=Path.read_text
        def restricted_read(path,*args,**kwargs):
            if path.resolve().is_relative_to(self.outside):
                raise AssertionError('External file was read through a repository symlink')
            return original(path,*args,**kwargs)
        guard=patch.object(Path,'read_text',restricted_read)
        guard.start();self.addCleanup(guard.stop)

    def assert_rejected(self,root,name,scope):
        result=check(root,scope=scope)
        self.assertFalse(result['valid'])
        self.assertIn({'code':'SOURCE_SYMLINK','path':name},result['errors'])

    def test_root_documents_are_rejected_without_reading_external_targets(self):
        for name in ('README.md','AGENTS.md','CHANGELOG.md'):
            with self.subTest(name=name):
                path=self.root/name;path.symlink_to(self.outside/'private.md')
                self.assert_rejected(self.root,name,'tool')
                path.unlink()

    def test_document_directory_is_rejected_before_external_traversal(self):
        for root,scope in ((self.root,'tool'),(self.root/'repositories/Fixture-Agreements','protocol')):
            with self.subTest(scope=scope):
                (root/'docs').symlink_to(self.outside,target_is_directory=True)
                self.assert_rejected(root,'docs',scope)

    def test_toolchain_link_is_rejected_before_parsing_target(self):
        root=self.root/'repositories/Fixture-Agreements'
        (root/'toolchain.lock.json').symlink_to(self.outside/'private.json')
        self.assert_rejected(root,'toolchain.lock.json','protocol')

    def test_protocol_workspace_must_be_ignored_before_any_files_are_staged(self):
        self.assertTrue(check(self.root)['valid'])
        (self.root/'.gitignore').write_text('/dist/\n.yunxia-*\n')
        result=check(self.root)
        self.assertFalse(result['valid'])
        self.assertIn({'code':'NESTED_REPOSITORY_NOT_IGNORED','path':'repositories/'},result['errors'])

    def assert_latest_error(self, root, aid):
        result = check(root, scope='protocol')
        self.assertFalse(result['valid'])
        self.assertEqual(result['errors'], [{'code': 'LATEST_SYNC_REQUIRED', 'path': f'agreements/{aid}/latest',
                                           'retry': {'action': 'sync-latest', 'agreement_id': aid}}])

    def test_draft_only_latest_must_be_absent_even_if_empty_or_a_broken_link(self):
        root = self.root/'repositories/Fixture-Agreements'
        latest = root/'agreements/yunxia-license/latest'
        self.assertTrue(check(root, scope='protocol')['valid'])
        latest.mkdir()
        self.assert_latest_error(root, 'yunxia-license')
        latest.rmdir()
        latest.symlink_to(self.outside/'missing')
        self.assert_latest_error(root, 'yunxia-license')
        self.assertTrue(latest.is_symlink())

    def test_latest_must_exactly_match_completed_delivery_and_check_is_read_only(self):
        root = self.root/'repositories/Fixture-Agreements'
        # A real completed release dating from before the latest mirror was generated.
        with patch('yunxia.publication.sync_after_decision', side_effect=lambda root, aid, result: result):
            add_protocol(root, released=True)
        latest = root/'agreements/fixture/latest'
        delivery = root.parent/(root.name + '-delivery-fixture-1.0.0')
        receipt_path = root/'registry/fixture/1.0.0.json'
        receipt = receipt_path.read_bytes()
        self.assert_latest_error(root, 'fixture')
        self.assertFalse(latest.exists())
        shutil.copytree(delivery, latest)
        self.assertTrue(check(root, scope='protocol')['valid'])
        journal = latest.parent/'.yunxia-latest-transaction.json'
        journal.write_bytes(b'unfinished transaction')
        self.assert_latest_error(root, 'fixture')
        self.assertEqual(journal.read_bytes(), b'unfinished transaction')
        journal.unlink()
        previous = latest.parent/'.yunxia-latest-previous'
        previous.mkdir()
        (previous/'private.md').write_bytes(b'\xff')
        self.assert_latest_error(root, 'fixture')
        self.assertEqual((previous/'private.md').read_bytes(), b'\xff')
        shutil.rmtree(previous)
        extra = latest/'unrelated.md'
        extra.write_bytes(b'\xff')
        self.assert_latest_error(root, 'fixture')
        self.assertEqual(extra.read_bytes(), b'\xff')
        extra.unlink()
        body = latest/'LICENSE.txt'
        body.write_bytes(b'x' * body.stat().st_size)
        self.assert_latest_error(root, 'fixture')
        self.assertNotEqual(body.read_bytes(), (delivery/'LICENSE.txt').read_bytes())
        body.unlink()
        body.symlink_to(delivery/'LICENSE.txt')
        self.assert_latest_error(root, 'fixture')
        self.assertTrue(body.is_symlink())
        self.assertEqual(receipt_path.read_bytes(), receipt)


if __name__=='__main__':unittest.main()
