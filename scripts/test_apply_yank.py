#!/usr/bin/env python3
"""Tests for scripts/apply_yank.py. Local fixtures only (temp registry)."""

from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import apply_yank as a  # noqa: E402
import test_publish_issue as tpi  # noqa: E402

VALID = tpi.VALID_PAYLOAD


class ApplyYankTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name) / "registry"
        self.root.mkdir()
        (self.root / "acme.hello.json").write_text(json.dumps(VALID, indent=2) + "\n")

    def tearDown(self):
        self.td.cleanup()

    def _read(self):
        return json.loads((self.root / "acme.hello.json").read_text())

    def test_yank_whole_extension(self):
        r = a.apply_yank({"id": "acme.hello", "version": None}, self.root)
        self.assertTrue(r["valid"], r["errors"])
        self.assertEqual(r["yank_scope"], "extension")
        entry = self._read()
        self.assertTrue(entry["yanked"])
        self.assertEqual(entry["versions"], VALID["versions"])

    def test_yank_single_version(self):
        r = a.apply_yank({"id": "acme.hello", "version": "1.0.0"}, self.root)
        self.assertTrue(r["valid"], r["errors"])
        self.assertEqual(r["yank_scope"], "version")
        entry = self._read()
        self.assertFalse(entry["yanked"])
        self.assertTrue(entry["versions"][0]["yanked"])

    def test_only_yanked_field_changes(self):
        before = self._read()
        a.apply_yank({"id": "acme.hello", "version": "1.0.0"}, self.root)
        after = self._read()
        expected = copy.deepcopy(before)
        expected["versions"][0]["yanked"] = True
        self.assertEqual(after, expected)

    def test_already_yanked_rejected_and_preserved(self):
        a.apply_yank({"id": "acme.hello", "version": None}, self.root)
        before = (self.root / "acme.hello.json").read_bytes()
        r = a.apply_yank({"id": "acme.hello", "version": None}, self.root)
        self.assertFalse(r["valid"])
        self.assertEqual((self.root / "acme.hello.json").read_bytes(), before)

    def test_unknown_id_version_and_shape_rejected(self):
        before = (self.root / "acme.hello.json").read_bytes()
        self.assertFalse(a.apply_yank({"id": "acme.missing", "version": None}, self.root)["valid"])
        self.assertFalse(a.apply_yank({"id": "acme.hello", "version": "9.9.9"}, self.root)["valid"])
        self.assertFalse(a.apply_yank({"id": "acme.hello", "delete": True}, self.root)["valid"])
        self.assertFalse(a.apply_yank({"id": "../evil", "version": None}, self.root)["valid"])
        self.assertFalse(a.apply_yank("not a dict", self.root)["valid"])
        self.assertEqual((self.root / "acme.hello.json").read_bytes(), before)

    def test_missing_registry_dir(self):
        r = a.apply_yank({"id": "acme.hello", "version": None}, self.root / "nope")
        self.assertFalse(r["valid"])

    def test_deterministic_trailing_newline(self):
        a.apply_yank({"id": "acme.hello", "version": None}, self.root)
        self.assertTrue((self.root / "acme.hello.json").read_bytes().endswith(b"\n"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
