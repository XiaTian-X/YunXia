"""Formal dates, first-delivery evidence and retries in isolated repositories."""
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from yunxia import calendar_versions, gitstore, lifecycle as life, publication
from yunxia.catalog import Catalog
from yunxia.common import CatalogError, json_bytes
from yunxia.github import GitHub
from support import approve, git_commit
from test_publication import FakeGitHub


class CalendarGitHub(FakeGitHub):
    def __init__(self):
        super().__init__()
        self.tag_objects = {}

    def ensure_annotated_tag(self, root, tag, commit, *, create):
        oid = gitstore.run(root, ['rev-parse','refs/tags/'+tag+'^{tag}']).stdout.decode().strip()
        if tag not in self.tags and create:
            self.tags[tag] = commit
            self.tag_objects[tag] = oid
        if self.tags.get(tag) != commit or self.tag_objects.get(tag) != oid:
            raise CatalogError('PUBLICATION_TAG_CONFLICT', [tag])

    def upload(self, tag, name, content):
        self.uploaded_at = calendar_versions.now().isoformat()
        super().upload(tag, name, content)

    def assets(self, release):
        return [dict(asset, state='uploaded', created_at=self.uploaded_at, updated_at=self.uploaded_at)
                for asset in super().assets(release)]

    def publish(self, release):
        self.current['published_at'] = calendar_versions.now().isoformat()
        return super().publish(release)


