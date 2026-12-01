import copy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tooling/src'))
from yunxia.project.pylock_dependencies import pip_report, pylock_report

FIXTURE = ROOT / 'tooling/fixtures/dependencies/python-reports'


class StandardPythonEvidence(unittest.TestCase):
    def test_native_pylock_and_pip_fixture_preserve_evidence_kind(self):
        lock = pylock_report(tomllib.loads((FIXTURE / 'pylock.release.toml').read_text()))
        report = pip_report(json.loads((FIXTURE / 'pip-report.json').read_bytes()))
        for source in (lock, report):
            self.assertEqual(source['issues'], [])
            self.assertEqual(source['graph_evidence'], 'not_provided')
            self.assertEqual(source['relationships'], [])
            self.assertEqual({c['name']: c['version'] for c in source['components']},
                             {'yx-report-core': '1.1.0', 'yx-report-leaf': '0.3.0', 'yx-report-docs': '2.0.0'})
            leaf, = [c for c in source['components'] if c['name'] == 'yx-report-leaf']
            artifact, = leaf['artifacts']
            self.assertEqual(artifact['kind'], 'wheel')
            self.assertEqual(artifact['filename'], 'yx_report_leaf-0.3.0-py3-none-any.whl')
            self.assertTrue(artifact['hashes']['sha256'])
        self.assertEqual(lock['evidence_kind'], 'locked')
        self.assertEqual(report['evidence_kind'], 'reported_selection')
        root, = [c for c in report['components'] if c['requested']]
        self.assertEqual(root['requested_extras'], ['docs'])
        self.assertFalse(root['is_direct'])
        self.assertIn({'requirement': 'yx-report-docs==2.0.0; extra == "docs"'}, root['declared_requirements'])

    def test_pylock_nested_source_selectors_and_conditional_versions(self):
        secret = 'https://auth:token@secret.example/repository'
        directory = {'name': 'pkg', 'marker': "python_version<'3.13'", 'directory': {'path': '/local-private'}}
        vcs = {'name': 'pkg', 'marker': "python_version>='3.13'", 'vcs': {'type': 'git', 'url': secret, 'commit-id': 'a'*40}}
        root = {'name': 'app', 'directory': {'path': '.'}, 'dependencies': [
            {'name': 'pkg', 'vcs': {'url': secret}}, {'directory': {'path': '/local-private'}},
            {'name': 'pkg'}, {'name': 'missing'}]}
        out = pylock_report({'lock-version': '1.0', 'created-by': 'test',
                             'environments': ["python_version >= '3.11'"], 'requires-python': '>=3.11',
                             'extras': ['docs'], 'dependency-groups': ['dev'], 'default-groups': ['main'],
                             'packages': [root, directory, vcs]})
        self.assertEqual(out['relationships'], [{'from': 'package-0', 'to': 'package-2'},
                                               {'from': 'package-0', 'to': 'package-1'}])
        self.assertEqual([r['name'] for r in out['unresolved']], ['pkg', 'missing'])
        self.assertEqual(out['graph_evidence'], 'partial_audit_dependencies')
        self.assertEqual(out['components'][2]['marker'], vcs['marker'])
        self.assertNotEqual(out['components'][1]['source_sha256'], out['components'][2]['source_sha256'])
        self.assertNotIn('version', out['components'][1])
        self.assertEqual(out['components'][2]['artifacts'][0]['commit_id'], 'a'*40)
        self.assertEqual((out['environments'], out['extras'], out['default_groups'], out['dependency_groups']),
                         (["python_version >= '3.11'"], ['docs'], ['main'], ['dev']))
        for text in ('/local-private', 'secret.example', 'auth:token'):
            self.assertNotIn(text, json.dumps(out))

    def test_pylock_explicit_empty_lists_and_alternative_artifacts(self):
        sha = '00'*32
        p = {'name': 'core', 'version': '1.0', 'dependencies': [], 'index': 'https://private.example/index',
             'sdist': {'url': 'https://private.example/dist/core-1.0.tar.gz', 'hashes': {'sha256': sha}},
             'wheels': [{'name': 'core-1.0-py3-none-any.whl', 'path': 'wheels/core-private.whl',
                         'size': 323, 'hashes': {'sha256': sha}}]}
        out = pylock_report({'lock-version': '1.0', 'created-by': 'test', 'packages': [p]})
        self.assertEqual(out['issues'], [])
        self.assertEqual(out['graph_evidence'], 'explicit_audit_dependencies')
        sdist, wheel = out['components'][0]['artifacts']
        self.assertEqual((sdist['filename'], wheel['filename'], wheel['size']),
                         ('core-1.0.tar.gz', 'core-1.0-py3-none-any.whl', 323))
        self.assertNotIn('private', json.dumps(out))

    def test_pylock_invalid_fields_do_not_manufacture_edges(self):
        valid = {'name': 'valid', 'directory': {'path': '.'}, 'dependencies': [{'name': 'damaged'}]}
        invalid = {'name': 'damaged', 'directory': {}, 'wheels': ['broken'], 'version': [1]}
        base = {'lock-version': '1.0', 'created-by': 'seed', 'packages': [valid, invalid]}
        out = pylock_report(base)
        self.assertEqual(out['relationships'], [])
        self.assertIn('missing_or_conflicting_pylock_sources', {i['reason'] for i in out['issues']})
        self.assertTrue(pylock_report({**base, 'packages': {}})['issues'])
        self.assertEqual(pylock_report({**base, 'lock-version': '2.0'})['components'], [])

    def test_pylock_missing_source_version_is_allowed_and_malformed_selectors_stay_unresolved(self):
        # 1.0 recommends versions for distributions; it allows omission for any package.
        wheel = {'name': 'lib', 'wheels': [{'url': 'http://example.invalid/lib-1.0-py3-none-any.whl',
                                            'hashes': {'sha256': '0' * 64}}]}
        root = {'name': 'root', 'directory': {'path': '.'}, 'dependencies': [{'name': 'lib'}]}
        doc = {'lock-version': '1.0', 'created-by': 'seed', 'packages': [root, wheel]}
        out = pylock_report(doc)
        self.assertEqual(out['issues'], [])
        self.assertNotIn('version', out['components'][1])
        self.assertEqual(out['relationships'], [{'from': 'package-0', 'to': 'package-1'}])
        root['dependencies'] = [{}, 123, {'name': ['lib']}, {'wheels': wheel['wheels']}]
        doc['packages'].append({'wheels': wheel['wheels']})
        out = pylock_report(doc)
        self.assertTrue(out['issues'])
        self.assertEqual(out['relationships'], [])

    def test_pip_direct_url_request_flags_and_private_metadata(self):
        doc = json.loads((FIXTURE / 'pip-report.json').read_bytes())
        item = doc['install'][0]
        item.update(is_direct=True, requested=False)
        item.pop('requested_extras', None)
        item['download_info'] = {'url': 'https://token@secret.example/secret-path', 'vcs_info': {
            'vcs': 'git', 'requested_revision': 'hidden-branch', 'commit_id': 'b'*40}}
        meta = item['metadata']
        meta['license_expression'] = 'MIT OR Apache-2.0'
        meta['requires_dist'] = ['down @ https://token@secret.example/archive ; python_version < "3.13"']
        out = pip_report(doc)
        d = out['components'][0]
        self.assertEqual(out['relationships'], [])
        self.assertEqual(d['license_expression'], 'MIT OR Apache-2.0')
        self.assertTrue(d['is_direct'])
        self.assertFalse(d['requested'])
        self.assertEqual(d['artifacts'][0]['commit_id'], 'b'*40)
        dep, = d['declared_requirements']
        self.assertEqual(dep['marker'], 'python_version < "3.13"')
        self.assertEqual(dep['name'], 'down')
        self.assertEqual(dep['requirement_sha256'], hashlib.sha256(meta['requires_dist'][0].encode()).hexdigest())
        for secret in ('secret.example', 'secret-path', 'token@', 'hidden-branch'):
            self.assertNotIn(secret, json.dumps(out))

    def test_pip_empty_incremental_selection_and_unknown_version(self):
        original = json.loads((FIXTURE / 'pip-report.json').read_bytes())
        doc = {**original, 'install': []}
        out = pip_report(doc)
        self.assertEqual((out['issues'], out['components'], out['relationships']), ([], [], []))
        self.assertEqual(pip_report({**doc, 'version': '2'})['issues'][0]['reason'], 'unsupported_pip_report_version')
        corrupt = copy.deepcopy(original)
        item = corrupt['install'][0]
        item.update(requested='yes', requested_extras=['docs'])
        item['download_info'] = {'archive_info': {}, 'dir_info': {}, 'url': 'file:///local-private'}
        self.assertTrue(pip_report(corrupt)['issues'])
        self.assertNotIn('local-private', json.dumps(pip_report(corrupt)))
        self.assertTrue(pip_report({**doc, 'environment': {}})['issues'])

    def test_conflicting_pip_hashes_are_flagged_and_authoritative_hashes_retained(self):
        doc = json.loads((FIXTURE / 'pip-report.json').read_bytes())
        archive = doc['install'][0]['download_info']['archive_info']
        expected = archive['hashes']['sha256']
        archive['hash'] = 'sha256=' + '0' * 64
        out = pip_report(doc)
        self.assertIn('conflicting_pip_archive_hash', [i['reason'] for i in out['issues']])
        self.assertEqual(out['components'][0]['artifacts'][0]['hashes']['sha256'], expected)
        archive['hash'] = 'sha256=' + expected.upper()
        self.assertEqual(pip_report(doc)['issues'], [])

    def test_native_comparison_rejects_an_extra_selection_shadowed_by_its_name(self):
        import runpy
        verifier = runpy.run_path(str(ROOT / 'tooling/ci/verify_pylock_reports.py'))
        doc = json.loads((FIXTURE / 'pip-report.json').read_bytes())
        duplicate = copy.deepcopy(doc['install'][1])
        duplicate['metadata']['version'] = '99.0'
        doc['install'].insert(0, duplicate)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            verifier['wheels'](root)
            report = root / 'duplicate.json'
            report.write_text(json.dumps(doc), encoding='utf-8')
            with self.assertRaisesRegex(AssertionError, 'Unexpected package or artifact count'):
                verifier['check_pair'](FIXTURE / 'pylock.release.toml', report, root)

    def test_legacy_archive_hash_and_missing_hash(self):
        doc = json.loads((FIXTURE / 'pip-report.json').read_bytes())
        item = doc['install'][0]
        hash_value = 'ba' * 32
        item['download_info'] = {'url': 'https://source.example/file.tgz', 'archive_info': {'hash': 'sha256=' + hash_value}}
        out = pip_report(doc)
        self.assertEqual(out['components'][0]['artifacts'][0]['hashes'], {'sha256': hash_value})
        item['download_info']['archive_info'] = {}
        out = pip_report(doc)
        self.assertEqual(out['issues'], [])
        self.assertNotIn('hashes', out['components'][0]['artifacts'][0])


if __name__ == '__main__':
    unittest.main()
