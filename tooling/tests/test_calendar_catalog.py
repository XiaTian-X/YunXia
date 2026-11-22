"""Read date-version records from Git and from a standalone catalog."""
import copy
import json
from datetime import datetime, timedelta, timezone
from functools import partial
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from yunxia import calendar_policy, calendar_versions, gitstore, lifecycle, publication, sources
from yunxia.catalog import Catalog, reference, validate_committed_review_files
from yunxia.common import CatalogError, canonical_sha256, json_bytes, sha256
from support import approve, copy_catalog, git_commit


class CalendarCatalog(unittest.TestCase):
    def setUp(self):
        sandbox = tempfile.TemporaryDirectory()
        self.addCleanup(sandbox.cleanup)
        self.sandbox = Path(sandbox.name)
        self.root = copy_catalog(self.sandbox / 'repo')
        metadata = self.root / 'agreements/yunxia-license/agreement.json'
        previous = json.loads(metadata.read_bytes())
        previous['target_version'] = '2025.2.3'
        metadata.write_bytes(json_bytes(previous))
        git_commit(self.root, 'Set a date-looking working target under the old convention')
        calendar_policy.enable(self.root, 'fixture-repository')
        git_commit(self.root, 'Enable date versions in the fixture')

    def export(self, catalog):
        bundle = self.sandbox / 'catalog'
        for rel, content in catalog.export_files().items():
            file = bundle / rel
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(content)
        return bundle

    def test_upgrade_preserves_tag_only_legacy_operations_and_recognizes_completed_branches(self):
        root = copy_catalog(self.sandbox / 'legacy-reservations')
        aid = 'yunxia-license'
        marker = root / 'repository.json'
        before = marker.read_bytes()
        approve(root, aid)
        source = gitstore.head(root)
        gitstore.run(root, ['tag', '-a', aid + '/vuser', source, '-m', 'Ordinary project milestone'])

        def interrupt_and_recover(operation, version):
            with patch.object(lifecycle, 'write', side_effect=OSError('Interrupted after tag')):
                with self.assertRaises(OSError):
                    operation()
            tag = aid + '/v' + version
            oid = gitstore.run(root, ['rev-parse', 'refs/tags/' + tag]).stdout
            with self.assertRaisesRegex(CatalogError, 'CALENDAR_UPGRADE_PENDING_VERSION') as caught:
                calendar_policy.enable(root, 'fixture-repository')
            self.assertIn(tag, caught.exception.paths)
            self.assertEqual(marker.read_bytes(), before)
            self.assertFalse(lifecycle.record_path(root, aid, version).exists())
            operation()
            self.assertEqual(oid, gitstore.run(root, ['rev-parse', 'refs/tags/' + tag]).stdout)
            git_commit(root, 'Record recovered ' + version)

        rc = 'legacy-rc'
        interrupt_and_recover(lambda: lifecycle.freeze(root, aid, rc, 'Legacy notes'), rc)
        candidate = Catalog(root).select(aid, rc)
        decision = {'date':'2026-11-22', 'confirmed_by':'Fixture', 'basis':'Fixture only',
                    'candidate_sha256':candidate['_package_sha256']}
        version = candidate['source']['target_version']
        interrupt_and_recover(lambda: lifecycle.prepare_publication(
            root, aid, rc, version, self.sandbox/'unused-delivery', decision), version)
        gitstore.run(root, ['checkout', '--detach', source])
        self.assertFalse(lifecycle.record_path(root, aid, version).exists())
        peer = self.sandbox / 'detached-peer'
        gitstore.run(root, ['worktree', 'add', '-q', '--detach', str(peer), source])
        lifecycle.freeze(peer, aid, 'peer-candidate', 'Peer fixture')
        with self.assertRaisesRegex(CatalogError, 'CALENDAR_UPGRADE_PENDING_VERSION'):
            calendar_policy.enable(root, 'fixture-repository')
        self.assertEqual(marker.read_bytes(), before)
        git_commit(peer, 'Retain legacy candidate in detached worktree')
        self.assertTrue(calendar_policy.enable(root, 'fixture-repository')['changed'])

    def test_calendar_activation_validates_the_proposed_policy_before_writing_it(self):
        root = copy_catalog(self.sandbox / 'legacy')
        marker = root / 'repository.json'
        original = marker.read_bytes()
        metadata = root / 'agreements/yunxia-license/agreement.json'
        saved = metadata.read_bytes()
        metadata.write_bytes(json_bytes(dict(json.loads(saved), target_version='uncommitted-target')))
        with self.assertRaisesRegex(CatalogError, 'INVALID_CALENDAR_VERSION'):
            calendar_policy.enable(root, 'fixture-repository')
        self.assertEqual(marker.read_bytes(), original)
        metadata.write_bytes(saved)
        approve(root, 'yunxia-license')
        frozen = lifecycle.freeze(root, 'yunxia-license', '0.9.3-rc.1', 'Fixture candidate')
        with self.assertRaisesRegex(CatalogError, 'CALENDAR_VERSION_REQUIRED'):
            calendar_policy.enable(root, 'fixture-repository')
        self.assertEqual(marker.read_bytes(), original)
        self.assertEqual(Catalog(root).resolve(frozen['frozen'])['status'], 'candidate')
        git_commit(root, 'Keep the legacy candidate before activation')
        self.assertTrue(calendar_policy.enable(root, 'fixture-repository')['changed'])
        self.assertEqual(Catalog(root).resolve(frozen['frozen'])['status'], 'candidate')

    def test_only_the_continuously_inherited_legacy_target_survives_activation(self):
        path = self.root / 'agreements/yunxia-license/agreement.json'
        baseline = json.loads(path.read_bytes())
        # 0.9.3 existed before adoption, but a different target was current then.
        path.write_bytes(json_bytes(dict(baseline, target_version='0.9.3')))
        with self.assertRaisesRegex(CatalogError, 'INVALID_CALENDAR_VERSION'):
            Catalog(self.root)

        path.write_bytes(json_bytes(dict(baseline, target_version='auto')))
        git_commit(self.root, 'Start a new revision under calendar policy')
        path.write_bytes(json_bytes(baseline))
        with self.assertRaisesRegex(CatalogError, 'INVALID_CALENDAR_VERSION'):
            Catalog(self.root)
        revision = git_commit(self.root, 'Try restoring the old target after the revision')
        with self.assertRaisesRegex(CatalogError, 'INVALID_CALENDAR_VERSION'):
            Catalog(self.root, commit=revision)

    def test_create_cannot_select_legacy_numbers_from_an_uncommitted_policy_downgrade(self):
        marker = self.root / 'repository.json'
        original = marker.read_bytes()
        downgraded = json.loads(original)
        del downgraded['versioning']
        marker.write_bytes(json_bytes(downgraded))
        with self.assertRaisesRegex(CatalogError, 'REPOSITORY_HISTORY_CHANGED'):
            lifecycle.create(self.root, 'new', 'Fixture', 'Test', b'Fixture', '1.2.3')
        self.assertFalse((self.root / 'agreements/new').exists())
        marker.write_bytes(original)
        lifecycle.create(self.root, 'new', 'Fixture', 'Test', b'Fixture', None)
        self.assertEqual(lifecycle.metadata(self.root, 'new')['target_version'], 'auto')

    def test_fixed_draft_schema_matches_tag_and_payload_contract(self):
        from jsonschema import Draft202012Validator
        schema = Path(__file__).resolve().parents[1] / 'schemas/registry-entry.schema.json'
        validator = Draft202012Validator(json.loads(schema.read_bytes()))
        plain = lifecycle.fix_draft(self.root, 'yunxia-license')
        with_notes = lifecycle.fix_draft(self.root, 'yunxia-license', notes='Fixture notes')
        draft = json.loads(Path(plain['registry']).read_bytes())
        notes = json.loads(Path(with_notes['registry']).read_bytes())
        validator.validate(draft)
        validator.validate(notes)
        missing_source_guide = dict(draft['source'], files={'LICENSE.md': draft['source']['files']['LICENSE.md']})
        invalid = [
            dict(draft, source=dict(draft['source'], tag=None)),
            dict(draft, source=missing_source_guide),
            dict(draft, files={'LICENSE.md': draft['sha256']}),
            dict(draft, files={**draft['files'], 'review.json': '0' * 64}),
            dict(draft, notes='Unlisted notes'),
            {k: v for k, v in notes.items() if k != 'notes'},
        ]
        for row in invalid:
            with self.subTest(fields=row['files'], source=row['source']['files']):
                self.assertFalse(validator.is_valid(row))

    def test_body_filename_matches_across_package_source_and_review(self):
        from jsonschema import Draft202012Validator
        schema = Path(__file__).resolve().parents[1] / 'schemas/registry-entry.schema.json'
        validator = Draft202012Validator(json.loads(schema.read_bytes()))
        aid = 'yunxia-license'
        approve(self.root, aid)
        candidate = lifecycle.freeze(self.root, aid, None, 'Fixture notes')
        path = Path(candidate['registry'])
        record = json.loads(path.read_bytes())
        validator.validate(record)
        entry = Catalog(self.root).select(aid, record['version'])
        self.assertEqual(entry['_payload']['LICENSE.md'], entry['_text'])
        bundled = Catalog(self.export(Catalog(self.root)))
        self.assertEqual(bundled.resolve(reference(entry))['_payload'], entry['_payload'])
        for keys in (('files',), ('source', 'files'), ('source', 'snapshot', 'files'),
                     ('review', 'source_snapshot', 'files')):
            for other, keep_original in (
                ('text.txt', False), ('text.txt', True),
                ('LICENSE.txt', False), ('LICENSE.txt', True),
            ):
                with self.subTest(file_map=keys, other=other, both_names=keep_original):
                    changed = copy.deepcopy(record)
                    names = changed
                    for key in keys:
                        names = names[key]
                    names[other] = names['LICENSE.md']
                    if not keep_original:
                        del names['LICENSE.md']
                    self.assertFalse(validator.is_valid(changed))
                    path.write_bytes(json_bytes(changed))
                    with self.assertRaises(CatalogError):
                        Catalog(self.root)

    def test_fixed_text_candidate_ignores_unreviewed_markdown_and_license_sidecars(self):
        self.check_fixed_candidate_sidecars('text.txt', ('LICENSE.txt', 'LICENSE.md'))

    def test_fixed_license_txt_candidate_ignores_unreviewed_markdown_sidecar(self):
        self.check_fixed_candidate_sidecars('LICENSE.txt', ('LICENSE.md',))

    def check_fixed_candidate_sidecars(self, body_name, sidecar_names):
        from jsonschema import Draft202012Validator
        schema = Path(__file__).resolve().parents[1] / 'schemas/registry-entry.schema.json'
        validator = Draft202012Validator(json.loads(schema.read_bytes()))
        aid = 'yunxia-license'
        work = self.root / 'agreements' / aid
        canonical = work / 'LICENSE.md'
        legacy = work / body_name
        canonical.rename(legacy)
        approve(self.root, aid)
        sidecar = b'An unrelated historical file, never approved or delivered'
        for name in sidecar_names:
            (work / name).write_bytes(sidecar)
        git_commit(self.root, 'Historical input included unreviewed sidecars')
        for name in sidecar_names:
            (work / name).unlink()
        # New freezes must reject the ambiguous Git tree even if the
        # extra files have been removed from the working copy without a commit.
        with self.assertRaisesRegex(CatalogError, 'REVIEW_SOURCE_CHANGED'):
            lifecycle.freeze(self.root, aid, None, 'Legacy-layout notes')
        self.assertFalse(gitstore.run(self.root, ['tag', '--list']).stdout.strip())
        # Reproduce an old writer that ignores the unpublished sidecar. The
        # modern catalog below verifies the resulting Git record unpatched.
        old_check = partial(validate_committed_review_files, allow_legacy_sidecar=True)
        with patch.object(lifecycle, 'validate_committed_review_files', old_check):
            old = lifecycle.freeze(self.root, aid, None, 'Legacy-layout notes')
        old_record = json.loads(Path(old['registry']).read_bytes())
        validator.validate(old_record)
        legacy.rename(canonical)
        catalog = Catalog(self.root)
        old_entry = catalog.select(aid, old_record['version'])
        self.assertEqual(old_entry['_payload'][body_name], old_entry['_text'])
        self.assertTrue(set(sidecar_names).isdisjoint(old_entry['_payload']))
        bundle = self.export(catalog)
        self.assertFalse((bundle/'objects'/sha256(sidecar)).exists())
        self.assertEqual(Catalog(bundle).resolve(reference(old_entry))['_payload'], old_entry['_payload'])

    def test_legacy_records_need_pre_policy_registration(self):
        family = self.root / 'registry/yunxia-license'
        old = json.loads((family / '0.9.3-draft.2.json').read_bytes())
        self.assertEqual(Catalog(self.root).resolve(reference(old))['status'], 'imported-draft')
        old['version'] = '0.9.3-draft.99'
        path = family / (old['version'] + '.json')
        path.write_bytes(json_bytes(old))
        for committed in (False, True):
            with self.subTest(committed=committed):
                if committed:
                    git_commit(self.root, 'Attempt new legacy record with pre-policy source')
                with self.assertRaises(CatalogError) as error:
                    Catalog(self.root)
                self.assertEqual(error.exception.code, 'CALENDAR_VERSION_REQUIRED')

    def test_fixed_draft_round_trip_and_unreviewed_evidence(self):
        # An ordinary draft may carry an existing approved review in the source
        # metadata, but the snapshot does not advertise that as its own approval.
        approve(self.root, 'yunxia-license')
        lifecycle.fix_draft(self.root, 'yunxia-license')
        catalog = Catalog(self.root)
        entry, = [e for e in catalog.entries if e['status'] == 'fixed-draft']
        self.assertIsNone(entry['publication'])
        self.assertNotIn('review', entry)
        self.assertEqual(set(entry['_payload']), {'LICENSE.md','adoption.md','release.json'})
        self.assertEqual(entry['source']['target_version'], '2025.2.3')
        bundle = self.export(catalog)
        self.assertEqual(Catalog(bundle).resolve(reference(entry))['_payload'], entry['_payload'])
        # A lightweight tag peeling to the correct commit loses the fixed intent.
        tagref = ('refs/tags/' + entry['source']['tag']).encode()
        remote = {tagref: entry['source']['commit']}
        with self.assertRaises(CatalogError) as error:
            sources._verify_remote_assets(self.root, {'id':'fixture'}, catalog, remote)
        self.assertEqual(error.exception.code, 'SOURCE_TAG_REMOTE_CHANGED')

        path = self.root / entry['_manifest']
        original = json.loads(path.read_bytes())
        changed = copy.deepcopy(original)
        del changed['source']['snapshot']['files']['design.md']
        changed['source']['source_sha256'] = canonical_sha256(changed['source']['snapshot'])
        path.write_bytes(json_bytes(changed))
        with self.assertRaises(CatalogError) as error:
            Catalog(self.root)
        self.assertEqual(error.exception.code, 'DRAFT_SNAPSHOT_INVALID')
        changed = copy.deepcopy(original)
        del changed['source']['fixed_at']
        path.write_bytes(json_bytes(changed))
        with self.assertRaises(CatalogError) as error:
            Catalog(self.root)
        self.assertEqual(error.exception.code, 'CALENDAR_VERSION_REQUIRED')

    def test_candidate_freeze_time_cannot_be_replaced_by_another_shanghai_day(self):
        approve(self.root, 'yunxia-license')
        lifecycle.freeze(self.root, 'yunxia-license', None, 'Date-based fixture candidate')
        entry, = [e for e in Catalog(self.root).entries if e['status'] == 'candidate']
        path = self.root / entry['_manifest']
        record = json.loads(path.read_bytes())
        fixed = datetime.fromisoformat(record['source']['fixed_at'])
        self.assertTrue(record['version'].startswith(calendar_versions.day(fixed) + '-rc.'))
        record['source']['fixed_at'] = (fixed.astimezone(timezone.utc) + timedelta(days=1)).isoformat()
        path.write_bytes(json_bytes(record))
        with self.assertRaises(CatalogError) as error:
            Catalog(self.root)
        self.assertEqual(error.exception.code, 'CALENDAR_SOURCE_INVALID')

    def test_date_receipt_must_prove_the_delivery_day_even_in_offline_mode(self):
        approve(self.root, 'yunxia-license')
        lifecycle.freeze(self.root, 'yunxia-license', None, 'Date-based fixture candidate')
        candidate, = [e for e in Catalog(self.root).entries if e['status'] == 'candidate']
        decision = {'date':'2026-11-22', 'basis':'Fictional test', 'confirmed_by':'Fixture',
                    'candidate_sha256':candidate['_package_sha256']}
        lifecycle.publish(self.root, 'yunxia-license', candidate['version'], None,
                          self.sandbox / 'delivery', decision)
        catalog = Catalog(self.root)
        released, = [e for e in catalog.entries if e['status'] == 'released']
        bundle = self.export(catalog)
        self.assertEqual(Catalog(bundle).resolve(reference(released))['_payload'], released['_payload'])
        path = bundle / released['_manifest']
        record = json.loads(path.read_bytes())
        receipt = record['publication']['receipt']
        delivered = datetime.fromisoformat(receipt['delivered_at'])
        self.assertEqual(calendar_versions.day(delivered), record['version'])
        duplicate = copy.deepcopy(record)
        duplicate['version'] = calendar_versions.day(delivered + timedelta(days=1))
        duplicate['status'] = duplicate['publication']['state'] = 'prepared'
        del duplicate['publication']['receipt']
        pub = duplicate['publication']
        files = publication._files(candidate, duplicate['version'], pub['builder'], pub['decision'])
        pub['assets'] = {name: sha256(content) for name, content in files.items()}
        pub['manifest_sha256'] = pub['assets']['manifest.json']
        tag = 'yunxia-license/v' + duplicate['version']
        duplicate['source']['tag'] = tag
        message = publication._intent_message(duplicate, candidate['_package_sha256'])
        gitstore.create_intent_tag(self.root, tag, duplicate['source']['commit'], message)
        (self.root / 'registry/yunxia-license' / (duplicate['version']+'.json')).write_bytes(json_bytes(duplicate))
        with self.assertRaises(CatalogError) as error:
            Catalog(self.root)
        self.assertEqual(error.exception.code, 'PUBLICATION_INTENT_CONFLICT')
        for delta in (-1, 1):
            with self.subTest(delta=delta):
                receipt['delivered_at'] = (delivered + timedelta(days=delta)).isoformat()
                path.write_bytes(json_bytes(record))
                with self.assertRaises(CatalogError) as error:
                    Catalog(bundle)
                self.assertEqual(error.exception.code, 'PUBLICATION_DELIVERY_DATE_INVALID')
