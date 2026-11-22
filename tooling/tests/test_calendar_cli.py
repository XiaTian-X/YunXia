"""Exercise repository activation and the date-version workflow at the CLI boundary."""
from contextlib import redirect_stdout
from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from yunxia import cli
from support import approve, copy_catalog, git_commit


class CalendarCLI(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.sandbox = Path(tmp.name).resolve()
        self.root = copy_catalog(self.sandbox / "protocols")

    def invoke(self, command, *args, expect=0):
        output = io.StringIO()
        with redirect_stdout(output):
            code = cli.main([command, "--repository", str(self.root), *args])
        result = json.loads(output.getvalue())
        self.assertEqual(code, expect, result)
        return result

    def activate(self):
        result = self.invoke("repository", "enable-calendar", "--id", "fixture-repository")
        self.assertTrue(result["changed"])
        git_commit(self.root, "Enable calendar versions for this test")

    def test_policy_is_an_explicit_one_way_upgrade(self):
        marker = self.root / "repository.json"
        old = marker.read_bytes()
        self.invoke("repository", "enable-calendar", "--id", "wrong", expect=2)
        self.assertEqual(marker.read_bytes(), old)
        self.activate()
        enabled = marker.read_bytes()
        self.assertFalse(self.invoke("repository", "enable-calendar", "--id", "fixture-repository")["changed"])
        self.assertEqual(marker.read_bytes(), enabled)
        self.assertTrue(self.invoke("check")["valid"])
        for invalid in (None, "unknown"):
            marker.write_text(json.dumps(dict(json.loads(old), versioning=invalid)))
            self.assertEqual(self.invoke("check", expect=2)["error"], "PROTOCOL_REPOSITORY_FORMAT")
        marker.write_bytes(old)
        self.assertEqual(self.invoke("check", expect=2)["error"], "REPOSITORY_HISTORY_CHANGED")
        git_commit(self.root, "Record a policy regression for the historical check")
        marker.write_bytes(enabled)
        self.assertEqual(self.invoke("check", expect=2)["error"], "REPOSITORY_HISTORY_CHANGED")

    def test_agent_can_fix_unapproved_draft_then_release_approved_candidate(self):
        self.activate()
        aid = "calendar-example"

        def action(name, *args, **kwargs):
            return self.invoke("agreement", name, "--id", aid, *args, **kwargs)

        body = self.sandbox / "source.md"
        body.write_text("# Fictional calendar fixture\n\n## Terms\n\nExact text.\n")
        notes = self.sandbox / "notes.md"
        notes.write_text("Fictional release notes.\n")
        decision = self.sandbox / "decision.json"
        action("create", "--name", "Fixture", "--purpose", "Calendar fixture", "--text", str(body))
        git_commit(self.root, "Store fixture materials")
        with patch("yunxia.calendar_versions.now", return_value=datetime(2026, 11, 22, 15, 59, tzinfo=timezone.utc)):
            fixed = action("fix-draft")["frozen"]
            self.assertEqual(fixed["version"], "2026.11.22-draft.1")
            self.assertEqual(action("fix-draft")["frozen"], fixed)
            action("freeze", "--notes", str(notes), expect=2)
            info = action("inspect")
            self.assertFalse(info["review_current_and_approved"])
            decision.write_text(json.dumps({"source_sha256": info["source_sha256"], "reviewer": "Fixture",
                "basis": "Fixture only", "date": "2026-11-22", "decision": "approved", "open_issues": []}))
            action("review", "--input", str(decision))
            git_commit(self.root, "Approve fixture materials")
            candidate = action("freeze", "--notes", str(notes))["frozen"]
            self.assertEqual(candidate["version"], "2026.11.22-rc.1")
        record = next(r for r in action("inspect")["fixed_versions"] if r["version"] == candidate["version"])
        decision.write_text(json.dumps({"candidate_sha256": record["package_sha256"], "confirmed_by": "Fixture",
                                         "basis": "Fixture only", "date": "2026-11-23"}))
        args = ["--candidate", candidate["version"], "--input", str(decision),
                "--destination", str(self.sandbox / "delivery")]
        with patch("yunxia.calendar_versions.now", return_value=datetime(2026, 11, 22, 16, 5, tzinfo=timezone.utc)):
            result = action("publish", *args)
        self.assertEqual(result["released"]["version"], "2026.11.23")
        self.assertEqual(result["released"]["sha256"], fixed["sha256"])
        for folder in (self.sandbox / "delivery", self.root / "agreements" / aid / "latest"):
            self.assertEqual((folder / "LICENSE.md").read_bytes(), body.read_bytes())
            self.assertFalse((folder / "LICENSE.txt").exists())
            self.assertFalse((folder / "text.txt").exists())
        self.assertTrue(self.invoke("check")["valid"])
        self.assertEqual(subprocess.check_output(["git", "tag", "--list", aid + "/v*"], cwd=self.root,
                                                 text=True).splitlines(),
                         [aid + "/v" + v for v in (fixed["version"], candidate["version"], "2026.11.23")])

    def test_validation_preserves_an_inherited_target_but_rejects_a_new_invalid_target(self):
        self.activate()
        path = self.root / "agreements/yunxia-license/agreement.json"
        metadata = json.loads(path.read_bytes())
        self.assertEqual(metadata["target_version"], "0.9.3")
        self.assertTrue(self.invoke("check")["valid"])
        for target in ("2026.02.30", "v2"):
            with self.subTest(target=target):
                path.write_text(json.dumps(dict(metadata, target_version=target)))
                self.assertEqual(self.invoke("check", expect=2)["error"], "INVALID_CALENDAR_VERSION")

    def test_utf8_notes_markdown_and_json_output_under_an_ascii_locale(self):
        self.root = self.root.rename(self.sandbox / "中文协议")
        self.activate()
        aid = "yunxia-license"
        name = "协议测试"
        self.invoke("agreement", "rename", "--id", aid, "--name", name, "--reason", "Fixture only")
        (self.root / "README.md").write_text("# 中文资料\n", encoding="utf-8")
        approve(self.root, aid)
        tool = Path(__file__).resolve().parents[1] / "yunxia.py"
        env = dict(os.environ, LC_ALL="C", PYTHONCOERCECLOCALE="0", PYTHONIOENCODING="ascii")

        def run(command, *args, expect=0):
            process = subprocess.run([sys.executable, "-B", "-X", "utf8=0", str(tool), command,
                                      "--repository", str(self.root), *args], env=env, capture_output=True)
            self.assertEqual(process.returncode, expect, process.stdout + process.stderr)
            return json.loads(process.stdout.decode("ascii"))

        notes = self.sandbox / "notes.md"
        notes.write_text("中文版本说明\n", encoding="utf-8")
        frozen = run("agreement", "freeze", "--id", aid, "--notes", str(notes))
        record = json.loads(Path(frozen["registry"]).read_bytes())
        self.assertEqual(record["notes"], notes.read_text(encoding="utf-8"))
        self.assertEqual(run("agreement", "inspect", "--id", aid)["agreement"]["name"], name)
        self.assertTrue(run("check")["valid"])
        (self.root / "README.md").write_bytes(b"\xff")
        self.assertIn({"code": "INVALID_MARKDOWN_ENCODING", "path": "README.md"},
                      run("check", expect=2)["errors"])
