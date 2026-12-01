import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tooling/src'))
from yunxia.project.gradle_lock import gradle_lock_report


class GradleLock(unittest.TestCase):
    def test_real_agp_release_lock(self):
        lock = ROOT/'tooling/fixtures/dependencies/android/locked/gradle.lockfile'
        report = gradle_lock_report(lock.read_text())
        self.assertEqual(report['issues'], [])
        self.assertEqual(report['components'], [{'id': 'module-1', 'group': 'org.example',
                         'name': 'codec', 'version': '1.0', 'configurations': ['storeReleaseRuntimeClasspath']}])
        self.assertEqual(report['graph_evidence'], 'not_provided')
        self.assertEqual(report['relationships'], [])

    def test_configurations_empty_marker_and_conflicts(self):
        report = gradle_lock_report('a:lib:1=configA,configB\na:lib:2=configC\nempty=noModules\n')
        self.assertEqual([c['version'] for c in report['components']], ['1', '2'])
        self.assertEqual(report['empty_configurations'], ['noModules'])
        self.assertFalse(report['issues'])
        bad = gradle_lock_report('private://host/token=bad\na:lib:1=debug\na:lib:2=debug\nempty=debug')
        self.assertNotIn('host', json.dumps(bad))
        self.assertEqual({i['reason'] for i in bad['issues']},
                         {'conflicting_gradle_lock_state', 'invalid_gradle_lock_entry'})
        self.assertEqual(bad['empty_configurations'], [])
        self.assertEqual(gradle_lock_report('# incomplete')['issues'], [{'reason': 'missing_gradle_lock_state'}])
