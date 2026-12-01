import json
import hashlib
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tooling/src'))
from yunxia.project.node_locks import pnpm_report, yarn_report


class NodeLocks(unittest.TestCase):
    def test_peer_instances_importers_aliases_and_workspace_links(self):
        text = """lockfileVersion: '9.0'
importers:
  .:
    dependencies:
      app: {specifier: 'workspace:*', version: 'link:packages/app'}
      alias: {specifier: 'npm:adapter@1', version: 'adapter@1.0.0(host@2.0.0)'}
  packages/app:
    devDependencies:
      app: {specifier: 'workspace:*', version: 'link:'}
      adapter:
        specifier: ^1
        version: 1.0.0(host@1.0.0)
packages:
  adapter@1.0.0:
    peerDependencies: {host: '>=1'}
    peerDependenciesMeta:
      host: {optional: true}
  host@1.0.0: {}
  host@2.0.0: {}
snapshots:
  adapter@1.0.0(host@1.0.0):
    dependencies: {host: 1.0.0}
  adapter@1.0.0(host@2.0.0):
    optionalDependencies: {host: 2.0.0}
  host@1.0.0: {}
  host@2.0.0: {}
"""
        r = pnpm_report(text)
        self.assertEqual(r['issues'], [])
        self.assertEqual(r['format_version'], '9.0')
        main, workspace, first, second, host1, host2 = r['components']
        self.assertEqual((main['role'], workspace['name']), ('project', 'packages/app'))
        self.assertNotEqual(first['peer_context_sha256'], second['peer_context_sha256'])
        self.assertEqual(first['peer_requirements'], [{'name':'host', 'requirement':'>=1', 'optional':True}])
        edges = {(e['from'], e['to'], e['alias'], e['group']) for e in r['relationships']}
        self.assertEqual(edges, {(main['id'], workspace['id'], 'app', 'dependencies'),
                                 (main['id'], second['id'], 'alias', 'dependencies'),
                                 (workspace['id'], first['id'], 'adapter', 'devDependencies'),
                                 (workspace['id'], workspace['id'], 'app', 'devDependencies'),
                                 (first['id'], host1['id'], 'host', 'dependencies'),
                                 (second['id'], host2['id'], 'host', 'optionalDependencies')})

    def test_unsupported_missing_snapshots_and_private_sources(self):
        r = pnpm_report("lockfileVersion: '6.0'\n")
        self.assertEqual(r['issues'][0]['reason'], 'unsupported_pnpm_lock_version')
        private = 'https://token@secret.invalid/private.tgz'
        r = pnpm_report(f"""lockfileVersion: 9.0
importers:
  .:
    dependencies:
      sample: {{specifier: '{private}', version: '{private}'}}
packages:
  'sample@{private}': {{version: 1.2.3}}
""")
        self.assertNotIn('secret.invalid', json.dumps(r))
        component = r['components'][1]
        self.assertEqual((component['name'], component['version'], component['role']),
                         ('sample', '1.2.3', 'package_metadata'))
        self.assertEqual(r['relationships'], [])
        self.assertEqual({i['reason'] for i in r['issues']},
                         {'pnpm_snapshot_not_recorded','unresolved_node_lock_reference'})

    def test_classic_multiple_selectors_and_explicit_edges(self):
        text = """# yarn lockfile v1

"@scope/a@^1", "@scope/a@~1.0":
  version "1.0.0"
  resolved "https://private.example/@scope/a.tgz"
b@^2:
  version "2.0.0"
  dependencies:
    "@scope/a" "~1.0"
  optionalDependencies:
    unresolved "2.0.0"
"""
        r = yarn_report(text)
        first, second = r['components']
        self.assertEqual(first['name'], '@scope/a')
        self.assertEqual([d['requirement'] for d in first['descriptors']], ['^1', '~1.0'])
        self.assertNotIn('private.example', json.dumps(r))
        self.assertEqual(r['relationships'], [{'from':second['id'], 'to':first['id'], 'alias':'@scope/a',
                                              'group':'dependencies', 'requirement':'~1.0'}])
        self.assertEqual(r['issues'], [{'reason':'unresolved_node_lock_reference','component':second['id'],
                                       'alias':'unresolved', 'group':'optionalDependencies',
                                       'reference_sha256':hashlib.sha256(b'2.0.0').hexdigest()}])

    def test_each_unresolved_link_and_group_stays_visible_without_source_paths(self):
        r = pnpm_report("""lockfileVersion: 9.0
importers:
  .:
    dependencies:
      a: {specifier: 'workspace:*', version: 'link:../private/one'}
      b: {specifier: 'workspace:*', version: 'link:../private/two'}
    optionalDependencies:
      a: {specifier: 'workspace:*', version: 'link:../private/three'}
""")
        self.assertFalse(r['relationships'])
        self.assertNotIn('private', json.dumps(r))
        self.assertEqual({(i['alias'], i['group']) for i in r['issues']},
                         {('a','dependencies'), ('b','dependencies'), ('a','optionalDependencies')})
        self.assertEqual(len({i['reference_sha256'] for i in r['issues']}), 3)

    def test_pnpm_platform_and_optional_metadata_are_reported_without_filtering(self):
        r = pnpm_report("""lockfileVersion: 9.0
importers: {".": {}}
packages:
  native@1.0.0:
    os: [linux, '!darwin']
    cpu: [arm64]
    libc: [glibc]
snapshots:
  native@1.0.0: {optional: true}
""")
        _, native = r['components']
        self.assertEqual(r['issues'], [])
        self.assertEqual([native[k] for k in ('optional','os','cpu','libc')],
                         [True, ['linux','!darwin'], ['arm64'], ['glibc']])

    def test_pnpm_bundled_dependencies_need_separate_artifact_evidence(self):
        lock = """lockfileVersion: '9.0'
importers:
  .:
    dependencies:
      bundler: {specifier: 'file:bundler.tgz', version: 'file:bundler.tgz'}
packages:
  bundler@file:bundler.tgz:
    version: 1.0.0
    bundledDependencies: BUNDLED
  embedded@2.0.0: {}
snapshots:
  bundler@file:bundler.tgz: {}
  embedded@2.0.0: {}
"""
        for field, names in (('[embedded]', ['embedded']), ('true', True)):
            with self.subTest(field=field):
                r = pnpm_report(lock.replace('BUNDLED', field))
                root, bundler, _ = r['components']
                self.assertEqual(bundler['bundled_dependencies'], names)
                self.assertEqual(r['issues'], [{'reason':'pnpm_bundled_contents_require_inspection',
                                                'component':bundler['id']}])
                self.assertEqual([(e['from'], e['to']) for e in r['relationships']],
                                 [(root['id'], bundler['id'])])
        self.assertEqual(pnpm_report(lock.replace('BUNDLED', 'false'))['issues'], [])

    def test_classic_exact_versions_and_aliases_including_an_unspecified_range(self):
        text = """# yarn lockfile v1
"alias@npm:@scope/real", "@scope/real@^1":
  version "1.0.0"
  resolved "https://fixture.invalid/first.tgz"
"@scope/real@^2":
  version "2.0.0"
  resolved "https://fixture.invalid/second.tgz"
consumer@1:
  version "1.0.0"
  dependencies:
    alias "npm:@scope/real"
    "@scope/real" "^2"
"""
        r = yarn_report(text)
        first, second, parent = r['components']
        self.assertEqual((first['name'], second['name']), ('@scope/real','@scope/real'))
        self.assertEqual(r['issues'], [])
        self.assertEqual([(e['from'], e['alias'], e['to']) for e in r['relationships']],
                         [(parent['id'], 'alias', first['id']), (parent['id'], '@scope/real', second['id'])])
        self.assertNotEqual(first['locator_sha256'], second['locator_sha256'])
        changed = yarn_report(text.replace('first.tgz', 'custom-source.tgz'))
        self.assertNotEqual(first['locator_sha256'], changed['components'][0]['locator_sha256'])
        ambiguous = yarn_report(text.replace('"@scope/real@^1"', '"other@^1"'))
        self.assertIsNone(ambiguous['components'][0]['name'])
        self.assertEqual([e['alias'] for e in ambiguous['relationships']], ['@scope/real'])

    def test_berry_explicit_optional_and_peer_edges_are_distinct(self):
        text = """__metadata:
  version: 8
"lib@npm:^1, lib@npm:~1.0":
  version: 1.0.2
  resolution: "lib@npm:1.0.2"
"app@workspace:.":
  version: 0.0.0-use.local
  resolution: "app@workspace:."
  dependencies:
    lib: "npm:^1"
  dependenciesMeta:
    lib:
      optional: true
  peerDependencies:
    lib: "^1"
"""
        r = yarn_report(text)
        self.assertFalse(r['issues'])
        lib, app = r['components']
        self.assertEqual(app['role'], 'project')
        self.assertEqual(r['relationships'], [{'from':app['id'],'to':lib['id'],'alias':'lib',
                                              'group':'optionalDependencies', 'requirement':'^1'}])
        self.assertEqual(app['peer_requirements'], [{'name':'lib','requirement':'^1'}])

    def test_berry_platform_conditions_preserve_disjunctions_and_negation(self):
        conditions = '(os=linux | !os=win32) & cpu=arm64 & libc=musl'
        lock = """__metadata: {version: 8}
"native@npm:1.0.0":
  version: 1.0.0
  resolution: "native@npm:1.0.0"
  conditions: PLACEHOLDER
"""
        report = yarn_report(lock.replace('PLACEHOLDER', conditions))
        self.assertEqual(report['components'][0]['conditions'], conditions)
        self.assertEqual(report['issues'], [])
        invalid = yarn_report(lock.replace('PLACEHOLDER', 'os=file:private/path'))
        self.assertNotIn('conditions', invalid['components'][0])
        self.assertNotIn('private/path', json.dumps(invalid))
        self.assertEqual(invalid['issues'][0]['reason'], 'invalid_yarn_platform_conditions')

    def test_ambiguous_selectors_and_invalid_structure_do_not_invent_edges(self):
        r = yarn_report("""# yarn lockfile v1
a@1:
  version "1.0.0"
a@1:
  version "1.1.0"
b@1:
  version "1.0.0"
  dependencies:
    a "1"
""")
        self.assertEqual(r['relationships'], [])
        self.assertEqual({i['reason'] for i in r['issues']}, {'duplicate_yarn_descriptor','unresolved_node_lock_reference'})
        for content in ('# yarn lockfile v1\na@1:\n  version "1"\n  version "unknown"\n',
                        '# yarn lockfile v1\na@1:\n  version "1"\n    invalid hierarchy\n',
                        '__metadata: &x {version: 8}\nalias: *x\n',
                        '__metadata:\n  version: 8\n  version: 9\n'):
            with self.subTest(content=content):
                r = yarn_report(content)
                self.assertTrue(r['issues'])
                self.assertEqual(r['components'], [])
        self.assertEqual(yarn_report('__metadata: {version: 10}\n')['issues'][0]['reason'],
                         'unsupported_yarn_lock_version')
