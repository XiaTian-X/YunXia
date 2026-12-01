import hashlib
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'tooling/src'))
from yunxia.project.npm_dependencies import npm_report

FIXTURES = ROOT/'tooling/fixtures/dependencies/npm-graph'


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def graph(source):
    nodes = {c['id']: c for c in source['components']}
    edges = {(nodes[e['from']]['locator_sha256'], nodes[e['to']]['locator_sha256'], e['alias'], e['group'])
             for e in source['relationships']}
    return {c['locator_sha256']: c for c in nodes.values()}, edges


class NpmLocks(unittest.TestCase):
    def test_offline_native_fixtures_match_all_install_locations_and_edges(self):
        core = '@yx-lock-fixture/core'
        check = '@yx-lock-fixture/checks'
        leaf = '@yx-lock-fixture/leaf'
        plugin = 'yx-npm-plugin'
        nested = f'node_modules/{core}/node_modules/{leaf}'
        alias = 'alias-for-leaf'
        for version in (1, 2, 3):
            with self.subTest(version=version):
                lock, = (FIXTURES/f'v{version}').iterdir()
                source = npm_report(json.loads(lock.read_bytes()))
                self.assertEqual(source['issues'], [])
                self.assertEqual(source['format_version'], version)
                nodes, actual = graph(source)
                locs = {'': ('yx-lock-app', '0.0.1'), 'node_modules/'+core: (core, '1.0.3'),
                        'node_modules/'+check: (check, '2.0.0'), nested: (leaf, '0.3.0'),
                        'node_modules/'+alias: (leaf, '0.3.0')}
                group = 'requires' if version == 1 else 'dependencies'
                edges = [('node_modules/'+check, 'node_modules/'+core, core, group),
                         ('node_modules/'+core, nested, leaf, group)]
                if version == 1:
                    self.assertEqual(source['root_evidence'], 'direct_dependencies_not_recorded')
                else:
                    local_leaf = 'packages/plugin/node_modules/'+leaf
                    locs.update({'packages/plugin': (plugin, '1.0.0'), local_leaf: (leaf, '0.3.0')})
                    edges += [('', 'node_modules/'+core, core, 'dependencies'),
                              ('', 'node_modules/'+alias, alias, 'dependencies'),
                              ('', 'node_modules/'+check, check, 'devDependencies'),
                              ('', 'packages/plugin', plugin, 'workspace'),
                              ('packages/plugin', 'node_modules/'+core, core, 'peerDependencies'),
                              ('packages/plugin', local_leaf, leaf, 'optionalDependencies')]
                    self.assertEqual(nodes[digest('packages/plugin')]['role'], 'workspace')
                self.assertEqual({loc: (c['name'], c['version']) for loc, c in nodes.items()},
                                 {digest(loc): pkg for loc, pkg in locs.items()})
                self.assertEqual(actual, {(digest(a), digest(b), n, g) for a, b, n, g in edges})

    def test_v2_authoritative_packages_and_dependency_precedence(self):
        source = npm_report({'lockfileVersion': 2, 'dependencies': {'stale': {'version': '9.0.0'}}, 'packages': {
            '': {'dependencies': {'real': '^1'}, 'optionalDependencies': {'real': '~1.0.0'}},
            'node_modules/real': {'version': '1.0.0', 'license': 'MIT', 'os': ['!darwin'], 'optional': True,
                                  'peerDependencies': {'peer': '1'}, 'peerDependenciesMeta': {'peer': {'optional': True}},
                                  'devDependencies': {'test-only': '^1'}},
            'node_modules/peer': {'version': '1.0.0'}}})
        nodes, edges = graph(source)
        self.assertEqual(source['issues'], [])
        self.assertEqual({c['name'] for c in nodes.values()}, {'.', 'real', 'peer'})
        self.assertEqual(edges, {(digest(''), digest('node_modules/real'), 'real', 'optionalDependencies'),
                                 (digest('node_modules/real'), digest('node_modules/peer'), 'peer', 'peerOptional')})
        node = nodes[digest('node_modules/real')]
        self.assertEqual((node['license_hint'], node['os'], node['optional']), ('MIT', ['!darwin'], True))

    def test_missing_link_targets_keep_hashes_and_do_not_fall_back_to_hoisted_packages(self):
        private = '../private-local/location'
        source = npm_report({'lockfileVersion': 3, 'packages': {
            '': {'dependencies': {'lib': '1'}},
            'node_modules/lib': {'version': '1.0.0', 'dependencies': {'other': 'file:'+private}},
            'node_modules/lib/node_modules/other': {'link': True, 'resolved': private},
            'node_modules/other': {'version': '2.0.0', 'resolved': 'https://user:secret@private-registry.invalid/a'}}})
        self.assertNotIn(private, json.dumps(source))
        self.assertNotIn('private-registry', json.dumps(source))
        self.assertEqual({x['reason'] for x in source['issues']}, {'unresolved_npm_link', 'unresolved_node_lock_reference'})
        self.assertEqual(len(source['relationships']), 1)

    def test_absent_optional_dependencies_and_peers_remain_declarations(self):
        # npm install succeeds when a package's optional peer has no installed location.
        # A recorded but broken location still needs review, even for an optional edge.
        private = 'file:../private-addon'
        source = npm_report({'lockfileVersion': 3, 'packages': {
            '': {'dependencies': {'plugin': '1'}},
            'node_modules/plugin': {'version': '1.0.0', 'optionalDependencies': {'addon': private, 'broken': '1'},
                                    'peerDependencies': {'host': '*', 'required': '2'},
                                    'peerDependenciesMeta': {'host': {'optional': True}}},
            'node_modules/broken': {'link': True, 'resolved': '../unavailable'}}})
        plugin = next(n['id'] for n in source['components'] if n['name'] == 'plugin')
        self.assertCountEqual(source['optional_without_install_location'], [
            {'from': plugin, 'group': 'optionalDependencies', 'alias': 'addon', 'specifier_sha256': digest(private)},
            {'from': plugin, 'group': 'peerOptional', 'alias': 'host', 'requirement': '*'}])
        self.assertNotIn(private, json.dumps(source))
        self.assertEqual({i['alias'] for i in source['issues'] if i['reason'] == 'unresolved_node_lock_reference'},
                         {'required', 'broken'})
        self.assertEqual({edge['alias'] for edge in source['relationships']}, {'plugin'})

    def test_nested_legacy_package_nearest_version_and_source_only_entries(self):
        source = npm_report({'lockfileVersion': 1, 'name': 'root', 'dependencies': {
            'lib': {'version': '1.0.0', 'requires': {'dep': '2'}, 'dependencies': {'dep': {'version': '2.0.0'}}},
            'dep': {'version': '1.0.0'}, 'archive': {'version': 'file:private-path/lib.tgz'}}})
        self.assertEqual(graph(source)[1], {(digest('node_modules/lib'), digest('node_modules/lib/node_modules/dep'),
                                             'dep', 'requires')})
        self.assertNotIn('private-path', json.dumps(source))
        self.assertIn('npm_package_version_not_recorded', {i['reason'] for i in source['issues']})

    def test_invalid_nested_peer_and_malformed_locations_do_not_prove_edges(self):
        source = npm_report({'lockfileVersion': 3, 'packages': {
            '': {'dependencies': {'plugin': '1', 'blank': '1', 'invalid': '1', 'wrong': '1'}},
            'node_modules/plugin': {'version': '1.0.0', 'peerDependencies': {'host': '2'}},
            'node_modules/plugin/node_modules/host': {'version': '2.0.0'},
            'node_modules/host': {'version': '1.0.0'}, 'node_modules/blank': {},
            'node_modules/invalid': {'version': []}, 'node_modules/wrong': False}})
        self.assertEqual(graph(source)[1], {(digest(''), digest('node_modules/plugin'), 'plugin', 'dependencies')})
        issues = {i['reason'] for i in source['issues']}
        self.assertTrue({'npm_invalid_peer_local', 'unresolved_node_lock_reference', 'incomplete_npm_package_record',
                         'invalid_npm_package_location_or_record'} <= issues)

    def test_missing_versions_unknown_formats_and_complex_workspaces(self):
        for value in (None, 0, '2', True, 4):
            result = npm_report({'lockfileVersion': value, 'packages': {'': {}}})
            self.assertEqual(result['components'], [])
            self.assertEqual(result['issues'][0]['reason'], 'unsupported_npm_lock_version')
        source = npm_report({'lockfileVersion': 3, 'packages': {'': {'workspaces': ['libs/*', '!libs/private']},
                'node_modules/app': {'link': True, 'resolved': 'libs/app'}, 'libs/app': {'name': 'app'}}})
        self.assertEqual(source['relationships'], [])
        self.assertIn('unsupported_npm_workspace_pattern', {i['reason'] for i in source['issues']})
