"""Exercise date allocation and interruption recovery with real fixed Git sources."""
from datetime import date, datetime, timezone
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from yunxia import calendar_policy, calendar_versions as versions, gitstore, lifecycle as life
from yunxia.catalog import Catalog
from yunxia.common import CatalogError, json_bytes
from support import approve, copy_catalog, git_commit, write_repository


class CalendarSnapshots(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        gitstore.run(self.root, ['init', '-q'])
        for key, value in [('user.name', 'Fixture'), ('user.email', 'fixture@example.test'),
                           ('commit.gpgsign', 'false'), ('core.hooksPath', '/dev/null')]:
            gitstore.run(self.root, ['config', key, value])
        write_repository(self.root)
        descriptor = self.root / 'repository.json'
        repository = json.loads(descriptor.read_bytes())
        descriptor.write_bytes(json_bytes(dict(repository, versioning=calendar_policy.POLICY)))
        life.create(self.root, 'fixture', 'Fixture', 'Fixture only', b'Draft text\n', None)
        self.commit()
        self.clock = self.enterContext(patch.object(versions, 'now'))
        self.clock.return_value = datetime(2026, 11, 22, 15, 59, tzinfo=timezone.utc)
        self.tomorrow = datetime(2026, 11, 22, 16, 0, tzinfo=timezone.utc)

    def commit(self):
        gitstore.run(self.root, ['add', '--all'])
        gitstore.run(self.root, ['commit', '-qm', 'Fixture revision'])

    def approve(self):
        info = life.inspect(self.root, 'fixture')
        life.review(self.root, 'fixture', {'source_sha256': info['source_sha256'], 'reviewer':'Fixture',
                    'date':'2026-11-22', 'decision':'approved', 'basis':'Fixture only', 'open_issues':[]})
        self.commit()

    def error(self, code, fn, *args):
        with self.assertRaises(CatalogError) as caught:
            fn(*args)
        self.assertEqual(caught.exception.code, code)

    def test_strict_calendar_spelling_and_civil_dates(self):
        self.assertEqual(versions.parse('2028.02.29-rc.10', 'rc'), (date(2028, 2, 29), 10))
        self.assertEqual(versions.day(self.tomorrow), '2026.11.23')
        for invalid in ('2026.02.29', '2026.11.9', '２０２６.11.22', '2026.11.22\n', '2026.11.22-rc.1'):
            self.error('INVALID_CALENDAR_VERSION', versions.parse, invalid, 'release')
        for invalid in ('2026.11.22-rc.0', '2026.11.22-rc.01', '2026.11.22-RC.1', '2026.11.22-draft.1'):
            self.error('INVALID_CALENDAR_VERSION', versions.parse, invalid, 'rc')
        self.error('INVALID_CALENDAR_VERSION', life.create, self.root, 'other', 'Other', 'Fixture', b'Other\n', '2')

    def test_unreviewed_and_reviewed_snapshots_have_independent_sequences(self):
        first = life.fix_draft(self.root, 'fixture')
        self.assertEqual((first['status'], first['frozen']['version']), ('fixed-draft', '2026.11.22-draft.1'))
        entry = Catalog(self.root).resolve(first['frozen'])
        self.assertEqual(set(entry['files']), {'LICENSE.txt','adoption.md'})
        self.assertNotIn('review', entry)
        self.assertIsNone(entry['publication'])
        self.assertEqual(life.metadata(self.root, 'fixture')['stage'], 'draft')
        self.error('REVIEW_REQUIRED_OR_STALE', life.freeze, self.root, 'fixture', None, 'Candidate')
        self.error('FIXED_VERSION_EXISTS', life.fix_draft, self.root, 'fixture', first['frozen']['version'], 'Other snapshot')
        self.error('CALENDAR_VERSION_EXPECTED', life.fix_draft, self.root, 'fixture', '2026.11.22-draft.4')
        self.error('CALENDAR_VERSION_EXPECTED', life.fix_draft, self.root, 'fixture', '2026.11.23-draft.1')
        second = life.fix_draft(self.root, 'fixture', notes='New draft notes')
        self.assertEqual(second['frozen']['version'], '2026.11.22-draft.2')
        self.approve()
        candidate = life.freeze(self.root, 'fixture', None, 'Candidate')
        self.assertEqual(candidate['frozen']['version'], '2026.11.22-rc.1')
        self.assertIn('review', Catalog(self.root).resolve(candidate['frozen']))
        self.assertFalse((self.root/'agreements/fixture/latest').exists())
        self.clock.return_value = self.tomorrow
        self.assertEqual(life.freeze(self.root, 'fixture', None, 'Candidate'), candidate)
        self.assertEqual(life.fix_draft(self.root, 'fixture', notes='New draft notes'), second)
        tomorrow = life.fix_draft(self.root, 'fixture', notes='Following day')
        self.assertEqual(tomorrow['frozen']['version'], '2026.11.23-draft.1')

    def test_snapshot_uses_numeric_max_in_existing_registry_and_tags(self):
        tag = 'fixture/v2026.11.22-draft.10'
        gitstore.ensure_tag(self.root, tag, gitstore.head(self.root))
        gitstore.ensure_tag(self.root, 'fixture/v2026.11.22-draft.9', gitstore.head(self.root))
        gitstore.ensure_tag(self.root, 'other/v2026.11.22-draft.99', gitstore.head(self.root))
        self.error('FIXED_VERSION_EXISTS', life.fix_draft, self.root, 'fixture', '2026.11.22-draft.10')
        fixed = life.fix_draft(self.root, 'fixture')
        self.assertEqual(fixed['frozen']['version'], '2026.11.22-draft.11')

    def test_linked_worktrees_atomically_claim_distinct_numbers_and_can_resume_the_same_tag(self):
        with tempfile.TemporaryDirectory() as folder:
            other = Path(folder).resolve()/'worktree'
            gitstore.run(self.root, ['worktree', 'add', '--detach', str(other), 'HEAD'])
            entered, proceed = Event(), Event()
            create = gitstore.create_intent_tag
            def race(root, tag, commit, message):
                if root == self.root:
                    entered.set()
                    self.assertTrue(proceed.wait(timeout=10))
                return create(root, tag, commit, message)
            with patch.object(gitstore, 'create_intent_tag', side_effect=race), ThreadPoolExecutor(1) as pool:
                local = pool.submit(life.fix_draft, self.root, 'fixture', None, 'Local notes')
                try:
                    self.assertTrue(entered.wait(timeout=10))
                    self.error('MAINTENANCE_LOCKED', life.fix_draft, other, 'fixture', None, 'Linked notes')
                finally:
                    proceed.set()
                first = local.result()['frozen']
            second = life.fix_draft(other, 'fixture', notes='Linked notes')['frozen']
            self.assertEqual({first['version'], second['version']}, {'2026.11.22-draft.1','2026.11.22-draft.2'})
            self.clock.return_value = self.tomorrow
            self.assertEqual(life.fix_draft(self.root, 'fixture', notes='Linked notes')['frozen'], second)
            self.assertEqual(Catalog(self.root).resolve(second)['notes'], 'Linked notes')

    def test_interrupted_allocation_recovers_its_day_source_and_notes(self):
        work = self.root / 'agreements/fixture'
        (work / 'LICENSE.txt').rename(work / 'text.txt')
        self.commit()
        source = gitstore.head(self.root)
        create = life.atomic_create
        def interrupted(path, content):
            if path.parent.name == 'fixture':
                raise OSError('interrupted after tag')
            create(path, content)
        with patch.object(life, 'atomic_create', side_effect=interrupted):
            with self.assertRaises(OSError):
                life.fix_draft(self.root, 'fixture', notes='Snapshot')
        self.assertEqual(gitstore.tag_commit(self.root,'fixture/v2026.11.22-draft.1'), source)
        (self.root/'unrelated.txt').write_text('unrelated')
        # Neither the original input nor its tag moves when HEAD advances.
        gitstore.run(self.root, ['add', '--', 'unrelated.txt'])
        gitstore.run(self.root, ['commit', '-qm', 'Other work'])
        self.clock.return_value = self.tomorrow
        self.error('FIXED_VERSION_EXISTS', life.fix_draft, self.root, 'fixture',
                   '2026.11.22-draft.1', 'Changed notes')
        fixed = life.fix_draft(self.root, 'fixture', notes='Snapshot')
        self.assertEqual((fixed['source_commit'], fixed['frozen']['version']), (source, '2026.11.22-draft.1'))
        record = Catalog(self.root).resolve(fixed['frozen'])
        self.assertEqual(record['notes'], 'Snapshot')
        self.assertIn('text.txt', record['_payload'])
        self.assertNotIn('LICENSE.txt', record['_payload'])
        self.assertEqual(life.fix_draft(self.root, 'fixture', notes='Snapshot'), fixed)
        self.assertFalse(list(self.root.glob('.yunxia-snapshot-*.json')))

    def test_snapshot_never_silently_uses_uncommitted_changes(self):
        (self.root/'agreements/fixture/LICENSE.txt').write_text('Uncommitted changes')
        self.error('GIT_SOURCE_HASH_MISMATCH', life.fix_draft, self.root, 'fixture')
        self.assertFalse(list(self.root.glob('.yunxia-snapshot-*.json')))
        self.assertEqual(gitstore.run(self.root, ['tag', '--list']).stdout, b'')

    def test_two_working_bodies_do_not_reserve_a_version(self):
        work = self.root / 'agreements/fixture'
        (work / 'text.txt').write_bytes((work / 'LICENSE.txt').read_bytes())
        self.commit()
        self.error('WORKING_BODY_AMBIGUOUS', life.fix_draft, self.root, 'fixture')
        self.assertEqual(gitstore.run(self.root, ['tag', '--list']).stdout, b'')
        # A local deletion must not hide the duplicate present in the Git source.
        (work / 'text.txt').unlink()
        self.error('REVIEW_SOURCE_CHANGED', life.fix_draft, self.root, 'fixture')
        self.assertEqual(gitstore.run(self.root, ['tag', '--list']).stdout, b'')

    def test_edited_non_utf8_terms_do_not_consume_a_draft_or_candidate_number(self):
        terms = self.root / 'agreements/fixture/LICENSE.txt'
        terms.write_bytes('示例正文'.encode('gb18030'))
        self.commit()
        self.error('CATALOG_TEXT_INVALID', life.fix_draft, self.root, 'fixture')
        self.error('CATALOG_TEXT_INVALID', life.freeze, self.root, 'fixture', None, 'Fixture notes')
        self.assertEqual(gitstore.run(self.root, ['tag', '--list']).stdout, b'')
        self.assertFalse((self.root / 'registry/fixture').exists())

        terms.write_text('示例正文', encoding='utf-8')
        self.commit()
        draft = life.fix_draft(self.root, 'fixture')['frozen']
        self.approve()
        candidate = life.freeze(self.root, 'fixture', None, 'Fixture notes')['frozen']
        self.assertEqual((draft['version'], candidate['version']),
                         ('2026.11.22-draft.1', '2026.11.22-rc.1'))
        self.assertEqual(Catalog(self.root).resolve(candidate)['_text'], terms.read_bytes())

    def test_reserved_ordinary_draft_recovers_original_metadata_after_review(self):
        original_commit = gitstore.head(self.root)
        with patch.object(life, 'atomic_create', side_effect=OSError('interrupted before registry')):
            with self.assertRaises(OSError):
                life.fix_draft(self.root, 'fixture')
        self.approve()
        self.clock.return_value = self.tomorrow
        fixed = life.fix_draft(self.root, 'fixture')
        self.assertEqual(fixed['source_commit'], original_commit)
        self.assertEqual(fixed['frozen']['version'], '2026.11.22-draft.1')
        self.assertNotIn('review', Catalog(self.root).resolve(fixed['frozen']))
        self.assertTrue(life.inspect(self.root, 'fixture')['review_current_and_approved'])

    def test_unreadable_adoption_guide_stops_freeze_but_binary_template_is_valid(self):
        folder = self.root / 'agreements/fixture'
        guide = folder / 'adoption.md'
        guide.write_bytes('采用说明'.encode('gb18030'))
        templates = folder / 'templates'
        templates.mkdir()
        (templates / 'logo.png').write_bytes(b'\x89PNG\r\n\x1a\n')
        self.commit()
        for operation in (lambda: life.fix_draft(self.root, 'fixture'),
                          lambda: life.freeze(self.root, 'fixture', None, 'Fixture notes')):
            with self.assertRaises(CatalogError) as caught:
                operation()
            self.assertEqual((caught.exception.code, caught.exception.paths),
                             ('WORKING_DOCUMENT_INVALID', [str(guide)]))
        self.assertEqual(gitstore.run(self.root, ['tag', '--list']).stdout, b'')
        guide.write_text('采用说明', encoding='utf-8')
        self.commit()
        frozen = life.fix_draft(self.root, 'fixture')['frozen']
        entry = Catalog(self.root).resolve(frozen)
        self.assertEqual(entry['_payload']['adoption.md'], guide.read_bytes())
        self.assertIn('templates/logo.png', entry['source']['snapshot']['files'])

    def test_legacy_version_named_auto_can_be_a_revision_base(self):
        legacy = copy_catalog(self.root/'legacy')
        aid = 'legacy-fixture'
        life.create(legacy, aid, 'Fixture', 'Fixture only', b'Terms\n', '1')
        approve(legacy, aid)
        base = life.freeze(legacy, aid, 'auto', 'Legacy notes')['frozen']
        git_commit(legacy)
        self.error('TARGET_VERSION_EXISTS', life.revise, legacy, aid, 'auto', 'auto')
        calendar_policy.enable(legacy, 'fixture-repository')
        git_commit(legacy)
        result = life.revise(legacy, aid, 'auto', None)
        self.assertEqual((result['base'], result['target_version']), (base, 'auto'))
        self.assertEqual(Catalog(legacy).resolve(base)['version'], 'auto')

    def test_planned_target_already_reserved_by_a_shared_tag(self):
        fixed = life.fix_draft(self.root, 'fixture')['frozen']['version']
        planned = '2026.11.24'
        metadata = self.root/'agreements/fixture/agreement.json'
        before = metadata.read_bytes()
        for aid in ('fixture', 'another'):
            gitstore.ensure_tag(self.root, f'{aid}/v{planned}', gitstore.head(self.root))
        self.error('TARGET_VERSION_EXISTS', life.revise, self.root, 'fixture', fixed, planned)
        self.assertEqual(metadata.read_bytes(), before)
        self.error('TARGET_VERSION_EXISTS', life.create, self.root, 'another', 'Another',
                   'Fixture only', b'Terms\n', planned)
        self.assertFalse((self.root/'agreements/another').exists())

    def test_planned_candidate_must_still_have_an_available_release_day(self):
        agreement = self.root/'agreements/fixture/agreement.json'
        metadata = json.loads(agreement.read_bytes())
        agreement.write_bytes(json_bytes(dict(metadata, target_version='2026.11.21')))
        self.approve()
        self.error('CALENDAR_TARGET_IN_PAST', life.freeze, self.root, 'fixture', None, 'Candidate')
        agreement.write_bytes(json_bytes(dict(metadata, target_version='2026.11.24')))
        self.approve()
        gitstore.ensure_tag(self.root, 'fixture/v2026.11.24', gitstore.head(self.root))
        self.error('TARGET_VERSION_EXISTS', life.freeze, self.root, 'fixture', None, 'Candidate')
        self.assertEqual(gitstore.run(self.root, ['tag','--list','fixture/v*-rc.*']).stdout, b'')
