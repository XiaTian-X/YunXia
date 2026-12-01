"""Boundary tests for project manifests and explicitly supplied evidence."""
import codecs
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tooling/src'))
from yunxia.project import dependencies, workflow


class DependencyReports(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.project = self.base / 'app'
        self.project.mkdir()
        self.manifest = self.project / 'Cargo.toml'
        self.manifest.write_bytes(codecs.BOM_UTF8 + b'[package]\nname="app"\n[dependencies]\nlib="1"\n')
        with workflow.using_unit('main'):
            self.snapshot = workflow.scan_tree(self.project, workflow.fresh())

    def report(self, *inputs, **context):
        return dependencies.analyze(self.project, self.snapshot, inputs, **context)

    def test_cargo_bom_original_digest_and_read_consistency(self):
        source, = self.report()['sources']
        self.assertEqual(source['sha256'], workflow.digest(self.manifest.read_bytes()))
        self.assertEqual([x['name'] for x in source['components']], ['app', 'lib'])
        self.assertEqual(source['issues'], [])
        self.manifest.write_bytes(self.manifest.read_bytes().replace(b'lib=', b'dep='))
        with self.assertRaisesRegex(workflow.WorkflowError, 'CONCURRENT_EDIT'):
            self.report()

    def test_scan_hints_keep_the_identity_of_same_named_gradle_and_swift_packages(self):
        (self.project / 'gradle.lockfile').write_text(
            'org.one:core:1=releaseRuntimeClasspath\norg.two:core:1=releaseRuntimeClasspath\nempty=\n')
        (self.project / 'Package.resolved').write_text(json.dumps({'version': 1, 'object': {'pins': [
            {'package': 'Core', 'repositoryURL': f'https://example.invalid/{identity}.git',
             'state': {'version': '1.0.0', 'revision': 'a' * 40}} for identity in ('first', 'second')]}}))
        hints = workflow.scan(self.project, persist=False)['dependency_hints']
        self.assertEqual([(h['group'], h['name']) for h in hints if h['manifest'] == 'gradle.lockfile'],
                         [('org.one', 'core'), ('org.two', 'core')])
        self.assertEqual([(h['identity'], h['name']) for h in hints if h['manifest'] == 'Package.resolved'],
                         [('first', 'Core'), ('second', 'Core')])

    def test_project_input_that_grows_over_budget_or_disappears_invalidates_the_scan(self):
        self.manifest.write_bytes(b' ' * 300)
        with patch.object(dependencies, 'MAX_INPUT_BYTES', 200):
            with self.assertRaisesRegex(workflow.WorkflowError, 'CONCURRENT_EDIT'):
                self.report()
        self.manifest.unlink()
        with self.assertRaisesRegex(workflow.WorkflowError, 'CONCURRENT_EDIT'):
            self.report()

    def test_input_limits_bad_json_and_symlink_keep_other_sources(self):
        large = self.base / 'too-large.json'
        large.write_bytes(b' ' * 300)
        duplicate = self.base / 'duplicate.json'
        duplicate.write_bytes(b'{"packages":[],"packages":[]}')
        bom = self.base / 'software.json'
        bom.write_bytes(b'{"bomFormat":"CycloneDX","specVersion":"1.6","version":1}')
        link = self.base / 'linked.json'
        link.symlink_to(bom)
        with patch.object(dependencies, 'MAX_INPUT_BYTES', 200):
            local, missed, over, invalid, symlink, valid = self.report(
                self.base/'absent.json', large, duplicate, link, bom)['sources']
        self.assertEqual(local['format'], 'cargo-manifest')
        self.assertEqual([s['issues'][0]['reason'] for s in (missed, over, invalid, symlink)], [
            'dependency_input_unreadable', 'dependency_input_too_large', 'invalid_dependency_report',
            'not_regular_dependency_input'])
        self.assertEqual(valid['format'], 'cyclonedx')
        self.assertEqual(valid['sha256'], workflow.digest(bom.read_bytes()))
        self.assertNotIn(str(self.base), json.dumps(valid))
        self.assertFalse((self.project/'.yunxia').exists())

    def test_budget_and_caller_provided_cargo_context(self):
        metadata = self.base / 'metadata.json'
        metadata.write_text('{"version":1,"packages":[],"workspace_members":[],"resolve":null}')
        args = {'cargo_target':'wasm32-unknown-unknown', 'cargo_features':'--no-default-features'}
        external = self.report(metadata, **args)['sources'][-1]
        self.assertEqual(external['declared_export_context'], {
            'target': 'wasm32-unknown-unknown', 'features': '--no-default-features'})
        with self.assertRaisesRegex(workflow.WorkflowError, 'CARGO_EXPORT_CONTEXT_INVALID'):
            self.report(metadata, metadata, **args)
        local, missing = self.report(self.base / 'missing.json', **args)['sources']
        self.assertEqual(local['format'], 'cargo-manifest')
        self.assertEqual(missing['issues'], [{'reason': 'dependency_input_unreadable'}])
        self.assertNotIn('declared_export_context', missing)
        metadata.write_text('{"bomFormat":"CycloneDX","specVersion":"1.6"}')
        with self.assertRaisesRegex(workflow.WorkflowError, 'CARGO_EXPORT_CONTEXT_INVALID'):
            self.report(metadata, **args)
        with patch.object(dependencies, 'MAX_ANALYSIS_BYTES', self.manifest.stat().st_size):
            external = self.report(metadata)['sources'][-1]
        self.assertEqual(external['issues'][0]['reason'], 'dependency_analysis_budget_exceeded')
