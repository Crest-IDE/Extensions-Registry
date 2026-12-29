#!/usr/bin/env python3
"""Tests for scripts/yank_issue.py. Local fixtures only (temp registry)."""

from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import yank_issue as y  # noqa: E402
import test_publish_issue as tpi  # noqa: E402

VALID = tpi.VALID_PAYLOAD


def wrap(payload_text):
    return f"<!-- crest-yank:v1 -->\n{payload_text}\n<!-- /crest-yank:v1 -->"


class YankIssueTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name) / "registry"
        self.root.mkdir()
        (self.root / "acme.hello.json").write_text(json.dumps(VALID, indent=2) + "\n")

    def tearDown(self):
        self.td.cleanup()

    def _req(self, **kw):
        req = {"id": "acme.hello", "version": None}
        req.update(kw)
        return wrap(json.dumps(req))

    def test_valid_whole_extension(self):
        r = y.validate_yank_request(self._req(), registry_dir=self.root)
        self.assertTrue(r["valid"], r["errors"])
        self.assertEqual(r["yank_scope"], "extension")
        self.assertIsNone(r["version"])
        self.assertIsNotNone(r["canonical_json_sha256"])

    def test_valid_single_version(self):
        r = y.validate_yank_request(self._req(version="1.0.0"), registry_dir=self.root)
        self.assertTrue(r["valid"], r["errors"])
        self.assertEqual(r["yank_scope"], "version")
        self.assertEqual(r["version"], "1.0.0")

    def test_issue_form_outer_fence(self):
        body = "### JSON payload\n\n```json\n" + self._req(version="1.0.0") + "\n```\n"
        r = y.validate_yank_request(body, registry_dir=self.root)
        self.assertTrue(r["valid"], r["errors"])

    def test_missing_sentinels(self):
        r = y.validate_yank_request("no sentinels here", registry_dir=self.root)
        self.assertFalse(r["valid"])
        self.assertTrue(any("sentinel" in e for e in r["errors"]))

    def test_invalid_json_and_duplicate_keys(self):
        r = y.validate_yank_request(wrap("{not json"), registry_dir=self.root)
        self.assertFalse(r["valid"])
        r = y.validate_yank_request(wrap('{"id":"acme.hello","id":"acme.hello","version":null}'),
                                    registry_dir=self.root)
        self.assertFalse(r["valid"])
        self.assertTrue(any("duplicate" in e.lower() for e in r["errors"]))

    def test_unknown_key_rejected(self):
        r = y.validate_yank_request(self._req(delete_files=True), registry_dir=self.root)
        self.assertFalse(r["valid"])
        self.assertTrue(any("unknown field" in e for e in r["errors"]))

    def test_invalid_id_and_version(self):
        r = y.validate_yank_request(self._req(id="bad id!"), registry_dir=self.root)
        self.assertFalse(r["valid"])
        r = y.validate_yank_request(self._req(version="1.0"), registry_dir=self.root)
        self.assertFalse(r["valid"])

    def test_unknown_extension_and_version(self):
        r = y.validate_yank_request(self._req(id="acme.missing"), registry_dir=self.root)
        self.assertFalse(r["valid"])
        self.assertTrue(any("does not exist" in e for e in r["errors"]))
        r = y.validate_yank_request(self._req(version="9.9.9"), registry_dir=self.root)
        self.assertFalse(r["valid"])
        self.assertTrue(any("does not exist" in e for e in r["errors"]))

    def test_already_yanked_rejected(self):
        entry = copy.deepcopy(VALID)
        entry["yanked"] = True
        (self.root / "acme.hello.json").write_text(json.dumps(entry, indent=2) + "\n")
        r = y.validate_yank_request(self._req(), registry_dir=self.root)
        self.assertFalse(r["valid"])
        self.assertTrue(any("already yanked" in e for e in r["errors"]))

    def test_already_yanked_version_rejected(self):
        entry = copy.deepcopy(VALID)
        entry["versions"][0]["yanked"] = True
        (self.root / "acme.hello.json").write_text(json.dumps(entry, indent=2) + "\n")
        r = y.validate_yank_request(self._req(version="1.0.0"), registry_dir=self.root)
        self.assertFalse(r["valid"])

    def test_author_mismatch_warns_but_valid(self):
        # VALID_PAYLOAD repository owner is "acme".
        r = y.validate_yank_request(self._req(), registry_dir=self.root, author="someone-else")
        self.assertTrue(r["valid"], r["errors"])
        self.assertTrue(any("ownership" in w for w in r["warnings"]))
        r = y.validate_yank_request(self._req(), registry_dir=self.root, author="acme")
        self.assertTrue(r["valid"], r["errors"])
        self.assertEqual(r["warnings"], [])

    def test_reason_too_long_rejected(self):
        r = y.validate_yank_request(self._req(reason="x" * 501), registry_dir=self.root)
        self.assertFalse(r["valid"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
