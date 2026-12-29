#!/usr/bin/env python3
"""Static security/structure tests for publish-validate workflow (M3.1)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
WF = REPO_ROOT / ".github" / "workflows" / "publish-validate.yml"
FORM = REPO_ROOT / ".github" / "ISSUE_TEMPLATE" / "publish.yml"


class WorkflowStaticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.wf = WF.read_text()
        cls.form = FORM.read_text()

    def test_yaml_parses(self):
        import yaml
        data = yaml.safe_load(self.wf)
        self.assertIsInstance(data, dict)
        self.assertEqual(data["name"], "Publish Submission Validation")

    def test_triggers(self):
        import yaml
        data = yaml.safe_load(self.wf)
        self.assertIn("issues", data[True])
        self.assertEqual(sorted(data[True]["issues"]["types"]), ["edited", "opened", "reopened"])

    def test_permissions(self):
        import yaml
        data = yaml.safe_load(self.wf)
        self.assertEqual(data["permissions"], {"contents": "read", "issues": "write"})

    def test_no_pull_request_target(self):
        self.assertNotIn("pull_request_target", self.wf)

    def test_filter_publish(self):
        self.assertIn("startsWith(github.event.issue.title, '[publish]')", self.wf)

    def test_pinned_actions(self):
        import re
        for line in self.wf.splitlines():
            if "uses:" in line:
                self.assertRegex(line, r"@[0-9a-f]{40}\s*#")

    def test_marker_present(self):
        self.assertIn("crest-publish-validate", self.wf)

    def test_body_not_interpolated(self):
        # body passed via env/file, not inline
        self.assertIn("ISSUE_BODY: ${{ github.event.issue.body }}", self.wf)
        self.assertNotIn("run: |\n          ... ${{ github.event.issue.body }}", self.wf)

    def test_form_fields(self):
        self.assertIn("render: json", self.form)
        self.assertIn("required: true", self.form)
        self.assertIn("[publish]", self.form)

    def test_body_hash_guard_present(self):
        self.assertIn("body_hash.txt", self.wf)
        self.assertIn("cur_hash != initial_hash", self.wf)
        self.assertIn("hashlib.sha256", self.wf)

    def test_validator_dependencies_installed(self):
        # publish_issue.py needs jsonschema (via validate.load_schema);
        # without an install step every hosted validation reports an
        # infrastructure error and valid submissions are rejected.
        self.assertIn('"jsonschema==4.26.0"', self.wf)
        self.assertIn('"rfc3339-validator==0.1.4"', self.wf)

    def test_invalid_result_still_comments(self):
        # publish_issue.py exits 1 for an invalid (but well-formed) result;
        # that must not fail the step before the bot comment is posted.
        self.assertIn("if ! python scripts/publish_issue.py", self.wf)
        self.assertIn("python -m json.tool /tmp/result.json", self.wf)

    def test_comment_lookup_paginated_and_null_safe(self):
        self.assertIn("per_page=100", self.wf)
        # In the workflow file this appears escaped inside the Python string.
        self.assertIn(r'(.body // \"\")', self.wf)


if __name__ == "__main__":
    unittest.main(verbosity=2)
