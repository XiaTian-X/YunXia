"""Check committed ecosystem fixtures through the offline CLI on every platform."""
import json
from pathlib import Path
import sys
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tooling/ci"))
from verify_ecosystem import FIXTURES, normalized_facts


class OfflineEcosystemFixtures(unittest.TestCase):
    def test_python_fixture_separates_runtime_and_qa(self):
        directory = FIXTURES / "python"
        project = tomllib.loads((directory / "pyproject.toml").read_text())["project"]
        expected = json.loads((directory / "expected.json").read_text())["facts"]
        runtime = expected["requirements_txt"]
        self.assertCountEqual(project["dependencies"], runtime)
        self.assertCountEqual(project["optional-dependencies"]["qa"],
                              set(expected["project_requirements"]) - set(runtime))

    def test_fixed_manifests_and_locks_without_ecosystem_tools(self):
        for name in ("rust", "python", "node"):
            with self.subTest(ecosystem=name):
                project = FIXTURES / name
                expected = json.loads((project / "expected.json").read_text())["facts"]
                self.assertEqual(normalized_facts(name, project), expected)
                self.assertFalse((project / ".yunxia").exists())
