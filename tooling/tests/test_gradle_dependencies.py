"""Ordinary Android graph tests use the offline AGP fixture and Python alone."""
import copy
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tooling/src'))
from yunxia.project.gradle_dependencies import gradle_report


class AndroidReleaseGraph(unittest.TestCase):
    def setUp(self):
        self.doc = json.loads((ROOT / 'tooling/fixtures/dependencies/android/report.json').read_bytes())

    def test_real_flavored_release_report_retains_transitive_dependency_and_constraint(self):
        result = gradle_report(self.doc)
        self.assertEqual(result['issues'], [])
        self.assertEqual(result['gradle_version'], '8.13')
        self.assertEqual(result['android_plugin_version'], '8.11.1')
        self.assertEqual(result['android'], {
            'module': ':app', 'variant': 'storeRelease', 'build_type': 'release',
            'product_flavors': [{'dimension': 'channel', 'value': 'store'}],
            'configuration': 'storeReleaseRuntimeClasspath'})
        refs = {n['id']: n['name'] for n in result['components']}
        self.assertEqual(set(refs.values()), {'app', 'shipping', 'codec'})
        self.assertEqual(refs[result['root']], 'app')
        self.assertEqual({(refs[e['from']], refs[e['to']]) for e in result['relationships']},
                         {('app', 'shipping'), ('shipping', 'codec')})
        self.assertEqual([(refs[e['from']], refs[e['to']]) for e in result['constraints']],
                         [('shipping', 'codec')])
        codec = next(n for n in result['components'] if n['name'] == 'codec')
        self.assertEqual((codec['group'], codec['version']), ('org.example', '1.0'))

    def test_scope_requires_a_matching_variant_configuration_and_module_root(self):
        for field, value in [('configuration', 'storeDebugRuntimeClasspath'),
                             ('configuration', 'storeReleaseCompileClasspath'), ('module', ':other'),
                             ('variant', 'Release'), ('buildType', 'debug'), ('productFlavors', [{}])]:
            with self.subTest(field=field):
                result = gradle_report(dict(self.doc, **{field: value}))
                self.assertTrue(result['issues'])
                self.assertNotIn('android', result)
                self.assertEqual(result['relationships'], [])
        two = dict(self.doc, productFlavors=[{'dimension': 'tier', 'value': 'free'},
                                             {'dimension': 'channel', 'value': 'store'}],
                   variant='freeStoreRelease', configuration='freeStoreReleaseRuntimeClasspath')
        self.assertEqual(gradle_report(two)['android']['variant'], 'freeStoreRelease')
        no_flavors = dict(self.doc, productFlavors=[], variant='release', configuration='releaseRuntimeClasspath')
        self.assertEqual(gradle_report(no_flavors)['android']['variant'], 'release')

    def test_unresolved_and_duplicate_references_never_become_dependency_edges(self):
        doc = copy.deepcopy(self.doc)
        duplicate = doc['components'][-1].copy()
        doc['components'].append(duplicate)
        doc['edges'].extend([{'kind': 'unresolved', 'from': doc['root'],
                              'requested': {'group': 'org.example', 'name': 'missing', 'version': '1.4'}},
                             {'kind': 'depends_on', 'from': doc['root'], 'to': duplicate['id']}])
        doc['issues'] = ['direct_file_dependencies_not_in_resolution_graph']
        result = gradle_report(doc)
        reasons = {v['reason'] for v in result['issues']}
        self.assertTrue({'duplicate_gradle_component_id', 'invalid_gradle_edge', 'unresolved_dependency',
                         'direct_file_dependencies_not_in_resolution_graph'} <= reasons)
        self.assertEqual(result['constraints'], [])
        self.assertEqual(result['unresolved'][0]['requested']['name'], 'missing')
        self.assertFalse(any(e['to'] == duplicate['id'] for e in result['relationships']))

    def test_unknown_or_malformed_report_preserves_privacy_and_marks_gaps(self):
        self.assertEqual(gradle_report(dict(self.doc, formatVersion=True))['components'], [])
        self.assertEqual(gradle_report({})['issues'][0]['reason'], 'unrecognized_gradle_report')
        private = 'https://secret.example/path'
        doc = dict(self.doc, components=[*self.doc['components'],
                   {'id': 'n99', 'kind': 'module', 'group': private, 'name': 'x', 'version': '2'}],
                   edges=[{'kind': 'unresolved', 'from': self.doc['root'],
                           'requested': {'name': private, 'group': 'bad', 'version': '1'}}],
                   issues=[private, {}], diagnostic=private)
        result = gradle_report(doc)
        self.assertNotIn(private, json.dumps(result))
        self.assertNotIn('requested', result['unresolved'][0])
        self.assertTrue(result['issues'])
        no_edges = dict(self.doc)
        del no_edges['edges']
        self.assertEqual(gradle_report(no_edges)['graph_evidence'], 'unknown')

    def test_variant_file_artifact_gaps_are_distinct_from_resolved_components(self):
        for reason in ('file_dependencies_not_in_resolution_graph', 'file_dependency_coverage_unknown'):
            with self.subTest(reason=reason):
                report = gradle_report(dict(self.doc, issues=[reason]))
                self.assertEqual(report['issues'], [{'reason': reason, 'field': 'export'}])
                self.assertEqual(len(report['components']), len(self.doc['components']))

    def test_single_module_root_name_and_subproject_with_spaces(self):
        doc = copy.deepcopy(self.doc)
        doc['module'] = ':'
        root, library = doc['components'][:2]
        root.update(project=':', name='My Application')
        library.update(project=':shipping core', name='shipping core')
        report = gradle_report(doc)
        self.assertEqual(report['issues'], [])
        self.assertEqual(report['android']['module'], ':')
        self.assertEqual(report['components'][0]['name'], 'My Application')
        self.assertEqual(report['components'][1]['project'], ':shipping core')
        library['name'] = '/private/project'
        self.assertNotIn('/private/project', json.dumps(gradle_report(doc)))