class CalendarPublications(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / 'repo'
        self.target = self.root.parent / 'delivery'
        subprocess.run(['git','init','-q',str(self.root)], check=True)
        for key, value in [('user.name','Fixture'), ('user.email','fixture@example.test'),
                           ('commit.gpgsign','false'), ('core.hooksPath','/dev/null')]:
            gitstore.run(self.root, ['config', key, value])
        gitstore.run(self.root, ['remote','add','origin','https://github.com/fixture/repository.git'])
        (self.root/'.gitignore').write_text('.yunxia-*\n')
        (self.root/'repository.json').write_bytes(json_bytes({
            'format_version': 1, 'repository_id': 'fixture', 'migration': None,
            'versioning': 'calendar-shanghai-v1',
        }))
        self.clock = datetime.fromisoformat('2026-11-22T15:58:00+00:00')
        mock = patch.object(calendar_versions, 'now', side_effect=lambda: self.clock)
        mock.start()
        self.addCleanup(mock.stop)
        life.create(self.root, 'fixture', 'Fixture', 'Test only', b'Text with exact bytes.\n', 'auto')
        approve(self.root,'fixture')
        self.candidate = self.freeze('First notes')
        self.backend = CalendarGitHub()

    def freeze(self, notes):
        ref = life.freeze(self.root, 'fixture', None, notes)['frozen']
        candidate = Catalog(self.root).resolve(ref)
        self.decision = {'date':'2026-11-22', 'confirmed_by':'Fixture', 'basis':'Test only',
                         'candidate_sha256':candidate['_package_sha256']}
        return ref['version']

    def prepare(self, version=None, *, github=False):
        return life.prepare_publication(self.root, 'fixture', self.candidate, version, self.target,
                                        self.decision, 'fixture/repository' if github else None)

    def publish(self, version=None):
        return life.publish(self.root, 'fixture', self.candidate, version, self.target, self.decision)

    def push(self):
        commit = git_commit(self.root)
        catalog = Catalog(self.root)
        for rel in catalog.inputs:
            self.backend.pushed[(commit, rel)] = gitstore.read_blob(self.root, commit, rel)
        for entry in catalog.entries:
            self.backend.sources.add(entry['source']['commit'])
            if entry['status'] == 'candidate':
                self.backend.ensure_annotated_tag(self.root, entry['source']['tag'],
                                                  entry['source']['commit'], create=True)

    def github(self):
        return life.publish_github(self.root, 'fixture', self.candidate, None, 'fixture/repository',
                                   self.decision, self.backend)

    def record(self, version):
        return json.loads((self.root / 'registry/fixture' / (version + '.json')).read_bytes())

    def freeze_guide_as_older_tool(self):
        guide = self.root / 'agreements/fixture/adoption.md'
        guide.write_bytes('采用示例'.encode('gb18030'))
        # Prior tools froze this file by digest without decoding its contents.
        with patch.object(life, 'validate_text'):
            approve(self.root, 'fixture')
            self.candidate = self.freeze('Historical candidate with an unreadable guide')
        guide.write_text('Corrected guide for the next candidate.\n', encoding='utf-8')
        git_commit(self.root)

    def test_old_guide_blocks_new_intent_and_local_delivery_but_allows_receipt_recovery(self):
        self.freeze_guide_as_older_tool()
        for github in (False, True):
            with self.subTest(github=github), self.assertRaisesRegex(CatalogError, 'PUBLICATION_GUIDE_INVALID'):
                self.prepare(github=github)
        self.assertIsNone(gitstore.tag_commit(self.root, 'fixture/v2026.11.22'))
        with patch.object(publication, '_check_delivery_guide'):
            self.prepare()
        with self.assertRaisesRegex(CatalogError, 'PUBLICATION_GUIDE_INVALID'):
            self.publish()
        self.assertFalse(self.target.exists())
        with patch.object(publication, '_check_delivery_guide'), \
                patch.object(publication, '_complete', side_effect=CatalogError('INTERRUPTED')):
            with self.assertRaisesRegex(CatalogError, 'INTERRUPTED'):
                self.publish()
        self.assertEqual(self.publish()['released']['version'], '2026.11.22')
        self.assertEqual((self.target / 'adoption.md').read_bytes(), '采用示例'.encode('gb18030'))

    def test_old_guide_blocks_first_github_publication_but_allows_verifying_public_release(self):
        self.freeze_guide_as_older_tool()
        with patch.object(publication, '_check_delivery_guide'):
            self.prepare(github=True)
        self.push()
        with self.assertRaisesRegex(CatalogError, 'PUBLICATION_GUIDE_INVALID'):
            self.github()
        self.assertIsNone(self.backend.current)
        self.assertNotIn('fixture/v2026.11.22', self.backend.tags)
        with patch.object(publication, '_check_delivery_guide'), \
                patch.object(self.backend, 'download_public', side_effect=CatalogError('OFFLINE')):
            with self.assertRaisesRegex(CatalogError, 'OFFLINE'):
                self.github()
        self.assertEqual(self.github()['released']['version'], '2026.11.22')
        self.assertEqual(self.backend.published, 1)

    def test_candidate_date_is_independent_and_daily_formal_number_stays_occupied(self):
        self.clock = datetime.fromisoformat('2026-11-23T16:00:00+00:00')
        result = self.publish()
        self.assertEqual(result['released']['version'], '2026.11.24')
        self.assertEqual(result['latest'], result['released'])
        self.assertEqual((self.target/'LICENSE.md').read_bytes(), b'Text with exact bytes.\n')
        self.assertEqual(self.publish(), result)
        life.withdraw(self.root, 'fixture', '2026.11.24',
                      {'date':'2026-11-24','confirmed_by':'Fixture','reason':'Fixture withdrawal'})
        with self.assertRaisesRegex(CatalogError, 'PUBLICATION_WITHDRAWN'):
            self.publish()
        self.candidate = self.freeze('Different notes for another revision')
        with self.assertRaisesRegex(CatalogError, 'PUBLICATION_INTENT_CONFLICT'):
            self.publish()
        self.assertFalse((self.root/'agreements/fixture/latest').exists())

    def test_prepared_text_txt_delivery_keeps_frozen_files_after_markdown_migration(self):
        self.check_prepared_plaintext_delivery('text.txt')

    def test_prepared_license_txt_delivery_keeps_frozen_files_after_markdown_migration(self):
        self.check_prepared_plaintext_delivery('LICENSE.txt')

    def check_prepared_plaintext_delivery(self, old_name):
        working = self.root / 'agreements/fixture'
        guide = working / 'adoption.md'
        old_guide = f'[License]({old_name})\n'.encode()
        (working / 'LICENSE.md').rename(working / old_name)
        guide.write_bytes(old_guide)
        approve(self.root, 'fixture')
        self.candidate = self.freeze('Fixture using the legacy package layout')
        self.prepare()
        prepared = self.record('2026.11.22')

        (working / old_name).rename(working / 'LICENSE.md')
        (working / 'LICENSE.md').write_bytes(b'# New terms\n\n## Definitions\n')
        guide.write_bytes(b'[Definitions](LICENSE.md#definitions)\n')
        git_commit(self.root, 'Switch the working license filename')
        result = self.publish()
        self.assertEqual(self.publish(), result)
        self.assertEqual(self.record('2026.11.22')['files'], prepared['files'])
        for package in (self.target, working / 'latest'):
            self.assertEqual((package / old_name).read_bytes(), b'Text with exact bytes.\n')
            self.assertEqual((package / 'adoption.md').read_bytes(), old_guide)
            self.assertFalse((package / 'LICENSE.md').exists())

    def test_linked_checkouts_reuse_one_withdrawal_and_can_merge(self):
        version = self.publish()['released']['version']
        git_commit(self.root, 'Fictional completion')
        peer = self.root.parent / 'peer-withdraw'
        gitstore.run(self.root, ['worktree', 'add', '-q', '-b', 'peer-withdraw', str(peer), 'HEAD'])
        decision = {'date': '2026-11-22', 'confirmed_by': 'Fixture', 'reason': 'Withdraw fixture'}
        record = peer / 'registry' / 'fixture' / (version + '.json')
        original = record.read_bytes()
        with publication._delivery_guard(self.root, 'fixture'):
            with self.assertRaisesRegex(CatalogError, 'MAINTENANCE_LOCKED'):
                life.withdraw(peer, 'fixture', version, decision)
        life.withdraw(self.root, 'fixture', version, decision)
        first = git_commit(self.root, 'Withdraw fixture')
        metadata = peer / 'agreements/fixture/agreement.json'
        original_metadata = metadata.read_bytes()
        with self.assertRaisesRegex(CatalogError, 'RECOMMENDATION_REQUIRES_RELEASE'):
            life.recommend(peer, 'fixture', version, 'Stale branch recommendation')
        self.assertEqual(metadata.read_bytes(), original_metadata)
        with self.assertRaisesRegex(CatalogError, 'WITHDRAWAL_ALREADY_RECORDED'):
            life.withdraw(peer, 'fixture', version, dict(decision, reason='Conflicting decision'))
        self.assertEqual(record.read_bytes(), original)
        mirror = peer / 'agreements/fixture/latest'
        mirror.rename(self.root.parent / 'removed-fixture-mirror')
        with self.assertRaisesRegex(CatalogError, 'LATEST_WITHDRAWAL_NOT_IN_CHECKOUT'):
            publication.sync_latest(peer, 'fixture')
        self.assertFalse(mirror.exists())
        self.assertIsNone(life.withdraw(peer, 'fixture', version, decision)['latest'])
        self.assertEqual(record.read_bytes(), (self.root / record.relative_to(peer)).read_bytes())
        git_commit(peer, 'Apply the same fixture decision')
        gitstore.run(peer, ['merge', '--no-edit', first])
        self.assertEqual(Catalog(peer).select('fixture', version)['withdrawal'], decision)
        self.assertFalse((peer / 'agreements/fixture/latest').exists())

    def test_unexecuted_previous_day_intent_not_published_or_renumbered(self):
        self.prepare()
        self.clock = datetime.fromisoformat('2026-11-22T16:00:00+00:00')
        with self.assertRaisesRegex(CatalogError, 'PUBLICATION_DATE_MISMATCH'):
            self.publish()
        with self.assertRaisesRegex(CatalogError, 'PUBLICATION_VERSION_MISMATCH'):
            self.publish('2026.11.23')
        self.assertEqual(self.record('2026.11.22')['status'], 'prepared')
        self.assertFalse(self.target.exists())
        self.assertFalse((self.root/'registry/fixture/2026.11.23.json').exists())
        self.candidate = self.freeze('Re-reviewed delivery notes for the new day')
        self.assertEqual(self.publish()['released']['version'], '2026.11.23')
        self.assertEqual(self.record('2026.11.22')['status'], 'prepared')

    def test_next_day_receipt_recovers_actual_local_delivery_without_replacing_directory(self):
        with patch.object(publication, '_complete', side_effect=CatalogError('PUBLICATION_RECOVERY_REQUIRED')):
            with self.assertRaisesRegex(CatalogError, 'PUBLICATION_RECOVERY_REQUIRED'):
                self.publish()
        inode = self.target.stat().st_ino
        self.clock = datetime.fromisoformat('2026-11-22T16:00:01+00:00')
        self.assertEqual(self.publish()['released']['version'], '2026.11.22')
        self.assertEqual(self.target.stat().st_ino, inode)
        receipt = self.record('2026.11.22')['publication']['receipt']
        self.assertEqual(calendar_versions.day(datetime.fromisoformat(receipt['delivered_at'])), '2026.11.22')
        self.assertEqual(calendar_versions.day(datetime.fromisoformat(receipt['verified_at'])), '2026.11.23')
        self.assertFalse(list(self.root.glob('.yunxia-delivery-*.json')))
        self.assertFalse((self.root/'registry/fixture/2026.11.23.json').exists())

    def test_linked_worktree_recovers_observed_local_delivery_and_keeps_one_receipt(self):
        self.prepare()
        git_commit(self.root, 'Store prepared local intent')
        other = self.root.parent/'linked'
        gitstore.run(self.root, ['worktree','add','--detach',str(other),'HEAD'])
        with patch.object(publication, '_complete', side_effect=CatalogError('PUBLICATION_RECOVERY_REQUIRED')):
            with self.assertRaisesRegex(CatalogError, 'PUBLICATION_RECOVERY_REQUIRED'):
                self.publish()
        self.clock = datetime.fromisoformat('2026-11-23T01:00:00+00:00')
        result = life.publish(other, 'fixture', self.candidate, None, self.target, self.decision)
        self.assertEqual(result['released']['version'], '2026.11.22')
        rel = 'registry/fixture/2026.11.22.json'
        complete = (other/rel).read_bytes()
        self.clock = datetime.fromisoformat('2026-11-24T01:00:00+00:00')
        self.publish()
        self.assertEqual((self.root/rel).read_bytes(), complete)

    def test_cleanup_failure_preserves_release_and_syncs_latest_before_reporting_retry(self):
        unlink = Path.unlink
        def fail_witness_cleanup(path, *args, **kwargs):
            if path.name.startswith('.yunxia-delivery-') and path.suffix == '.json':
                raise PermissionError('Fixture witness cleanup failure')
            return unlink(path, *args, **kwargs)
        with patch.object(Path, 'unlink', fail_witness_cleanup):
            result = self.publish()
        self.assertEqual(result['error'], 'PUBLICATION_RECOVERY_REQUIRED')
        self.assertTrue(result['delivery_verified'])
        self.assertEqual(result['latest'], result['released'])
        witness = Path(result['pending_delivery_witness'])
        self.assertTrue(witness.is_file())
        original = self.record('2026.11.22')
        self.assertNotIn('error', self.publish())
        self.assertEqual(self.record('2026.11.22'), original)
        self.assertFalse(witness.exists())

    def test_linked_checkout_can_resume_a_070_worktree_local_witness(self):
        self.prepare()
        git_commit(self.root, 'Prepared for the witness migration fixture')
        other = self.root.parent/'older-witness-fixture'
        gitstore.run(self.root, ['worktree','add','--detach',str(other),'HEAD'])
        with patch.object(publication, '_complete', side_effect=CatalogError('PUBLICATION_RECOVERY_REQUIRED')):
            with self.assertRaisesRegex(CatalogError, 'PUBLICATION_RECOVERY_REQUIRED'):
                self.publish()
        witness, = (self.root/'.git').glob('.yunxia-delivery-*.json')
        prior = self.root/witness.name
        witness.rename(prior)
        self.clock = datetime.fromisoformat('2026-11-23T05:00:00+00:00')
        life.publish(other, 'fixture', self.candidate, None, self.target, self.decision)
        self.assertTrue(prior.is_file())
        self.publish()
        self.assertFalse(prior.exists())
        self.assertFalse(witness.exists())

    def test_partial_legacy_witness_survives_peer_completion_and_another_interruption(self):
        self.prepare()
        git_commit(self.root, 'Prepared for partial witness recovery')
        peer = self.root.parent / 'peer'
        gitstore.run(self.root, ['worktree', 'add', '--detach', str(peer), 'HEAD'])
        with patch.object(publication, '_complete', side_effect=CatalogError('PUBLICATION_RECOVERY_REQUIRED')):
            with self.assertRaisesRegex(CatalogError, 'PUBLICATION_RECOVERY_REQUIRED'):
                self.publish()
        witness, = (self.root/'.git').glob('.yunxia-delivery-*.json')
        old = self.root / witness.name
        bounds = json.loads(witness.read_bytes())
        del bounds['after']
        old.write_bytes(json_bytes(bounds))
        witness.unlink()  # Simulate 0.7.0 stopping after rename but before observing its completion.
        inode = self.target.stat().st_ino
        self.clock = datetime.fromisoformat('2026-11-22T15:59:30+00:00')
        peer_args = (peer, 'fixture', self.candidate, None, self.target, self.decision)
        with patch.object(publication, '_complete', side_effect=CatalogError('PUBLICATION_RECOVERY_REQUIRED')):
            with self.assertRaisesRegex(CatalogError, 'PUBLICATION_RECOVERY_REQUIRED'):
                life.publish(*peer_args)
        complete = json.loads(witness.read_bytes())
        self.assertEqual(complete['before'], bounds['before'])
        self.assertIn('after', complete)
        self.assertNotIn('after', json.loads(old.read_bytes()))

        self.clock = datetime.fromisoformat('2026-11-23T01:00:00+00:00')
        recovered = life.publish(*peer_args)
        self.assertEqual(recovered['released']['version'], '2026.11.22')
        self.assertFalse(witness.exists())
        self.assertTrue(old.exists())
        self.assertEqual(self.publish()['delivered_at'], recovered['delivered_at'])
        self.assertFalse(old.exists())
        self.assertEqual(self.target.stat().st_ino, inode)
        rel = 'registry/fixture/2026.11.22.json'
        self.assertEqual((self.root/rel).read_bytes(), (peer/rel).read_bytes())

    def test_disagreeing_legacy_and_shared_observations_are_preserved(self):
        with patch.object(publication, '_complete', side_effect=CatalogError('PUBLICATION_RECOVERY_REQUIRED')):
            with self.assertRaisesRegex(CatalogError, 'PUBLICATION_RECOVERY_REQUIRED'):
                self.publish()
        witness, = (self.root/'.git').glob('.yunxia-delivery-*.json')
        shared = witness.read_bytes()
        original = json.loads(shared)
        previous = self.root / witness.name
        for key in ('before', 'after'):
            with self.subTest(field=key):
                conflicting = json_bytes(dict(original, **{key: '2026-11-22T15:57:59+00:00'}))
                previous.write_bytes(conflicting)
                with self.assertRaisesRegex(CatalogError, 'PUBLICATION_TIME_UNCERTAIN'):
                    self.publish()
                self.assertEqual(previous.read_bytes(), conflicting)
                self.assertEqual(witness.read_bytes(), shared)
                self.assertEqual(self.record('2026.11.22')['status'], 'prepared')

    def test_earlier_legacy_observation_resolves_an_inconclusive_cross_day_bound(self):
        with patch.object(publication, '_complete', side_effect=CatalogError('PUBLICATION_RECOVERY_REQUIRED')):
            with self.assertRaisesRegex(CatalogError, 'PUBLICATION_RECOVERY_REQUIRED'):
                self.publish()
        witness, = (self.root/'.git').glob('.yunxia-delivery-*.json')
        first_observation = json.loads(witness.read_bytes())
        self.clock = datetime.fromisoformat('2026-11-23T01:00:00+00:00')
        witness.write_bytes(json_bytes(dict(first_observation, after=self.clock.isoformat())))
        with self.assertRaisesRegex(CatalogError, 'PUBLICATION_TIME_UNCERTAIN'):
            self.publish()
        # An old checkout retained its observation of the same rename before midnight.
        (self.root / witness.name).write_bytes(json_bytes(first_observation))
        result = self.publish()
        self.assertEqual(result['released']['version'], '2026.11.22')
        self.assertEqual(datetime.fromisoformat(result['delivered_at']), datetime.fromisoformat(first_observation['after']))

    def test_concurrent_publication_keeps_one_github_receipt_after_worktree_removed(self):
        self.prepare(github=True)
        self.push()
        other = self.root.parent/'linked'
        gitstore.run(self.root, ['worktree','add','-b','retained-receipt',str(other),'HEAD'])
        rel = 'registry/fixture/2026.11.22.json'
        (self.root/rel).write_text('{')
        gitstore.run(self.root, ['stash','push','-qm','Unfinished fixture edit'])
        started, finish = Event(), Event()
        open_release = self.backend.publish
        def hold(release):
            started.set()
            if not finish.wait(15):
                raise AssertionError('Fixture did not reach the second publisher')
            return open_release(release)
        with patch.object(self.backend, 'publish', side_effect=hold):
            with ThreadPoolExecutor(max_workers=1) as pool:
                task = pool.submit(life.publish_github, other, 'fixture', self.candidate, None,
                                   'fixture/repository', self.decision, self.backend)
                try:
                    self.assertTrue(started.wait(15))
                    with self.assertRaisesRegex(CatalogError, 'MAINTENANCE_LOCKED'):
                        self.github()
                finally:
                    finish.set()
                task.result()
        complete = (other/rel).read_bytes()
        git_commit(other, 'Retain first GitHub completion')
        gitstore.run(self.root, ['worktree','remove',str(other)])
        self.clock = datetime.fromisoformat('2026-11-23T05:00:00+00:00')
        self.github()
        self.assertEqual((self.root/rel).read_bytes(), complete)
        self.assertEqual(self.backend.published, 1)

    def test_public_release_missing_its_tag_cannot_be_repaired_by_retry(self):
        self.prepare(github=True)
        self.push()
        with patch.object(self.backend, 'download_public', side_effect=CatalogError('OFFLINE')):
            with self.assertRaisesRegex(CatalogError, 'OFFLINE'):
                self.github()
        tag = 'fixture/v2026.11.22'
        del self.backend.tags[tag]
        with self.assertRaisesRegex(CatalogError, 'PUBLICATION_TAG_CONFLICT'):
            self.github()
        self.assertNotIn(tag, self.backend.tags)
        self.assertEqual(self.backend.published, 1)
        self.assertEqual(self.record('2026.11.22')['status'], 'prepared')

    def test_precise_channel_time_before_candidate_does_not_complete_registry(self):
        self.clock = datetime.fromisoformat('2026-11-22T15:58:00.900000+00:00')
        self.candidate = self.freeze('Distinct fractional-time fixture')
        self.prepare(github=True)
        self.push()
        self.clock = datetime.fromisoformat('2026-11-22T15:58:00.100000+00:00')
        with self.assertRaisesRegex(CatalogError, 'PUBLICATION_TIME_UNCERTAIN'):
            self.github()
        self.assertEqual(self.record('2026.11.22')['status'], 'prepared')
        self.assertFalse((self.root/'agreements/fixture/latest').exists())

    def test_preexisting_matching_directory_is_not_delivery_date_evidence(self):
        _, files = publication.prepare(self.root, 'fixture', self.candidate, None,
                                       'verified-local-directory', str(self.target), self.decision)
        life.put_new_tree(self.target, files)
        self.clock = datetime.fromisoformat('2026-11-22T16:00:01+00:00')
        with self.assertRaisesRegex(CatalogError, 'PUBLICATION_TIME_UNCERTAIN'):
            self.publish()
        self.assertEqual(self.record('2026.11.22')['status'], 'prepared')

    def test_midnight_before_directory_install_preserves_intent_without_delivery(self):
        original = life.put_new_tree
        def delayed_install(*args, before_install):
            self.clock = datetime.fromisoformat('2026-11-22T16:00:00+00:00')
            original(*args, before_install=before_install)
        with patch.object(life, 'put_new_tree', side_effect=delayed_install):
            with self.assertRaisesRegex(CatalogError, 'PUBLICATION_DATE_MISMATCH'):
                self.publish()
        self.assertFalse(self.target.exists())
        self.assertEqual(self.record('2026.11.22')['status'], 'prepared')

    def test_first_public_download_on_retry_uses_github_channel_times(self):
        self.prepare(github=True)
        self.push()
        with patch.object(self.backend, 'download_public', side_effect=CatalogError('OFFLINE')):
            with self.assertRaisesRegex(CatalogError, 'OFFLINE'):
                self.github()
        self.clock = datetime.fromisoformat('2026-11-22T16:05:00+00:00')
        result = self.github()
        self.assertEqual(result['released']['version'], '2026.11.22')
        self.assertEqual(self.backend.published, 1)
        receipt = self.record('2026.11.22')['publication']['receipt']
        self.assertEqual(calendar_versions.day(datetime.fromisoformat(receipt['delivered_at'])), '2026.11.22')
        self.assertEqual(calendar_versions.day(datetime.fromisoformat(receipt['verified_at'])), '2026.11.23')

    def test_second_precision_channel_cannot_backdate_the_local_verification(self):
        self.clock = self.clock.replace(microsecond=800000)
        self.candidate = self.freeze('Subsecond candidate')
        self.prepare(github=True)
        self.push()
        second = self.clock.replace(microsecond=0)
        self.clock = second
        with self.assertRaisesRegex(CatalogError, 'PUBLICATION_TIME_UNCERTAIN'):
            self.github()
        version = calendar_versions.day(second)
        self.assertEqual(self.record(version)['status'], 'prepared')

        self.clock = second.replace(microsecond=900000)
        self.assertEqual(self.github()['released']['version'], version)
        saved = self.record(version)
        saved['publication']['receipt']['verified_at'] = second.isoformat()
        path = self.root / 'registry' / 'fixture' / (version + '.json')
        path.write_bytes(json_bytes(saved))
        with self.assertRaisesRegex(CatalogError, 'PUBLICATION_DELIVERY_DATE_INVALID'):
            Catalog(self.root)

    def test_github_rechecks_day_after_upload_before_opening_release(self):
        self.prepare(github=True)
        self.push()
        upload = self.backend.upload
        def late_upload(*args):
            upload(*args)
            self.clock = datetime.fromisoformat('2026-11-22T16:00:00+00:00')
        with patch.object(self.backend, 'upload', side_effect=late_upload):
            with self.assertRaisesRegex(CatalogError, 'PUBLICATION_DATE_MISMATCH'):
                self.github()
        self.assertTrue(self.backend.current['draft'])
        self.assertEqual(self.backend.published, 0)
        self.assertEqual(self.record('2026.11.22')['status'], 'prepared')

    def test_github_first_publication_crossing_midnight_records_no_incorrect_receipt(self):
        self.prepare(github=True)
        self.push()
        publish = self.backend.publish
        def server_opens_on_next_day(release):
            self.clock = datetime.fromisoformat('2026-11-22T16:00:01+00:00')
            return publish(release)
        with patch.object(self.backend, 'publish', side_effect=server_opens_on_next_day):
            with self.assertRaisesRegex(CatalogError, 'PUBLICATION_DATE_MISMATCH'):
                self.github()
        with self.assertRaisesRegex(CatalogError, 'PUBLICATION_DATE_MISMATCH'):
            self.github()
        self.assertEqual(self.backend.published, 1)
        self.assertFalse(self.backend.current['draft'])
        self.assertEqual(self.record('2026.11.22')['status'], 'prepared')
        self.assertFalse((self.root/'registry/fixture/2026.11.23.json').exists())

    def test_invalid_formal_numbers_create_no_tag_or_prepared_record(self):
        for value in ['2026.2.31','2026.02.29','2026.11.22-rc.1','2026.11.21','2026.11.23']:
            before = gitstore.tag_commit(self.root, 'fixture/v' + value)
            with self.subTest(version=value), self.assertRaisesRegex(CatalogError, 'CALENDAR_VERSION|DATE_MISMATCH'):
                self.publish(value)
            self.assertEqual(gitstore.tag_commit(self.root, 'fixture/v' + value), before)
        self.assertFalse(self.target.exists())

    def test_prepared_future_day_uses_reserved_number_and_cannot_deliver_early(self):
        self.prepare('2026.11.24')
        with self.assertRaisesRegex(CatalogError, 'PUBLICATION_DATE_MISMATCH'):
            self.publish()
        self.assertFalse(self.target.exists())
        self.clock = datetime.fromisoformat('2026-11-23T16:00:00+00:00')
        self.assertEqual(self.publish()['released']['version'], '2026.11.24')

    def test_ambiguous_install_across_midnight_does_not_invent_first_delivery_date(self):
        with patch.object(publication, 'atomic_write', side_effect=OSError('interrupted after rename')):
            with self.assertRaisesRegex(CatalogError, 'PUBLICATION_RECOVERY_REQUIRED'):
                self.publish()
        self.assertTrue(self.target.exists())
        self.clock = datetime.fromisoformat('2026-11-22T16:00:01+00:00')
        with self.assertRaisesRegex(CatalogError, 'PUBLICATION_TIME_UNCERTAIN'):
            self.publish()
        self.assertEqual(self.record('2026.11.22')['status'], 'prepared')

    def test_tag_owns_request_after_failure_and_in_a_linked_worktree(self):
        git_commit(self.root, 'Fixture calendar candidate')
        other = self.root.parent/'other'
        gitstore.run(self.root, ['worktree','add','--detach',str(other),'HEAD'])
        with patch.object(life, 'write', side_effect=OSError('interrupted after tag')):
            with self.assertRaisesRegex(CatalogError, 'PUBLICATION_RECOVERY_REQUIRED'):
                self.prepare()
        self.clock = datetime.fromisoformat('2026-11-22T16:00:01+00:00')
        with self.assertRaisesRegex(CatalogError, 'PUBLICATION_INTENT_CONFLICT'):
            life.prepare_publication(other, 'fixture', self.candidate, None, self.root.parent/'wrong',
                                     self.decision)
        restored = life.prepare_publication(other, 'fixture', self.candidate, None, self.target, self.decision)
        self.assertEqual(restored['prepared']['version'], '2026.11.22')
        self.assertFalse((other/'registry/fixture/2026.11.23.json').exists())

    def test_worktrees_cannot_reserve_same_day_for_different_candidates_at_same_commit(self):
        first, first_decision = self.candidate, self.decision.copy()
        second = self.freeze('A second candidate from the same committed sources')
        git_commit(self.root, 'Fixture holds both approved candidates')
        other = self.root.parent/'other'
        gitstore.run(self.root, ['worktree','add','--detach',str(other),'HEAD'])
        tag_entered, resume = Event(), Event()
        reserve = gitstore.create_intent_tag
        def pause_before_creating_tag(*args):
            tag_entered.set()
            if not resume.wait(15):
                raise AssertionError('Other worktree did not exercise the reservation lock')
            return reserve(*args)
        def competing():
            return life.prepare_publication(other, 'fixture', second, None, self.target, self.decision)
        with patch.object(gitstore, 'create_intent_tag', side_effect=pause_before_creating_tag):
            with ThreadPoolExecutor(max_workers=1) as pool:
                task = pool.submit(life.prepare_publication, self.root, 'fixture', first, None,
                                   self.target, first_decision)
                try:
                    self.assertTrue(tag_entered.wait(15))
                    with self.assertRaisesRegex(CatalogError, 'MAINTENANCE_LOCKED'):
                        competing()
                finally:
                    resume.set()
                self.assertEqual(task.result()['prepared']['version'], '2026.11.22')
        with self.assertRaisesRegex(CatalogError, 'PUBLICATION_INTENT_CONFLICT'):
            competing()
        self.assertFalse((other/'registry/fixture/2026.11.22.json').exists())

    def test_remote_tag_transport_rejects_unrelated_pushurl_and_verifies_exact_oid(self):
        self.prepare()
        api = GitHub('fixture/repository')
        tag = 'fixture/v2026.11.22'
        ref = 'refs/tags/'+tag
        commit = gitstore.tag_commit(self.root, tag)
        oid = gitstore.run(self.root, ['rev-parse',ref+'^{tag}']).stdout.decode().strip()
        remote = {'ref':ref, 'object':{'type':'tag','sha':oid}}
        gitstore.run(self.root, ['remote','set-url','--push','origin','https://github.com/fixture/wrong.git'])
        with patch.object(api, 'verify_source'), patch.object(api, 'api', return_value=None):
            with self.assertRaisesRegex(CatalogError, 'PUBLICATION_ORIGIN_MISMATCH'):
                api.ensure_annotated_tag(self.root, tag, commit, create=True)
        destination = 'https://fixture-user:fixture-only@github.com/fixture/repository.git'
        gitstore.run(self.root, ['remote','set-url','--push','origin',destination])
        native = subprocess.run
        pushes = []
        def mock_git(args, **options):
            if 'push' in args:
                pushes.append((args, options['env']))
                return subprocess.CompletedProcess(args, 1)  # response lost, ref exists remotely
            return native(args, **options)
        with patch.object(api, 'verify_source'), patch.object(api, 'api', side_effect=[None, remote]), patch.object(subprocess, 'run', side_effect=mock_git):
            api.ensure_annotated_tag(self.root, tag, commit, create=True)
        self.assertEqual(len(pushes), 1)
        args, env = pushes[0]
        self.assertNotIn('fixture-only', ' '.join(args))
        self.assertEqual(args[-1], oid+':'+ref)
        self.assertNotEqual(args[-2], 'origin')
        self.assertEqual(env['GIT_CONFIG_KEY_0'], f'url.{destination}.pushInsteadOf')
        self.assertEqual(env['GIT_CONFIG_VALUE_0'], args[-2])
        with patch.object(api, 'api', return_value={'ref':ref,'object':{'type':'commit','sha':commit}}):
            with self.assertRaisesRegex(CatalogError, 'PUBLICATION_TAG_CONFLICT'):
                api.ensure_annotated_tag(self.root, tag, commit, create=False)

    def test_transport_binds_the_verified_object_and_push_destination(self):
        self.prepare()
        tag = 'fixture/v2026.11.22'
        ref = 'refs/tags/' + tag
        commit = gitstore.tag_commit(self.root, tag)
        git = gitstore.run
        expected = git(self.root, ['rev-parse', ref]).stdout.strip().decode()
        gitstore.ensure_tag(self.root, 'fixture/vother', commit)
        replacement = git(self.root, ['rev-parse', 'refs/tags/fixture/vother']).stdout.strip().decode()
        receiver = self.root.parent / 'tag-receiver.git'
        unrelated = self.root.parent / 'other.git'
        subprocess.run(['git', 'init', '-q', '--bare', str(receiver)], check=True)
        subprocess.run(['git', 'init', '-q', '--bare', str(unrelated)], check=True)
        destination = 'git@github.com:fixture/repository.git'
        git(self.root, ['remote', 'set-url', '--push', 'origin', destination])
        # A local SSH fixture serves only the originally authorized GitHub path.
        ssh = self.root.parent / 'fixture-ssh'
        ssh.write_text(
            '#!/usr/bin/env python3\n'
            'import os, shlex, sys\n'
            'from pathlib import Path\n'
            'if sys.argv[-2] != "git@github.com" or shlex.split(sys.argv[-1]) != ["git-receive-pack", "fixture/repository.git"]:\n'
            '    raise SystemExit(1)\n'
            'os.execvp("git", ["git", "receive-pack", str(Path(__file__).with_name("tag-receiver.git"))])\n'
        )
        ssh.chmod(0o700)
        git(self.root, ['config', 'core.sshCommand', shlex.quote(str(ssh))])
        git(self.root, ['config', 'ssh.variant', 'ssh'])

        def read_remote(*args, **kwargs):
            result = git(receiver, ['rev-parse', '--verify', ref], False)
            if result.returncode == 0:
                return {'ref': ref, 'object': {'type': 'tag', 'sha': result.stdout.strip().decode()}}

        def local_transport(root, args, check=True, **kwargs):
            if 'push' in args:
                git(root, ['update-ref', ref, replacement, expected])
                git(root, ['remote', 'set-url', '--push', 'origin', str(unrelated)])
                git(root, ['config', f'url.{unrelated}.pushInsteadOf', destination])
            return git(root, args, check, **kwargs)

        api = GitHub('fixture/repository')
        with patch.object(api, 'verify_source'), patch.object(api, 'api', side_effect=read_remote), \
                patch.object(gitstore, 'run', side_effect=local_transport):
            api.ensure_annotated_tag(self.root, tag, commit, create=True)
        self.assertEqual(read_remote()['object']['sha'], expected)
        self.assertEqual(git(receiver, ['for-each-ref', '--format=%(refname)']).stdout.decode().splitlines(), [ref])
        self.assertEqual(git(unrelated, ['for-each-ref']).stdout, b'')
