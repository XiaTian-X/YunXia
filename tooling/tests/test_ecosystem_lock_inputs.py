import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / 'tooling/fixtures/dependencies'
sys.path.insert(0, str(ROOT / 'tooling/ci'))
from ecosystem_matrix import select
from verify_node_locks import normalized_report
from verify_python_locks import expected, reported


LOCKS = {
    'node-locks/pnpm9/pnpm-lock.yaml': 'pnpm-lock',
    'node-locks/yarn1/yarn.lock': 'yarn-classic',
    'node-locks/yarn8/yarn.lock': 'yarn-berry',
    'python-locks/uv/uv.lock': 'uv-lock',
    'python-locks/poetry/poetry.lock': 'poetry-lock',
}
OFFLINE = {**os.environ, 'PATH': '', 'PYTHONPATH': '', 'PYTHONNOUSERSITE': '1'}


def cli(project, *args):
    return json.loads(subprocess.check_output(
        [sys.executable, '-B', str(ROOT / 'tooling/yunxia.py'), 'project', '--root', str(project), *args],
        cwd=project, env=OFFLINE))


class EcosystemLockInputs(unittest.TestCase):
    def test_fixed_native_graphs_without_package_managers(self):
        node = json.loads((FIXTURES / 'node-locks/expected.json').read_bytes())
        for path in LOCKS:
            with self.subTest(path=path):
                lock = FIXTURES / path
                tool = lock.parent.name
                if tool in ('uv', 'poetry'):
                    self.assertEqual(reported(lock, OFFLINE), expected(tool))
                else:
                    facts = dict(node)
                    if tool == 'yarn1':
                        del facts['direct']
                    elif tool == 'yarn8':
                        facts['direct'] = sorted(node['direct'])
                    self.assertEqual(normalized_report(lock.parent, tool), facts)

    def test_mixed_project_scan_import_and_original_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            inputs = []
            for path in LOCKS:
                target = project / path
                target.parent.mkdir(parents=True)
                shutil.copyfile(FIXTURES / path, target)
                inputs.extend(['--input', str(target)])
            scan = cli(project, 'scan', '--read-only')
            # The released 0.9.7 CLI computed this exact snapshot over the five fixed files.
            self.assertEqual(scan['snapshot_id'], '0d436fc1b977b863f54826939806359727d1c50f649c741261e1483d7b8c0272')
            self.assertEqual(scan['coverage_issues'], [])
            self.assertEqual({h['manifest'] for h in scan['dependency_hints']}, set(LOCKS))
            result = cli(project, 'dependencies', *inputs)
            local = {s['path']: s for s in result['sources'] if s['input_kind'] == 'project_file'}
            imports = [s for s in result['sources'] if s['input_kind'] == 'import']
            self.assertEqual(set(local), set(LOCKS))
            self.assertEqual(len(imports), len(LOCKS))
            self.assertEqual(scan['dependency_report']['sources'], list(local.values()))
            for (path, fmt), imported in zip(LOCKS.items(), imports):
                with self.subTest(path=path):
                    source = local[path]
                    self.assertEqual(source['format'], fmt)
                    self.assertEqual(source['sha256'], scan['files'][path]['sha256'])
                    self.assertEqual(imported['path'], Path(path).name)
                    for key in ('format', 'sha256', 'components', 'relationships', 'issues'):
                        self.assertEqual(source[key], imported[key])
            self.assertFalse((project / '.yunxia').exists())

    def test_unreadable_and_invalid_imports_keep_known_lock_format(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = root / 'app'
            project.mkdir()
            invalid = root / 'uv.lock'
            invalid.write_bytes(b'\xff')
            missing = root / 'pnpm-lock.yaml'
            yarn = FIXTURES / 'node-locks/yarn8/yarn.lock'
            sources = cli(project, 'dependencies', '--input', str(invalid), '--input', str(missing),
                          '--input', str(yarn))['sources']
            self.assertEqual([(s['path'], s['format']) for s in sources],
                             [('uv.lock', 'uv-lock'), ('pnpm-lock.yaml', 'pnpm-lock'), ('yarn.lock', 'yarn-berry')])
            self.assertTrue(sources[0]['sha256'])
            self.assertEqual(sources[0]['issues'][0]['reason'], 'invalid_dependency_manifest')
            self.assertIsNone(sources[1]['sha256'])
            self.assertEqual(sources[1]['issues'][0]['reason'], 'dependency_input_unreadable')
            self.assertTrue(sources[2]['relationships'])

    def test_future_format_keeps_other_sources_and_declares_gap(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / 'uv.lock').write_text('version=99\n', encoding='utf-8')
            shutil.copyfile(FIXTURES / 'node-locks/yarn1/yarn.lock', project / 'yarn.lock')
            scan = cli(project, 'scan', '--read-only')
            self.assertEqual({i['path'] for i in scan['coverage_issues']}, {'uv.lock'})
            uv, yarn = scan['dependency_report']['sources']
            self.assertEqual(uv['components'], [])
            self.assertEqual(uv['issues'][0]['reason'], 'unsupported_uv_lock_version')
            self.assertTrue(yarn['relationships'])
            self.assertFalse((project / '.yunxia').exists())

    def test_scan_hints_keep_platform_conditions_and_skip_orphan_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / 'pnpm-lock.yaml').write_text("""lockfileVersion: '9.0'
importers:
  .: {}
packages:
  native@1.0.0: {os: [linux], cpu: [arm64]}
  orphan@2.0.0: {}
snapshots:
  native@1.0.0: {optional: true}
""", encoding='utf-8')
            scan = cli(project, 'scan', '--read-only')
            hint, = scan['dependency_hints']
            self.assertEqual((hint['name'], hint['os'], hint['cpu'], hint['optional']),
                             ('native', ['linux'], ['arm64'], True))
            self.assertIn('pnpm_snapshot_not_recorded', {i['reason'] for i in scan['coverage_issues']})

    def test_ci_routes_each_lock_and_its_fixtures(self):
        for path in LOCKS:
            eco = 'node' if path.startswith('node-locks') else 'python'
            self.assertEqual(select(['tooling/fixtures/dependencies/' + path]), [eco])
        for eco in ('python', 'node'):
            self.assertEqual(select([f'tooling/src/yunxia/project/{eco}_locks.py']), [eco])
        self.assertEqual(select(['tooling/tests/test_ecosystem_lock_inputs.py']), ['python', 'node'])
