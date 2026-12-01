import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'tooling/ci'))
from ecosystem_matrix import ECOSYSTEMS, select
FIXTURES = ROOT/'tooling/fixtures/dependencies'


class EcosystemRouting(unittest.TestCase):
    def test_native_jobs_for_specific_and_shared_changes(self):
        for eco in ECOSYSTEMS:
            with self.subTest(eco=eco):
                self.assertEqual(select([f'tooling/fixtures/dependencies/{eco}/sample']), [eco])
        self.assertEqual(select(['skills/yunxia/scripts/export-gradle-dependencies.gradle']), ['android'])
        self.assertEqual(select(['tooling/src/yunxia/project/swift_dependencies.py',
                                 'tooling/src/yunxia/project/cargo_dependencies.py']), ['swift', 'rust'])
        self.assertEqual(select(['tooling/src/yunxia/project/dependencies.py']), list(ECOSYSTEMS))
        self.assertEqual(select(['docs/architecture.md']), [])

    def test_xcode_and_android_evidence_remains_separate_from_authorization(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            swift = 'App.xcodeproj/project.xcworkspace/xcshareddata/swiftpm/Package.resolved'
            lock = 'app/gradle.lockfile'
            for path, fixture in ((swift, 'swift/v3/Package.resolved'), (lock, 'android/locked/gradle.lockfile')):
                (project/path).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(FIXTURES/fixture, project/path)
            def cli(*args):
                return json.loads(subprocess.check_output(
                    [sys.executable, '-B', str(ROOT/'tooling/yunxia.py'), 'project', '--root', str(project), *args],
                    cwd=tmp, env={**os.environ, 'PATH': '', 'PYTHONPATH': '', 'PYTHONNOUSERSITE': '1'}))
            scan = cli('scan', '--read-only')
            self.assertEqual({v['kind'] for v in scan['files'].values()}, {'file'})
            # Measured with the released 0.9.6 CLI scanning these same two fixture files.
            self.assertEqual(scan['snapshot_id'], '72bf809e98238317bc07211fa75909ee54f22d805aa2778db5d1e6a01fe5af24')
            self.assertEqual(scan['coverage_issues'], [])
            reports = {s['path']: s for s in cli('dependencies')['sources']}
            self.assertEqual(set(reports), {lock, swift})
            for path, report in reports.items():
                self.assertEqual(report['sha256'], scan['files'][path]['sha256'])
                self.assertEqual(report['relationships'], [])
            self.assertEqual(reports[lock]['format'], 'gradle-lock')
            self.assertEqual(reports[swift]['format'], 'swift-resolved')
            lock_import, swift_import, gradle_import = [s for s in cli('dependencies', '--input', str(project/lock), '--input', str(project/swift),
                '--input', str(FIXTURES/'android/report.json'))['sources'] if s['input_kind'] == 'import']
            self.assertEqual(lock_import['components'], reports[lock]['components'])
            self.assertEqual(swift_import['components'], reports[swift]['components'])
            self.assertEqual(gradle_import['android']['variant'], 'storeRelease')
            self.assertFalse((project/'.yunxia').exists())
