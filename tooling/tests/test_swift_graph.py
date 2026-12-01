"""Evidence recorded by SwiftPM's native show-dependencies JSON export."""
import hashlib
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tooling/src'))
from yunxia.project.swift_graph import is_swift_graph, swift_graph_report


def package(identity, url, *dependencies, version='unspecified', name=None):
    return {'identity': identity, 'name': name or identity, 'path': '/hidden/checkout',
            'url': url, 'version': version, 'dependencies': list(dependencies)}


class SwiftPackageGraph(unittest.TestCase):
    def test_fixed_native_graph_has_one_shared_package_and_both_incoming_edges(self):
        path = ROOT/'tooling/fixtures/dependencies/swift/graph/show-dependencies.json'
        report = swift_graph_report(json.loads(path.read_bytes()))
        self.assertEqual(report['issues'], [])
        ids = {n['id']: n['identity'] for n in report['components']}
        versions = {n['identity']: n.get('version') for n in report['components']}
        self.assertEqual(versions, {'app': None, 'left': None, 'right': None, 'branched': None, 'tagged': '1.2.3'})
        self.assertEqual(ids[report['root']], 'app')
        self.assertEqual(len(ids), 5)
        self.assertEqual([(n['identity'], n.get('role')) for n in report['components'] if n.get('role')],
                         [('app', 'project')])
        self.assertCountEqual([(ids[e['from']], ids[e['to']]) for e in report['relationships']],
                              [('app','left'), ('app','right'), ('left','tagged'),
                               ('right','tagged'), ('right','branched')])
        self.assertNotIn('/fixture/', json.dumps(report))

    def test_distinct_sources_and_versions_preserve_identity_and_safe_traits(self):
        private = 'https://user:hidden@example.invalid/repos/package.git?token=secret'
        one = package('lib', private, version='1.2.3')
        two = package('lib', '/hidden/project/lib', version='1.2.3')
        another = package('lib', private, version='2.0.0')
        one['traits'] = ['Networking', 'default']
        root = package('app', '/hidden/app', one, two, another)
        report = swift_graph_report(root)
        self.assertEqual(len(report['components']), 4)
        self.assertEqual(len(report['relationships']), 3)
        first, second, third = report['components'][1:]
        self.assertEqual(first['source_sha256'], hashlib.sha256(private.encode()).hexdigest())
        self.assertNotEqual(second['source_sha256'], first['source_sha256'])
        self.assertEqual(first['source_sha256'], third['source_sha256'])
        self.assertEqual(first['traits'], ['Networking', 'default'])
        self.assertNotIn('traits', second)
        self.assertEqual({i['reason'] for i in report['issues']}, {'conflicting_swift_graph_identity'})
        self.assertNotIn('hidden', json.dumps(report))
        self.assertNotIn('secret', json.dumps(report))

    def test_non_swift_json_is_not_auto_detected_and_malformed_child_is_reported(self):
        for unrelated in ({'name': 'app', 'version': '1.0.0', 'dependencies': []},
                          {'version': 3, 'pins': []}, {'packages': []}, [], None):
            self.assertFalse(is_swift_graph(unrelated))
        root = package('app','/hidden/app', package('ok', '/hidden/ok'),
                       package('bad','/hidden/bad', version='/hidden/version'), {'identity': 'incomplete'})
        root['traits'] = ['/hidden/traits']
        report = swift_graph_report(root)
        self.assertEqual([n['identity'] for n in report['components']], ['app','ok'])
        self.assertEqual({i['reason'] for i in report['issues']}, {
            'invalid_swift_graph_traits', 'unreadable_swift_graph_version', 'invalid_swift_graph_node'})
        self.assertNotIn('hidden', json.dumps(report))

    def test_local_directory_identities_and_display_names_survive_punctuation(self):
        leaf = package('vendor kit+', '/private/Vendor Kit+', name='Vendor++')
        root = package('root app', '/private/Root App', leaf, name='App (Local)')
        report = swift_graph_report(root)
        self.assertEqual(report['issues'], [])
        app, vendor = report['components']
        self.assertEqual((app['identity'], app['name']), ('root app', 'App (Local)'))
        self.assertEqual((vendor['identity'], vendor['name']), ('vendor kit+', 'Vendor++'))
        self.assertEqual(report['relationships'], [{'from': app['id'], 'to': vendor['id'], 'kind': 'dependency'}])
        self.assertNotIn('/private/', json.dumps(report))

    def test_redacts_unusual_basenames_and_preserves_their_children(self):
        leaf = package('valid', '/private/valid')
        root = package('dev@work', '/private/dev@work', leaf, name='Demo')
        root['dependencies'].append(package('private/path', '/private/path'))
        report = swift_graph_report(root)
        app, public_leaf = report['components']
        self.assertEqual(app['identity_sha256'], hashlib.sha256(b'dev@work').hexdigest())
        self.assertEqual(app['name'], 'Demo')
        self.assertNotIn('identity', app)
        self.assertEqual(report['relationships'], [{'from': app['id'], 'to': public_leaf['id'], 'kind': 'dependency'}])
        self.assertEqual({i['reason'] for i in report['issues']},
                         {'redacted_swift_graph_identity', 'invalid_swift_graph_identity_or_location'})
        for sensitive in ('dev@work', 'private/path'):
            self.assertNotIn(sensitive, json.dumps(report))

    def test_reports_inconsistent_repeated_subtrees_and_handles_depth_iteratively(self):
        leaf = package('leaf', '/leaf')
        item = package('lib', '/lib', leaf)
        report = swift_graph_report(package('app','/app', item, package('lib','/lib')))
        self.assertIn('inconsistent_swift_graph_dependencies', {i['reason'] for i in report['issues']})
        first = package('a', '/a', package('b', '/b', package('a', '/a')))
        report = swift_graph_report(package('app', '/app', first))
        self.assertEqual(len(report['relationships']), 2)
        self.assertIn('cyclic_swift_graph_dependency', {i['reason'] for i in report['issues']})
        for i in range(1100):
            leaf = package(f'lib-{i}', f'/lib-{i}', leaf)
        report = swift_graph_report(leaf)
        self.assertEqual(len(report['relationships']), 1100)
        self.assertEqual(report['issues'], [])
