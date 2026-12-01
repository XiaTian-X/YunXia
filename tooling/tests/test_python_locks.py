"""Offline checks for native uv and Poetry locks and their schema boundaries."""
import json
from pathlib import Path
import sys
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tooling/src'))
from yunxia.project.python_locks import python_lock_report


def uv(packages, **fields):
    return python_lock_report('uv.lock', {'version': 1, 'requires-python': '>=3.11', 'package': packages, **fields})


def poetry(packages, schema='2.1', **fields):
    return python_lock_report('poetry.lock', {'metadata': {'lock-version': schema}, 'package': packages, **fields})


def registry_package(name, version='1.0', **fields):
    return {'name': name, 'version': version, 'source': {'registry': 'https://private.test/simple'}, **fields}


def graph(report):
    names = {n['id']: n['name'] for n in report['components']}
    return {(names[e['from']], names[e['to']], e.get('group_name')) for e in report['relationships']}


class PythonLocks(unittest.TestCase):
    def test_fixed_native_locks_record_packages_edges_and_optional_selections(self):
        for tool in ('uv', 'poetry'):
            with self.subTest(tool=tool):
                path = ROOT / 'tooling/fixtures/dependencies/python-locks' / tool / (tool + '.lock')
                result = python_lock_report(path.name, tomllib.loads(path.read_text()))
                components = {c['name']: c for c in result['components']}
                self.assertEqual(result['issues'], [])
                self.assertEqual(result['unresolved'], [])
                self.assertEqual(result['evidence_kind'], 'locked')
                expected = {'yx-lock-core': '1.1.0', 'yx-lock-leaf': '1.0.4', 'yx-lock-docs': '3.0.0',
                            'yx-lock-qa': '2.0.0'}
                edges = {('yx-lock-core', 'yx-lock-leaf', None)}
                if tool == 'uv':
                    expected['yx-lock-app'] = '0.1.0'
                    self.assertEqual(result['revision'], 3)
                    self.assertEqual(components['yx-lock-app']['role'], 'project')
                    edges.update([('yx-lock-app', 'yx-lock-core', None), ('yx-lock-app', 'yx-lock-docs', 'docs'),
                                  ('yx-lock-app', 'yx-lock-qa', 'qa')])
                else:
                    self.assertEqual(result['format_version'], '2.1')
                    self.assertEqual(components['yx-lock-qa']['groups'], ['qa'])
                    self.assertEqual(components['yx-lock-docs']['marker'], 'extra == "docs"')
                    self.assertIs(components['yx-lock-docs']['optional'], True)
                    self.assertEqual(result['root_extras'], {'docs': ['yx-lock-docs']})
                self.assertEqual({n: c['version'] for n, c in components.items()}, expected)
                self.assertEqual(graph(result), edges)
                self.assertTrue(all('license' not in c for c in components.values()))

    def test_uv_exact_identity_conditional_edges_and_private_sources(self):
        a = {'git': 'https://user:private@host/a.git#123'}
        b = {'url': 'https://private.test/p.whl?token=secret', 'subdirectory': 'private'}
        marker = "sys_platform == 'win32'"
        parent = registry_package('My.APP', dependencies=[
            {'name': 'foo_bar', 'version': '1.0', 'source': a, 'marker': marker, 'extra': ['My_EXTRA']},
            {'name': 'FOO-bar', 'version': '1.0', 'source': b},
            {'name': 'foo.bar', 'version': '2.0', 'source': b},
            {'name': 'foo-bar'}, {'name': 'foo-bar', 'source': b}, {'name': 'foo-bar', 'version': '2.0'},
            {'name': 'missing'}])
        result = uv([parent, registry_package('Foo_Bar', '1.0', source=a),
                     registry_package('foo.bar', '1.0', source=b),
                     registry_package('foo-bar', '2.0', source=b, **{'resolution-markers': [marker]})],
                    **{'resolution-markers': [marker], 'manifest': {'members': ['My.App']}})
        self.assertEqual([e['to'] for e in result['relationships']], ['package-1', 'package-2', 'package-3'])
        self.assertEqual(result['relationships'][0]['marker'], marker)
        self.assertEqual(result['relationships'][0]['requested_extras'], ['my-extra'])
        self.assertEqual(result['resolution_markers'], [marker])
        self.assertEqual(result['components'][3]['resolution_markers'], [marker])
        self.assertEqual(result['workspace_members'], ['my-app'])
        self.assertEqual(len(result['unresolved']), 4)
        self.assertNotEqual(result['components'][1]['source_sha256'], result['components'][2]['source_sha256'])
        self.assertNotIn('private', json.dumps(result))
        self.assertNotIn('secret', json.dumps(result))

    def test_uv_dynamic_package_and_legacy_tables_do_not_invent_nodes_or_versions(self):
        for revision in (None, 0, 1, 2, 3):
            with self.subTest(revision=revision):
                data = {'version': 1, 'requires-python': '>=3.11', 'distribution': [
                    {'name': 'app', 'source': {'editable': '.'},
                     'metadata': {'requires-dist': [{'name': 'not-a-resolved-dependency'}]},
                     'dependency-groups': {'Test': [{'name': 'local-lib'}]}},
                    {'name': 'local-lib', 'source': {'directory': '../private/lib'}}]}
                if revision is not None:
                    data['revision'] = revision
                report = python_lock_report('uv.lock', data)
                self.assertEqual(report['revision'], revision or 0)
                self.assertEqual(graph(report), {('app', 'local-lib', 'test')})
                self.assertEqual(report['issues'], [])
                self.assertTrue(all('version' not in c for c in report['components']))
        duplicate = uv([registry_package('p'), registry_package('P')], conflicts=[[{'extra': 'a'}, {'extra': 'b'}]])
        self.assertEqual({i['reason'] for i in duplicate['issues']},
                         {'duplicate_uv_package_id', 'uv_conflicting_groups_or_extras_require_review'})

    def test_uv_only_manifest_members_receive_workspace_role(self):
        packages = [{'name': 'app', 'source': {'editable': '.'}},
                    {'name': 'member', 'source': {'editable': 'libs/member'}},
                    {'name': 'other-local', 'source': {'virtual': 'libs/external'}},
                    registry_package('external')]
        report = uv(packages, manifest={'members': ['App', 'Member']})
        self.assertEqual(report['issues'], [])
        self.assertEqual([c.get('role') for c in report['components']], ['project', 'workspace', None, None])
        packages.append({'name': 'member', 'source': {'virtual': '../other/member'}})
        ambiguous = uv(packages, manifest={'members': ['member', 'external']})
        self.assertEqual(len(ambiguous['issues']), 2)
        self.assertTrue(all(i['reason'] == 'unresolved_uv_workspace_member' for i in ambiguous['issues']))
        self.assertFalse(any(c.get('role') == 'workspace' for c in ambiguous['components']))

    def test_poetry_multiple_versions_sources_conditions_and_unresolved(self):
        marker = "python_version >= '3.11'"
        deps = {'foo': [{'version': '>=2,<3', 'markers': marker, 'extras': ['OPT'], 'optional': True},
                        {'version': '1.0.0', 'source': 'backup'}, '*', '>=9'],
                'filedep': {'url': 'https://private.test/w.whl'}}
        registry = {'type': 'legacy', 'url': 'https://private.test/repo', 'reference': 'backup'}
        result = poetry([{'name': 'base', 'version': '1.0', 'dependencies': deps},
                         {'name': 'foo', 'version': '1.0'},
                         {'name': 'foo', 'version': '1.0', 'source': registry},
                         {'name': 'foo', 'version': '2.1', 'markers': {'qa': marker}, 'groups': ['qa']},
                         {'name': 'filedep', 'version': '3.1', 'source': {'type': 'url',
                          'url': 'https://private.test/w.whl'}}])
        resolved = result['relationships']
        self.assertEqual([e['to'] for e in resolved], ['package-3', 'package-2', 'package-4'])
        self.assertEqual(resolved[0]['requested_extras'], ['opt'])
        self.assertEqual(resolved[0]['marker'], marker)
        self.assertIs(resolved[0]['optional'], True)
        self.assertEqual(result['components'][3]['group_markers'], {'qa': marker})
        self.assertEqual([i['reason'] for i in result['issues']],
                         ['ambiguous_python_dependency', 'unresolved_python_dependency'])
        self.assertEqual([e['requirement'] for e in result['unresolved']], ['*', '>=9'])
        self.assertNotIn('private', json.dumps(result))

    def test_poetry_directory_dependency_is_relative_to_locked_parent_source(self):
        def src(url):
            return {'type': 'directory', 'url': url}
        pkgs = [
            {'name': 'app', 'version': '1', 'source': src('libs/app'), 'dependencies': {'dep': {'path': '../dep'}}},
            {'name': 'dep', 'version': '1', 'source': src('../dep')},
            {'name': 'dep', 'version': '1', 'source': src('libs/dep')}]
        result = poetry(pkgs)
        self.assertEqual([e['to'] for e in result['relationships']], ['package-2'])
        self.assertEqual(result['issues'], [])
        self.assertNotIn('libs/', json.dumps(result))

    def test_poetry_legacy_group_metadata_and_extras(self):
        pkg = {'name': 'Tool.Example', 'version': '1!1.0.post1', 'extras': {'Doc_Files': ['sphinx (>=4)']},
               'python-versions': '^3.8'}
        for schema in ('1.1', '2.0', '2.1'):
            with self.subTest(schema=schema):
                fields = {'category': 'dev'} if schema == '1.1' else {'groups': ['dev']} if schema == '2.1' else {}
                result = poetry([{**pkg, **fields}], schema)
                node, = result['components']
                self.assertEqual(result['issues'], [])
                self.assertEqual(node['name'], 'tool-example')
                self.assertEqual(node['extras'], {'doc-files': ['sphinx (>=4)']})
                self.assertEqual(node.get('groups'), ['dev'] if fields else None)
                self.assertEqual(node['version'], pkg['version'])
                self.assertEqual(node['requires_python'], '^3.8')

    def test_future_and_malformed_documents_do_not_count_as_coverage(self):
        for doc in ({'version': True}, {'version': '1'}, {'version': 2}, {'version': 1, 'revision': 4},
                    {'version': 1, 'revision': True}, {'version': 1, 'revision': -1}):
            self.assertEqual(python_lock_report('uv.lock', doc)['issues'][0]['reason'], 'unsupported_uv_lock_version')
        for version in (None, '2.2', '1.0', 2.1):
            self.assertEqual(poetry([], version)['issues'][0]['reason'], 'unsupported_poetry_lock_version')
        self.assertEqual(poetry([])['issues'], [])
        self.assertEqual(uv([])['issues'], [])
        self.assertTrue(uv([], distribution=[])['issues'])
        for doc in (None, {'metadata': []}, {'metadata': {'lock-version': '2.1'}}):
            self.assertTrue(python_lock_report('poetry.lock', doc)['issues'])
        result = uv([registry_package('app', dependencies=[{'name': 'bad'}, {'name': 'missing-version'}]),
                     {'name': 'bad', 'version': '2.1', 'source': {'future': 'https://private.invalid'}},
                     {'name': 'missing-version', 'source': {'registry': 'https://private.invalid'}}])
        self.assertFalse(result['relationships'])
        self.assertEqual(len(result['unresolved']), 2)
        self.assertNotIn('private', json.dumps(result))

    def test_malformed_selections_do_not_leak_raw_urls_paths_or_names(self):
        secret = 'https://name:private@host/file'
        result = poetry([{'name': 'app', 'version': '1', 'dependencies': {
            'recv': {'version': secret, 'extras': [secret], 'markers': secret}, secret: []},
            'markers': {secret: secret}, 'groups': [secret], 'extras': {secret: [secret]}},
            {'name': 'recv', 'version': '1', 'source': {'type': {}, 'url': secret}}],
            extras={'test': [secret]})
        self.assertNotIn('private', json.dumps(result))
        self.assertTrue(result['issues'])
        self.assertFalse(result['relationships'])
        self.assertEqual(len(result['unresolved']), 1)

    def test_poetry_constraints_do_not_connect_an_unproven_single_candidate(self):
        cases = [
            ('^1', '1.9.8', True), ('^1', '2.0.0', False), ('^0.0.2', '0.0.3', False),
            ('~1.2', '1.3', False), ('~=1.2', '1.9', True), ('~=1.2.2', '1.3.0', False),
            ('~=1.2.3.4', '1.2.4', True), ('~=1.2.3.4', '1.3.0', False),
            ('^0.0.0.1', '0.0.0.2', True), ('^0.0.0.1', '0.0.1', False),
            ('==1.2.*', '1.2.7', True), ('!=1.2.*', '1.2.0', False), ('^1 || ^3', '3.0', True),
            ('^1 || ^3', '2.5', False), ('==1.0a1', '1.0a1', True),
            ('>=1.0a1', '2.0', False), ('~invalid', '2.0', False), ('^1', '1.0rc1', False),
        ]
        for requirement, version, resolved in cases:
            with self.subTest(requirement=requirement, version=version):
                result = poetry([{'name': 'root', 'version': '1', 'dependencies': {'dep': requirement}},
                                 {'name': 'dep', 'version': version}])
                self.assertEqual(bool(result['relationships']), resolved)
                self.assertEqual(bool(result['unresolved']), not resolved)
                self.assertEqual(bool(result['issues']), not resolved)

    def test_poetry_four_part_release_keeps_both_eligible_candidates(self):
        for constraint, versions in [('~=1.2.3.4', ('1.2.3.4', '1.2.4')),
                                     ('^0.0.0.1', ('0.0.0.1', '0.0.0.2'))]:
            with self.subTest(constraint=constraint):
                root = {'name': 'root', 'version': '1', 'dependencies': {'dep': constraint}}
                result = poetry([root, *({'name': 'dep', 'version': v} for v in versions)])
                self.assertEqual(result['relationships'], [])
                self.assertEqual(result['issues'][0]['reason'], 'ambiguous_python_dependency')
                self.assertEqual(result['unresolved'][0]['requirement'], constraint)

    def test_invalid_toml_types_in_qualifiers_remain_reviewable(self):
        import datetime
        for bad in ([{'unexpected': 'value'}], datetime.date(2026, 1, 1), {'ref': 'nested'}, True):
            for field in ('version', 'markers', 'optional', 'extras', 'path', 'source'):
                with self.subTest(field=field, bad=bad):
                    if field == 'optional' and type(bad) is bool:
                        continue
                    result = poetry([{'name': 'root', 'version': '1', 'dependencies': {'dep': {field: bad}}},
                                     {'name': 'dep', 'version': '2.0'}])
                    self.assertEqual(len(result['unresolved']), 1)
                    self.assertFalse(result['relationships'])
                    json.dumps(result)


if __name__ == '__main__':
    unittest.main()
