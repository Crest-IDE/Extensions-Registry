#!/usr/bin/env python3
"""Static tests for yank workflows + manual-removal wiring."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
YANK_VALIDATE = REPO_ROOT / ".github" / "workflows" / "yank-validate.yml"
YANK_PR = REPO_ROOT / ".github" / "workflows" / "yank-pr.yml"
VALIDATE = REPO_ROOT / ".github" / "workflows" / "validate.yml"
PAGES = REPO_ROOT / ".github" / "workflows" / "pages.yml"


class YankValidateWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.wf = YANK_VALIDATE.read_text()
        import yaml
        cls.data = yaml.safe_load(cls.wf)

    def test_parses(self):
        self.assertIsInstance(self.data, dict)
        self.assertEqual(self.data["name"], "Yank Submission Validation")

    def test_triggers_and_permissions(self):
        self.assertIn("issues", self.data[True])
        self.assertEqual(sorted(self.data[True]["issues"]["types"]),
                         ["edited", "opened", "reopened"])
        self.assertEqual(self.data["permissions"], {"contents": "read", "issues": "write"})

    def test_filter_yank_and_pinned_actions(self):
        self.assertIn("startsWith(github.event.issue.title, '[yank]')", self.wf)
        for line in self.wf.splitlines():
            if "uses:" in line:
                self.assertRegex(line, r"@[0-9a-f]{40}\s*#")

    def test_deps_installed_and_marker(self):
        self.assertIn('"jsonschema==4.26.0"', self.wf)
        self.assertIn("crest-yank-validate", self.wf)
        self.assertIn("per_page=100", self.wf)


class YankPrWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.wf = YANK_PR.read_text()
        import yaml
        cls.data = yaml.safe_load(cls.wf)

    def test_parses_dispatch_only(self):
        self.assertIsInstance(self.data, dict)
        self.assertIn("workflow_dispatch", self.data[True])
        self.assertNotIn("pull_request_target", self.data[True])

    def test_permissions(self):
        self.assertEqual(self.data["permissions"], {"contents": "read"})
        job = self.data["jobs"]["publish"]
        self.assertEqual(job["permissions"], {"contents": "write", "pull-requests": "write",
                                                "issues": "read", "actions": "write"})
        self.assertEqual(job["needs"], "authorize")

    def test_authorize_role_name(self):
        self.assertIn("role_name", self.wf)

    def test_closing_keyword_and_no_plain_reference(self):
        self.assertRegex(self.wf, r"Fixes #%s")
        self.assertNotIn("Source issue: #%s", self.wf)

    def test_deps_push_creds_and_validate_dispatch(self):
        self.assertIn('"jsonschema==4.26.0"', self.wf)
        self.assertIn("http.https://github.com/.extraheader", self.wf)
        self.assertIn("gh workflow run validate.yml --ref", self.wf)
        self.assertNotIn("git push origin main", self.wf)

    def test_pinned_actions(self):
        for line in self.wf.splitlines():
            if "uses:" in line:
                self.assertRegex(line, r"@[0-9a-f]{40}")

    def test_issue_author_shape_handled(self):
        # The --jq projection returns user as a plain login string
        # (`.user.login`); treating it as an object raised AttributeError
        # in the hosted E2E. Accept both shapes.
        self.assertIn('user:.user.login', self.wf)
        self.assertIn('isinstance(_user, dict)', self.wf)


class ManualRemovalWiringTests(unittest.TestCase):
    """Removal stays a deliberate manual path: label-gated in validate.yml,
    deployable after merge via pages.yml (mirrors PR-time gate)."""

    def test_validate_label_gate(self):
        wf = VALIDATE.read_text()
        self.assertIn('extension-removal', wf)
        self.assertIn('allow_removal="true"', wf)
        self.assertRegex(wf, r'allow_removal=\$\{?allow_removal\}?')
        self.assertIn("ALLOW_REMOVAL:", wf)
        self.assertIn("--allow-extension-removal", wf)

    def test_pages_allows_merged_removal(self):
        self.assertIn("--allow-extension-removal", PAGES.read_text())


if __name__ == "__main__":
    unittest.main(verbosity=2)
