import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tooling/src'))
from yunxia.project.cargo_dependencies import metadata_report, static_reports


class CargoDependencies(unittest.TestCase):
    @unittest.skipUnless(shutil.which('cargo'), 'real Cargo is optional for offline Skill operation')
    def test_workspace_members_and_inherited_defaults_agree_with_offline_cargo(self):
        with tempfile.TemporaryDirectory() as temp:
            repo = Path(temp).resolve()
            files = {
                'ws/Cargo.toml': ('[workspace]\nresolver="2"\nmembers=["app", "vendor/listed"]\n'
                                  'exclude=["vendor"]\n[workspace.dependencies]\n'
                                  '"别名"={package="示例",path="vendor/external"}\n'),
                'ws/app/Cargo.toml': ('[package]\nname="苹果"\nversion="1.0.0"\nedition="2021"\n'
                                     '[dependencies]\n"别名"={workspace=true,default-features=false}\n'
                                     'outside={path="../../outside"}\n'),
                'ws/vendor/external/Cargo.toml': ('[package]\nname="示例"\nversion="1.0.0"\n'
                                                 '[features]\ndefault=["enabled"]\nenabled=[]\n'),
                'ws/vendor/listed/Cargo.toml': '[package]\nname="listed"\nversion="1.0.0"\n',
                'outside/Cargo.toml': '[package]\nname="outside"\nversion="1.0.0"\nworkspace="../ws"\n',
            }
            for path, content in files.items():
                dest = repo/path
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(content, encoding='utf-8')
                if '[package]' in content:
                    (dest.parent/'src').mkdir()
                    (dest.parent/'src/lib.rs').touch()
            live = json.loads(subprocess.check_output(
                ['cargo', 'metadata', '--format-version', '1', '--offline'], cwd=repo/'ws'))
            docs = {path: tomllib.loads(content) for path, content in files.items()}
            docs['ws/Cargo.lock'] = tomllib.loads((repo/'ws/Cargo.lock').read_text())
            reports = static_reports(docs)
            members = sorted(Path(pkg['manifest_path']).relative_to(repo).as_posix() for pkg in live['packages']
                             if pkg['id'] in live['workspace_members'])
            self.assertEqual(members, ['outside/Cargo.toml', 'ws/app/Cargo.toml', 'ws/vendor/listed/Cargo.toml'])
            self.assertEqual(reports['ws/Cargo.toml']['workspace_members'], members)
            self.assertNotIn('workspace_manifest', reports['ws/vendor/external/Cargo.toml'])
            app = reports['ws/app/Cargo.toml']
            self.assertEqual(app['issues'], [{'reason': 'cargo_inherited_default_features_conflict'}])
            declared = next(edge for edge in app['relationships'] if edge['alias'] == '别名')
            live_app = next(pkg for pkg in live['packages'] if pkg['name'] == '苹果')
            lib = next(dep for dep in live_app['dependencies'] if dep['rename'] == '别名')
            self.assertTrue(lib['uses_default_features'])
            self.assertEqual(declared['default_features'], lib['uses_default_features'])
            self.assertIn('示例', [pkg['name'] for pkg in app['components']])
            for graph in (metadata_report(live), reports['ws/Cargo.lock']):
                self.assertEqual(graph['issues'], [])
                by_id = {pkg['id']: pkg['name'] for pkg in graph['components']}
                self.assertIn(('苹果', '示例'), [(by_id[r['from']], by_id[r['to']]) for r in graph['relationships']])

    def test_invalid_2024_override_is_not_resolved_as_disabled(self):
        docs = {'Cargo.toml': {'workspace': {'members': ['app'], 'package': {'edition': '2024'},
                                             'dependencies': {'dep': {'version': '1', 'default-features': True}}}},
                'app/Cargo.toml': {'package': {'name': 'app', 'edition': {'workspace': True}},
                                   'patch': {'crates-io': {'dep': {'path': 'other'}}},
                                   'dependencies': {'dep': {'workspace': True, 'default-features': False}}}}
        app = static_reports(docs)['app/Cargo.toml']
        self.assertIn({'reason': 'cargo_member_source_overrides_ignored'}, app['issues'])
        self.assertIn({'reason': 'cargo_inherited_default_features_conflict'}, app['issues'])
        self.assertNotIn('default_features', app['relationships'][0])
        docs['Cargo.toml']['workspace']['dependencies']['dep']['default-features'] = False
        app = static_reports(docs)['app/Cargo.toml']
        self.assertIs(app['relationships'][0]['default_features'], False)
        self.assertNotIn({'reason': 'cargo_inherited_default_features_conflict'}, app['issues'])

    def test_workspace_inheritance_renames_targets_and_unselected_definitions(self):
        roots = {'Cargo.toml': {'workspace': {
            'members': ['members/*', 'missing'], 'exclude': ['members/skip'],
            'package': {'version': '1.2.3', 'license': 'MIT OR Apache-2.0'},
            'dependencies': {'unused': '9', 'alias': {'package': 'real', 'version': '^1', 'features': ['x']}}}},
            'members/app/Cargo.toml': {'package': {'name': 'app', 'version': {'workspace': True},
                                                   'license': {'workspace': True}},
                                       'dependencies': {'local': {'path': '../../local'}},
                                       'dev-dependencies': {'testing': '=1.0'},
                                       'target': {'cfg(windows)': {'build-dependencies': {
                                           'alias': {'workspace': True, 'features': ['y'], 'optional': True}}}}},
            'local/Cargo.toml': {'package': {'name': 'local'}, 'dependencies': {'alias': {'workspace': True}}},
            'members/skip/Cargo.toml': {'package': {'name': 'skip'}, 'dependencies': {'alias': {'workspace': True}}},
            'members/sub/deeper/Cargo.toml': {'package': {'name': 'deeper'}}}
        reports = static_reports(roots)
        self.assertEqual(reports['Cargo.toml']['workspace_members'], ['local/Cargo.toml', 'members/app/Cargo.toml'])
        self.assertEqual(reports['Cargo.toml']['issues'], [{'reason': 'cargo_workspace_member_missing'}])
        result = reports['members/app/Cargo.toml']
        self.assertEqual(result['issues'], [])
        self.assertEqual([c['name'] for c in result['components']], ['app', 'local', 'testing', 'real'])
        self.assertEqual(result['components'][0]['license'], 'MIT OR Apache-2.0')
        self.assertEqual(result['components'][0]['version'], '1.2.3')
        self.assertEqual(result['components'][-1]['requirement'], '^1')
        edge = result['relationships'][-1]
        self.assertEqual((edge['group'], edge['alias'], edge['target']), ('build', 'alias', 'cfg(windows)'))
        self.assertEqual(edge['features'], ['x', 'y'])
        self.assertIs(edge['optional'], True)
        self.assertEqual(reports['local/Cargo.toml']['components'][-1]['name'], 'real')
        self.assertIn({'reason': 'cargo_workspace_dependency_unresolved'}, reports['members/skip/Cargo.toml']['issues'])

    def test_lock_edges_disambiguate_versions_and_sources_without_disclosing_urls(self):
        s1 = 'registry+https://token:secret@example.test/a'
        s2 = 'git+https://secret@example.test/b'
        doc = {'version': 4, 'package': [
            {'name': 'root', 'version': '1.0.0', 'dependencies': ['multi', 'multi 1.0.0', 'ghost', 'only',
                                                                  f'multi 2.0.0 ({s2})']},
            {'name': 'multi', 'version': '1.0.0', 'source': s1},
            {'name': 'multi', 'version': '2.0.0', 'source': s2 + '#123abc'},
            {'name': 'multi', 'version': '2.0.0', 'source': s1},
            {'name': 'only', 'version': '2.1.2'}]}
        r = static_reports({'Cargo.lock': doc})['Cargo.lock']
        self.assertEqual(len(r['components']), 5)
        self.assertEqual(r['components'][2]['source_kind'], 'git')
        self.assertEqual({e['to'] for e in r['relationships']},
                         {r['components'][i]['id'] for i in (1, 2, 4)})
        self.assertEqual({i['reason'] for i in r['issues']},
                         {'ambiguous_cargo_lock_reference', 'unresolved_cargo_lock_reference'})
        self.assertNotIn('secret', json.dumps(r))

    def test_unknown_version_invalid_inputs_and_metadata_without_resolve(self):
        for ver in (None, 1, 2, 5, True, '4'):
            r = static_reports({'Cargo.lock': {'version': ver}})['Cargo.lock']
            self.assertIn({'reason': 'unsupported_cargo_lock_version'}, r['issues'])
        r = static_reports({'Cargo.toml': {'package': {'name': 'demo'}, 'dependencies': [],
                                           'target': {'cfg(unix)': 12}},
                            'dir/Cargo.toml': {'workspace': 'bad'}})
        self.assertTrue(r['Cargo.toml']['issues'])
        self.assertTrue(r['dir/Cargo.toml']['issues'])
        r = metadata_report({'version': 1, 'workspace_members': ['local@opaque'], 'resolve': None,
                             'packages': [{'id': 'local@opaque', 'name': 'local', 'version': '0.1.0',
                                           'license_file': '/private/secret/LICENSE'}]})
        self.assertEqual(r['components'][0]['workspace_member'], True)
        self.assertIn({'reason': 'dependency_graph_unavailable'}, r['issues'])
        self.assertNotIn('secret', json.dumps(r))
        self.assertNotIn('opaque', json.dumps(r))
        self.assertTrue(metadata_report({'version': True})['issues'])

    def test_missing_workspace_and_relative_explicit_membership(self):
        docs = {'root/Cargo.toml': {'workspace': {'members': ['../app'], 'dependencies': {'lib': '3'}}},
                'app/Cargo.toml': {'package': {'name': 'app', 'workspace': '../root'},
                                   'dependencies': {'lib': {'workspace': True}}}}
        r = static_reports(docs)
        self.assertEqual(r['app/Cargo.toml']['components'][1]['requirement'], '3')
        self.assertEqual(r['root/Cargo.toml']['workspace_members'], ['app/Cargo.toml'])
        del docs['root/Cargo.toml']
        self.assertIn({'reason': 'cargo_workspace_unresolved'}, static_reports(docs)['app/Cargo.toml']['issues'])

    def test_virtual_root_overrides_and_unavailable_path_dependencies_are_reported(self):
        docs = {'Cargo.toml': {'workspace': {'members': ['app'], 'dependencies': {'pair': {'path': 'other'}}},
                               'patch': {'crates-io': {'alias': {'path': 'private'}}}},
                'app/Cargo.toml': {'package': {'name': 'app'}, 'build-dependencies': {
                    'pair': {'workspace': True}, 'external': {'path': '/private/unscanned'}}}}
        r = static_reports(docs)
        self.assertIn({'reason': 'cargo_source_overrides_require_resolution'}, r['Cargo.toml']['issues'])
        self.assertEqual(r['app/Cargo.toml']['issues'], [{'reason': 'cargo_path_dependency_unavailable'}])
        self.assertNotIn('/private/unscanned', json.dumps(r))
        docs['other/Cargo.toml'] = {'package': {'name': 'pair'}}
        r = static_reports(docs)
        self.assertEqual(r['app/Cargo.toml']['components'][1]['manifest'], 'other/Cargo.toml')

    def test_metadata_graph_retains_target_kinds_features_and_distinct_versions(self):
        doc = {'version': 1, 'workspace_members': ['x'], 'packages': [
            {'id': 'x', 'name': 'app', 'version': '1.0.0'},
            {'id': 'external-secret', 'name': 'lib', 'version': '1.1.0', 'license': 'MIT OR Apache-2.0'},
            {'id': 'other-secret', 'name': 'lib', 'version': '2.1.0'},
            {'id': 'filtered', 'name': 'excluded', 'version': '1.2.0'}],
            'resolve': {'root': 'x', 'nodes': [
                {'id': 'x', 'features': ['a'], 'deps': [
                    {'name': 'renamed', 'pkg': 'external-secret', 'dep_kinds': [
                        {'kind': None, 'target': None}, {'kind': 'build', 'target': 'cfg(windows)'}]},
                    {'name': 'lib', 'pkg': 'other-secret', 'dep_kinds': [{'kind': 'dev', 'target': None}]}]},
                {'id': 'external-secret', 'deps': [], 'features': []},
                {'id': 'other-secret', 'deps': [], 'features': ['b']}]}}
        r = metadata_report(doc)
        self.assertEqual(r['issues'], [])
        self.assertEqual(r['root'], r['components'][0]['id'])
        self.assertEqual(r['components'][0]['features'], ['a'])
        self.assertEqual(r['components'][1]['license'], 'MIT OR Apache-2.0')
        self.assertTrue(r['components'][1]['in_resolve'])
        self.assertFalse(r['components'][3]['in_resolve'])
        self.assertEqual(set(edge['group'] for edge in r['relationships']), {'normal', 'build', 'dev'})
        self.assertEqual(r['relationships'][1]['target'], 'cfg(windows)')
        self.assertNotEqual(r['relationships'][1]['to'], r['relationships'][2]['to'])
        self.assertNotIn('secret', json.dumps(r))
        self.assertEqual(r['platform_selection'], 'unknown')
        self.assertEqual(metadata_report(dict(doc, version=3))['issues'], [{'reason': 'unsupported_cargo_metadata_version'}])

    @unittest.skipUnless(shutil.which('cargo'), 'real Cargo is optional for offline Skill operation')
    def test_against_offline_cargo_with_path_dependency(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root/'Cargo.toml').write_text('[workspace]\nmembers = ["crates/*"]\nresolver = "2"\n'
                                          '[workspace.dependencies]\nrenamed={package="lib-a",path="crates/lib-a"}\n')
            for name in ('app', 'lib-a'):
                dest = root/'crates'/name
                (dest/'src').mkdir(parents=True)
                (dest/'src/lib.rs').touch()
                manifest = f'[package]\nname="{name}"\nversion="0.1.0"\nedition="2021"\nlicense="MIT"\n'
                if name == 'app':
                    manifest += ('[dependencies]\nrenamed={workspace=true,optional=true}\n'
                                 '[features]\ndefault=["multi"]\nmulti=["dep:renamed", "renamed?/unicode"]\n')
                else:
                    manifest += '[features]\nunicode=[]\n'
                (dest/'Cargo.toml').write_text(manifest)
            subprocess.run(['cargo', 'generate-lockfile', '--offline'], cwd=root, check=True, capture_output=True)
            meta = json.loads(subprocess.check_output(['cargo', 'metadata', '--format-version', '1',
                                                       '--locked', '--offline'], cwd=root))
            docs = {p.relative_to(root).as_posix(): tomllib.loads(p.read_text()) for p in root.rglob('Cargo.*')}
            static = static_reports(docs)
            live = metadata_report(meta)
            self.assertEqual(live['issues'], [])
            self.assertEqual(static['Cargo.lock']['issues'], [])
            self.assertEqual(len(live['relationships']), 1)
            self.assertEqual(live['relationships'][0]['alias'], 'renamed')
            activated = {c['name']: c['features'] for c in live['components']}
            self.assertEqual(activated, {'app': ['default', 'multi'], 'lib-a': ['unicode']})
            self.assertEqual([c['name'] for c in static['crates/app/Cargo.toml']['components']], ['app', 'lib-a'])
            self.assertEqual({c['name'] for c in live['components']},
                             {c['name'] for c in static['Cargo.lock']['components']})
            self.assertNotIn(str(root), json.dumps(live))
