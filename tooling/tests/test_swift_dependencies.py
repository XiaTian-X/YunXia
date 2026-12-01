"""Parse recorded SwiftPM output using only Python, including older lock schemas."""
import hashlib
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tooling/src'))
from yunxia.project.swift_dependencies import swift_report


class SwiftPins(unittest.TestCase):
    def test_real_swiftpm_fixtures_have_the_same_three_locked_packages(self):
        expected = {
            'branched': ('a84d3b48c0353ec1aa5f9a397890c4f4b1f53ae8', None, 'stable'),
            'pinned': ('b143e98a87371e257c3ca985efa3257e63584cfc', None, None),
            'tagged': ('4784993c4c29a5060256a13207b6aca0f9c092ce', '1.2.3', None),
        }
        for schema in (1, 2, 3):
            with self.subTest(schema=schema):
                lock = ROOT / f'tooling/fixtures/dependencies/swift/v{schema}/Package.resolved'
                report = swift_report(json.loads(lock.read_bytes()))
                pins = {c['identity']: (c.get('revision'), c.get('version'), c.get('branch'))
                        for c in report['components']}
                self.assertEqual(pins, expected)
                self.assertEqual(report['format_version'], schema)
                self.assertEqual(report['graph_evidence'], 'not_provided')
                self.assertEqual(report['relationships'], [])
                self.assertEqual(report['issues'], [])
                for pin in report['components']:
                    self.assertEqual(pin['source_kind'], 'remoteSourceControl')
                    self.assertNotIn('license', pin)

    def test_v1_optional_display_name_and_case_insensitive_duplicate_identity(self):
        repo = 'https://user:private@example.invalid/group/Demo.git'
        records = [
            {'package': 'ProductDisplay', 'repositoryURL': repo, 'state': {'revision': 'abcdef'}},
            {'package': None, 'repositoryURL': '/private/work/demo', 'state': {'revision': '123abc'}},
        ]
        report = swift_report({'version': 1, 'object': {'pins': records}})
        first, second = report['components']
        self.assertEqual((first['name'], first['identity']), ('ProductDisplay', 'demo'))
        self.assertEqual(second['name'], 'demo')
        self.assertEqual(second['source_kind'], 'localSourceControl')
        self.assertNotEqual(first['id'], second['id'])
        self.assertEqual(first['source_sha256'], hashlib.sha256(repo.encode()).hexdigest())
        self.assertEqual(report['issues'], [{'reason': 'duplicate_swift_pin_identity', 'field': second['id']}])
        self.assertNotIn('private', json.dumps(report))

    def test_registry_supports_version_without_revision_and_rejects_unsafe_pin_values(self):
        registry = {'identity': 'scope.test', 'kind': 'registry', 'location': '',
                    'originalLocation': 'https://hidden@example.invalid/repo.git',
                    'state': {'version': '0.2.0-beta.1+build.3'}}
        bad = {'identity': 'redacted', 'kind': 'remoteSourceControl', 'location': 'https://hidden.invalid/a',
               'state': {'branch': '/hidden/branch', 'revision': 'https://hidden.invalid/token'}}
        report = swift_report({'version': 3, 'pins': [registry, bad]})
        valid, redacted = report['components']
        self.assertEqual(valid['version'], '0.2.0-beta.1+build.3')
        self.assertEqual(valid['source_kind'], 'registry')
        self.assertNotIn('revision', valid)
        self.assertTrue(report['issues'])
        self.assertTrue(all(issue['field'] == redacted['id'] for issue in report['issues']))
        self.assertNotIn('hidden', json.dumps(report))

    def test_branch_state_keeps_git_branch_names_and_flags_invalid_refs(self):
        for branch, valid in [('release/swift@6', True), ('issue-23/先行', True), ('HEAD', True),
                              ('bad..ref', False), ('release/.hidden', False), ('bad.lock', False),
                              ('/private/branch', False), ('https://hidden.invalid/ref', False)]:
            with self.subTest(branch=branch):
                record = {'identity': 'lib', 'kind': 'remoteSourceControl', 'location': 'https://example.invalid/lib',
                          'state': {'branch': branch, 'revision': 'abcdef'}}
                report = swift_report({'version': 3, 'pins': [record]})
                pin, = report['components']
                self.assertEqual(pin['revision'], 'abcdef')
                if valid:
                    self.assertEqual(pin['branch'], branch)
                    self.assertFalse(report['issues'])
                else:
                    self.assertNotIn('branch', pin)
                    self.assertEqual(report['issues'], [{'reason': 'unreadable_swift_pin_branch', 'field': pin['id']}])

    def test_empty_invalid_and_future_stores_are_distinguishable(self):
        self.assertEqual(swift_report({'version': 2, 'pins': []})['issues'], [])
        for doc in (None, [], {}, {'version': True}, {'version': '3'}, {'version': 4}):
            with self.subTest(doc=doc):
                self.assertEqual(swift_report(doc)['issues'][0]['reason'], 'unsupported_swift_resolved_version')
        for doc in ({'version': 2}, {'version': 1, 'object': []}, {'version': 3, 'pins': None}):
            with self.subTest(doc=doc):
                self.assertEqual(swift_report(doc)['issues'][0]['reason'], 'invalid_swift_pins')
        report = swift_report({'version': 2, 'pins': [
            4, {'kind': [], 'identity': '../hidden', 'location': None, 'state': {}},
            {'identity': 'lib', 'kind': 'registry', 'location': '', 'state': {'branch': 'work/next'}},
        ]})
        reasons = {i['reason'] for i in report['issues']}
        self.assertTrue({'invalid_swift_pin', 'unknown_swift_pin_kind', 'missing_or_unreadable_swift_identity',
                         'missing_swift_pin_revision'} <= reasons)
        self.assertEqual(report['components'][-1]['branch'], 'work/next')
        self.assertNotIn('hidden', json.dumps(report))
