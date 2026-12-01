"""Public CLI coverage across npm, standard Python locks, and explicitly imported native reports."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tooling/ci'))
from ecosystem_matrix import select


def project_files():
    def npm(name):
        return json.dumps({'name': 'fixture', 'lockfileVersion': 3, 'packages': {
            '': {'name': 'fixture', 'dependencies': {name: '1.0.0'}},
            'node_modules/' + name: {'version': '1.0.0', 'license': 'MIT'}}})

    standard = """lock-version = "1.0"
created-by = "fixture"

[[packages]]
name = "sample"
directory = {path = "lib/sample"}
"""
    return {'web/package-lock.json': npm('modern'), 'web/npm-shrinkwrap.json': npm('historical'),
            'pylock.toml': standard, 'env/pylock.ci.toml': standard,
            'env/pylock.ci.extra.toml': standard, 'reports/swift.json': json.dumps({
                'identity': 'app', 'name': 'App', 'url': '/private/work', 'version': 'unspecified',
                'path': '/private/work', 'dependencies': []}),
            'reports/pip.json': json.dumps({'version': '1', 'pip_version': '26.2.1',
                                            'install': [], 'environment': {}})}


def cli(root, *args):
    env = {**os.environ, 'PATH': '', 'PYTHONPATH': '', 'PYTHONNOUSERSITE': '1'}
    return json.loads(subprocess.check_output(
        [sys.executable, '-B', str(ROOT / 'tooling/yunxia.py'), 'project', '--root', str(root), *args],
        cwd=root, env=env))


class EcosystemReportInputs(unittest.TestCase):
    def test_current_evidence_and_original_authorization_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            files = project_files()
            for path, content in files.items():
                dest = root / path
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(content, encoding='utf-8')
            scan = cli(root, 'scan', '--read-only')
            # Measured with the 0.9.8 installed Skill on the exact bytes above.
            self.assertEqual(scan['snapshot_id'], 'b1493a65960554d1f5402e127173d95239a1c79d67a7fc34b9bc760db6bffbf5')
            self.assertEqual(scan['files']['web/npm-shrinkwrap.json']['kind'], 'file')
            self.assertEqual(scan['files']['env/pylock.ci.toml']['kind'], 'file')
            self.assertEqual(scan['coverage_issues'], [])
            result = cli(root, 'dependencies', '--input', 'reports/pip.json', '--input', 'reports/swift.json',
                         '--input', 'env/pylock.ci.toml', '--input', 'web/npm-shrinkwrap.json')
            static = {s['path']: s for s in result['sources'] if s['input_kind'] == 'project_file'}
            self.assertEqual(list(static.values()), scan['dependency_report']['sources'])
            self.assertEqual({p: s['format'] for p, s in static.items()},
                             {'web/package-lock.json': 'npm-lock', 'web/npm-shrinkwrap.json': 'npm-lock',
                              'env/pylock.ci.toml': 'pylock', 'pylock.toml': 'pylock'})
            self.assertIn('prefers_sibling_shrinkwrap', static['web/package-lock.json']['npm_cli_selection'])
            self.assertIn('npm_12_ignores_it', static['web/npm-shrinkwrap.json']['npm_cli_selection'])
            for p, s in static.items():
                self.assertEqual(s['sha256'], hashlib.sha256(files[p].encode()).hexdigest())
            imported = [s for s in result['sources'] if s['input_kind'] == 'import']
            self.assertEqual([s['format'] for s in imported], ['pip-install-report', 'swift-dependency-graph',
                                                             'pylock', 'npm-lock'])
            self.assertEqual(imported[2]['components'], static['env/pylock.ci.toml']['components'])
            self.assertEqual(imported[3]['relationships'], static['web/npm-shrinkwrap.json']['relationships'])
            self.assertNotIn('/private/work', json.dumps(imported))
            hints = scan['dependency_hints']
            for hint in hints:
                if hint['manifest'].startswith('web/'):
                    self.assertEqual(hint['npm_cli_selection'], static[hint['manifest']]['npm_cli_selection'])
            self.assertEqual(sorted((h['name'], h['license_hint']) for h in hints if h['manifest'].startswith('web/')),
                             [('historical', 'MIT'), ('modern', 'MIT')])
            self.assertFalse((root / '.yunxia').exists())

    def test_shrinkwrap_selection_follows_legacy_metadata_without_changing_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            files = project_files()
            lock = json.loads(files['web/package-lock.json'])
            del lock['lockfileVersion']
            (root / 'package-lock.json').write_text(json.dumps(lock))
            (root / 'npm-shrinkwrap.json').write_text(files['web/npm-shrinkwrap.json'])
            scan = cli(root, 'scan', '--read-only')
            old_hint, = [h for h in scan['dependency_hints'] if h['manifest'] == 'package-lock.json']
            self.assertEqual(old_hint['evidence_kind'], 'lockfile_metadata')
            self.assertIn('prefers_sibling_shrinkwrap', old_hint['npm_cli_selection'])
            self.assertTrue(any(i['reason'] == 'unsupported_npm_lock_version' for i in scan['coverage_issues']))

    def test_external_sibling_locks_are_paired_only_in_their_own_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / 'empty'
            root.mkdir()
            files = project_files()
            for folder in ('both', 'single'):
                target = base / folder
                target.mkdir()
                (target / 'package-lock.json').write_text(files['web/package-lock.json'])
            (base / 'both/npm-shrinkwrap.json').write_text(files['web/npm-shrinkwrap.json'])
            inputs = ['../both/package-lock.json', '../single/package-lock.json',
                      '../both/npm-shrinkwrap.json', '../single/npm-shrinkwrap.json']
            args = [arg for path in inputs for arg in ('--input', path)]
            paired, single, shrinkwrap, missing = cli(root, 'dependencies', *args)['sources']
            self.assertIn('prefers_sibling_shrinkwrap', paired['npm_cli_selection'])
            self.assertIn('npm_12_ignores_it', shrinkwrap['npm_cli_selection'])
            self.assertNotIn('npm_cli_selection', single)
            self.assertNotIn('npm_cli_selection', missing)
            self.assertEqual(missing['issues'][0]['reason'], 'dependency_input_unreadable')
            self.assertNotIn(str(base), json.dumps([paired, single, shrinkwrap, missing]))

    def test_imports_preserve_gaps_without_overmatching_generic_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            documents = {'generic.json': '{"name":"app","dependencies":[]}',
                         'pylock.next.toml': 'lock-version="99.0"\npackages=[]',
                         'npm-shrinkwrap.json': '{"lockfileVersion":99,"packages":{}}',
                         'future.json': '{"version":"2","pip_version":"27","install":[]}'}
            args = []
            for name, text in documents.items():
                (root / name).write_text(text, encoding='utf-8')
                args.extend(['--input', name])
            imported = [s for s in cli(root, 'dependencies', *args)['sources'] if s['input_kind'] == 'import']
            self.assertEqual([s['format'] for s in imported], ['unknown-json', 'pylock', 'npm-lock', 'pip-install-report'])
            self.assertTrue(all(not s['components'] and not s['relationships'] and s['issues'] for s in imported))

    def test_native_ci_routes(self):
        for file, lane in [('npm_dependencies.py', 'node'), ('pylock_dependencies.py', 'python'),
                           ('swift_graph.py', 'swift')]:
            self.assertEqual(select(['tooling/src/yunxia/project/' + file]), [lane])
        for folder, lane in [('npm-graph', 'node'), ('python-reports', 'python'), ('swift', 'swift')]:
            self.assertEqual(select([f'tooling/fixtures/dependencies/{folder}/sample']), [lane])
        self.assertEqual(select(['tooling/tests/test_ecosystem_report_inputs.py']), ['swift', 'python', 'node'])
