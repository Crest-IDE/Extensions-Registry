#!/usr/bin/env python3
"""Static tests for publish-pr workflow (M4.2)."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
WF = REPO_ROOT / ".github" / "workflows" / "publish-pr.yml"


class PublishPrWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.wf = WF.read_text()
        import yaml
        cls.data = yaml.safe_load(cls.wf)

    def test_parses(self):
        self.assertIsInstance(self.data, dict)

    def test_trigger_dispatch_only(self):
        self.assertIn("workflow_dispatch", self.data[True])
        self.assertNotIn("issues", self.data.get(True, {}))

    def test_top_permissions_read(self):
        self.assertEqual(self.data["permissions"], {"contents": "read"})

    def test_publish_job_permissions(self):
        job = self.data["jobs"]["publish"]
        self.assertEqual(job["permissions"], {"contents": "write", "pull-requests": "write",
                                                "issues": "read", "actions": "write"})

    def test_no_pull_request_target(self):
        # Trigger keys only: comments may legitimately mention the event
        # when explaining why Validate is dispatched explicitly.
        self.assertNotIn("pull_request_target", self.data[True])

    def test_pinned_actions(self):
        import re
        for line in self.wf.splitlines():
            if "uses:" in line:
                self.assertRegex(line, r"@[0-9a-f]{40}")

    def test_no_direct_main_push(self):
        self.assertNotIn("git push origin main", self.wf)
        self.assertNotIn("git push origin HEAD:main", self.wf)

    def test_validator_dependencies_installed(self):
        # publish_issue.py/apply_submission.py need jsonschema via
        # validate.load_schema; without an install step every hosted
        # re-validation fails with "No module named 'jsonschema'".
        self.assertIn('"jsonschema==4.26.0"', self.wf)
        self.assertIn('"rfc3339-validator==0.1.4"', self.wf)

    def test_push_configures_credentials(self):
        # Checkout uses persist-credentials: false, so the push step must
        # configure the token itself or `git push` fails authentication.
        self.assertIn("http.https://github.com/.extraheader", self.wf)

    def test_validate_dispatched_after_pr_create(self):
        # A GITHUB_TOKEN-created PR does not reliably trigger the
        # pull_request_target Validate workflow; the publish job must
        # dispatch it explicitly on the new branch.
        self.assertIn("gh workflow run validate.yml --ref", self.wf)

    def test_pr_body_uses_closing_keyword(self):
        # GitHub auto-closes the source issue only when the merged PR body
        # carries a closing keyword ("Fixes #N"); a plain "Source issue: #N"
        # reference left issue #4 open after PR #5 merged. The keyword is
        # safe: this body is only generated after validation+apply succeed,
        # and GitHub ignores it when a PR is closed without merging.
        self.assertRegex(self.wf, r"Fixes #%s")
        self.assertNotIn("Source issue: #%s", self.wf)

    def test_authorize_checks_role_name(self):
        # The endpoint's legacy `permission` maps Maintain->write, so the
        # precise `role_name` must be consulted as well.
        self.assertIn("role_name", self.wf)


FAKE_GH = """#!/bin/sh
# Minimal `gh api <url> --jq <filter>` stub: applies the jq filter to the
# fixture file named by $FAKE_GH_FIXTURE, or exits 1 (HTTP 404) if absent.
[ -f "$FAKE_GH_FIXTURE" ] || exit 1
filter=""
prev=""
for a in "$@"; do
  if [ "$prev" = "--jq" ]; then filter="$a"; fi
  prev="$a"
done
exec jq -r "$filter" "$FAKE_GH_FIXTURE"
"""


@unittest.skipUnless(shutil.which("jq"), "behavioral authorize test needs jq")
class AuthorizePermissionMappingTests(unittest.TestCase):
    """Execute the real authorize step shell against a stubbed `gh api`."""

    @classmethod
    def setUpClass(cls):
        import yaml
        data = yaml.safe_load(WF.read_text())
        steps = data["jobs"]["authorize"]["steps"]
        cls.script = steps[0]["run"]

    def _run_authorize(self, fixture_text):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            stub = td / "gh"
            stub.write_text(FAKE_GH)
            stub.chmod(0o755)
            fixture = td / "permission.json"
            if fixture_text is not None:
                fixture.write_text(fixture_text)
            output = td / "github_output"
            output.write_text("")
            env = dict(os.environ)
            env["PATH"] = f"{td}:{env['PATH']}"
            env["ACTOR"] = "some-maintainer"
            env["REPO"] = "Crest-IDE/Extensions-Registry"
            env["GITHUB_OUTPUT"] = str(output)
            env["FAKE_GH_FIXTURE"] = str(fixture)
            proc = subprocess.run(["bash", "-c", self.script], env=env,
                                  capture_output=True, text=True)
            return proc.returncode, output.read_text()

    def test_maintain_role_maps_to_write_permission_allowed(self):
        # Real GitHub shape for a Maintain-role maintainer: legacy
        # permission is "write" (maintain is mapped), role_name "Maintain".
        rc, out = self._run_authorize('{"permission": "write", "role_name": "Maintain"}')
        self.assertEqual(rc, 0)
        self.assertIn("allowed=true", out)

    def test_admin_allowed(self):
        rc, out = self._run_authorize('{"permission": "admin", "role_name": "Admin"}')
        self.assertEqual(rc, 0)
        self.assertIn("allowed=true", out)

    def test_write_allowed(self):
        rc, out = self._run_authorize('{"permission": "write", "role_name": "Write"}')
        self.assertEqual(rc, 0)
        self.assertIn("allowed=true", out)

    def test_triage_denied(self):
        # Triage maps to legacy "read"; neither field grants publish rights.
        rc, out = self._run_authorize('{"permission": "read", "role_name": "Triage"}')
        self.assertNotEqual(rc, 0)
        self.assertIn("allowed=false", out)

    def test_read_denied(self):
        rc, out = self._run_authorize('{"permission": "read", "role_name": "Read"}')
        self.assertNotEqual(rc, 0)
        self.assertIn("allowed=false", out)

    def test_not_collaborator_404_denied(self):
        rc, out = self._run_authorize(None)
        self.assertNotEqual(rc, 0)
        self.assertIn("allowed=false", out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
