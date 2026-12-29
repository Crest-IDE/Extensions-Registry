#!/usr/bin/env python3
"""Unit tests for scripts/publish.py (local publishing generator).

All fixtures are synthetic and built in memory/temp dirs. Tests never
touch the network, never execute extension code, and never modify the
real registry/ directory.

Run:  python3 scripts/test_publish.py
  or: python3 -m unittest discover -s scripts -p 'test_*.py'
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import publish as p  # noqa: E402
import validate as v  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent
SCHEMA = REPO_ROOT / "schemas" / "extension.schema.json"
REPO = "https://github.com/acme/crest-hello"


def make_cpm(manifest_overrides=None, extra_entries=None, layout="flat"):
    manifest = {
        "schemaVersion": 1,
        "id": "acme.hello",
        "name": "Hello",
        "version": "1.0.0",
        "publisher": "acme",
        "description": "Says hello",
        "main": "main.js",
        "activationEvents": ["onCommand:acme.hello"],
        "capabilities": ["commands"],
    }
    if manifest_overrides:
        manifest.update(manifest_overrides)
    entries = {}
    if layout == "nested":
        entries["extension/extension.json"] = json.dumps(manifest)
        entries["extension/main.js"] = "exports.activate = () => {};"
    else:
        entries["extension.json"] = json.dumps(manifest)
        entries["main.js"] = "exports.activate = () => {};"
    if extra_entries:
        entries.update(extra_entries)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def version_entry(cpm_bytes, version="1.0.0", **overrides):
    entry = {
        "version": version,
        "publishedAt": "2026-01-01T00:00:00Z",
        "downloadUrl": f"{REPO}/releases/download/v{version}/acme.hello-{version}.cpm",
        "sha256": hashlib.sha256(cpm_bytes).hexdigest(),
        "sizeBytes": len(cpm_bytes),
        "manifestSchemaVersion": 1,
        "capabilities": ["commands"],
        "minCrestVersion": "0.2.0",
        "maxCrestVersion": None,
        "changelogUrl": f"{REPO}/releases/tag/v{version}",
        "yanked": False,
    }
    entry.update(overrides)
    return entry


def registry_entry(cpm_bytes=None, versions=None, **overrides):
    if versions is None:
        versions = [version_entry(cpm_bytes or make_cpm())]
    entry = {
        "registrySchemaVersion": 1,
        "id": "acme.hello",
        "name": "Hello",
        "publisher": "acme",
        "description": "Says hello",
        "category": "extension",
        "tags": ["hello"],
        "license": "MIT",
        "repository": REPO,
        "homepage": None,
        "yanked": False,
        "versions": versions,
    }
    entry.update(overrides)
    return entry


class PublishTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.registry_dir = self.root / "registry"
        self.registry_dir.mkdir()
        self.pkg_dir = self.root / "pkg"
        self.pkg_dir.mkdir()

    def write_package(self, data, name="acme.hello-1.0.0.cpm", directory=None):
        path = (directory or self.pkg_dir) / name
        path.write_bytes(data)
        return path

    def run_publish(self, argv):
        """Run publish.main non-interactively; return (code, stdout, stderr)."""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO("")):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = p.main(argv)
        return code, out.getvalue(), err.getvalue()

    def base_args(self, package, *extra):
        return [
            str(package),
            "--registry-dir", str(self.registry_dir),
            "--schema", str(SCHEMA),
            *extra,
        ]

    def new_args(self, package, *extra):
        return self.base_args(
            package,
            "--license", "MIT",
            "--category", "theme",
            "--repository", REPO,
            "--min-crest-version", "0.2.0",
            *extra,
        )

    def write_existing(self, entry):
        path = self.registry_dir / f"{entry['id']}.json"
        path.write_text(json.dumps(entry, indent=2) + "\n", encoding="utf-8")
        return path

    def read_existing(self, name="acme.hello.json"):
        return json.loads((self.registry_dir / name).read_text(encoding="utf-8"))


class NewExtensionTests(PublishTestCase):
    def test_new_extension_flat_layout(self):
        data = make_cpm()
        package = self.write_package(data)
        code, out, err = self.run_publish(self.new_args(package))
        self.assertEqual(code, 0, err)
        entry = self.read_existing()
        self.assertEqual(entry["id"], "acme.hello")
        self.assertEqual(entry["name"], "Hello")
        self.assertEqual(entry["publisher"], "acme")
        self.assertEqual(entry["category"], "theme")
        self.assertEqual(entry["license"], "MIT")
        self.assertEqual(entry["repository"], REPO)
        self.assertEqual(len(entry["versions"]), 1)
        ver = entry["versions"][0]
        self.assertEqual(ver["version"], "1.0.0")
        self.assertEqual(ver["capabilities"], ["commands"])
        self.assertEqual(ver["manifestSchemaVersion"], 1)
        self.assertEqual(ver["minCrestVersion"], "0.2.0")
        self.assertIsNone(ver["maxCrestVersion"])
        self.assertFalse(ver["yanked"])
        self.assertIsNotNone(v.parse_iso8601(ver["publishedAt"]))
        self.assertIn("git add registry/acme.hello.json", out)
        self.assertIn("gh pr create", out)

    def test_new_extension_nested_layout(self):
        data = make_cpm(layout="nested")
        package = self.write_package(data, name="acme.hello-1.0.0.cpm")
        code, out, err = self.run_publish(self.new_args(package))
        self.assertEqual(code, 0, err)
        self.assertEqual(self.read_existing()["versions"][0]["version"], "1.0.0")

    def test_sha256_and_size_match_package_bytes(self):
        data = make_cpm()
        package = self.write_package(data)
        code, out, err = self.run_publish(self.new_args(package))
        self.assertEqual(code, 0, err)
        ver = self.read_existing()["versions"][0]
        self.assertEqual(ver["sha256"], hashlib.sha256(data).hexdigest())
        self.assertEqual(ver["sizeBytes"], len(data))

    def test_download_and_changelog_urls_derived(self):
        data = make_cpm()
        package = self.write_package(data)
        code, out, err = self.run_publish(self.new_args(package))
        self.assertEqual(code, 0, err)
        ver = self.read_existing()["versions"][0]
        self.assertEqual(
            ver["downloadUrl"],
            f"{REPO}/releases/download/v1.0.0/acme.hello-1.0.0.cpm",
        )
        self.assertEqual(ver["changelogUrl"], f"{REPO}/releases/tag/v1.0.0")

    def test_repository_derived_from_git_remote(self):
        data = make_cpm()
        subprocess.run(["git", "init", "-q", str(self.pkg_dir)], check=True)
        subprocess.run(
            ["git", "-C", str(self.pkg_dir), "remote", "add", "origin", REPO + ".git"],
            check=True,
        )
        package = self.write_package(data)
        argv = self.base_args(
            package, "--license", "MIT", "--category", "extension",
            "--min-crest-version", "0.2.0",
        )
        code, out, err = self.run_publish(argv)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.read_existing()["repository"], REPO)

    def test_crest_namespace_rejected_without_flag(self):
        data = make_cpm(manifest_overrides={
            "id": "crest.my-theme", "name": "Mine", "publisher": "crest-ide",
            "version": "1.0.0",
        })
        package = self.write_package(data, name="crest.my-theme-1.0.0.cpm")
        code, out, err = self.run_publish(self.new_args(package))
        self.assertEqual(code, 1)
        self.assertIn("crest", err.lower())
        self.assertEqual(list(self.registry_dir.glob("*.json")), [])

    def test_crest_namespace_allowed_with_flag(self):
        data = make_cpm(manifest_overrides={
            "id": "crest.my-theme", "name": "Mine", "publisher": "crest-ide",
            "version": "1.0.0",
        })
        package = self.write_package(data, name="crest.my-theme-1.0.0.cpm")
        code, out, err = self.run_publish(
            self.new_args(package, "--allow-crest-namespace")
        )
        self.assertEqual(code, 0, err)
        self.assertTrue((self.registry_dir / "crest.my-theme.json").is_file())

    def test_dry_run_writes_nothing(self):
        data = make_cpm()
        package = self.write_package(data)
        code, out, err = self.run_publish(self.new_args(package, "--dry-run"))
        self.assertEqual(code, 0, err)
        self.assertIn("Dry run", out)
        self.assertEqual(list(self.registry_dir.glob("*.json")), [])

    def test_duplicate_id_case_insensitive_rejected(self):
        existing = registry_entry()
        self.write_existing(existing)
        before = (self.registry_dir / "acme.hello.json").read_bytes()
        data = make_cpm(manifest_overrides={"id": "ACME.hello", "version": "1.1.0"})
        package = self.write_package(data, name="ACME.hello-1.1.0.cpm")
        code, out, err = self.run_publish(self.new_args(package))
        self.assertEqual(code, 1)
        self.assertIn("duplicate", err.lower())
        self.assertEqual((self.registry_dir / "acme.hello.json").read_bytes(), before)
        self.assertEqual([p.name for p in self.registry_dir.glob("*.json")], ["acme.hello.json"])


class ExistingExtensionTests(PublishTestCase):
    def _existing_with_yanked(self):
        current = version_entry(make_cpm(), version="1.0.0")
        yanked = version_entry(
            b"old-bytes", version="0.9.0",
            sha256="a" * 64, sizeBytes=9, yanked=True,
            downloadUrl=f"{REPO}/releases/download/v0.9.0/acme.hello-0.9.0.cpm",
        )
        return registry_entry(versions=[current, yanked])

    def test_version_update_inserts_descending_and_preserves(self):
        existing = self._existing_with_yanked()
        path = self.write_existing(existing)
        old_current = dict(existing["versions"][0])
        old_yanked = dict(existing["versions"][1])

        data = make_cpm(manifest_overrides={"version": "1.1.0"})
        package = self.write_package(data, name="acme.hello-1.1.0.cpm")
        # No --license/--repository/--min-crest-version: all preserved/inherited.
        code, out, err = self.run_publish(self.base_args(package))
        self.assertEqual(code, 0, err)

        updated = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual([v["version"] for v in updated["versions"]], ["1.1.0", "1.0.0", "0.9.0"])
        self.assertEqual(updated["versions"][1], old_current)
        self.assertEqual(updated["versions"][2], old_yanked)
        self.assertTrue(updated["versions"][2]["yanked"])
        self.assertEqual(updated["versions"][0]["sha256"], hashlib.sha256(data).hexdigest())
        self.assertEqual(updated["versions"][0]["minCrestVersion"], "0.2.0")
        for field in ("id", "name", "publisher", "license", "repository", "homepage", "category", "tags", "description"):
            self.assertEqual(updated[field], existing[field], field)

    def test_existing_description_preserved_over_manifest(self):
        existing = registry_entry()
        self.write_existing(existing)
        data = make_cpm(manifest_overrides={
            "version": "1.1.0", "description": "A different manifest description",
        })
        package = self.write_package(data, name="acme.hello-1.1.0.cpm")
        code, out, err = self.run_publish(self.base_args(package))
        self.assertEqual(code, 0, err)
        self.assertEqual(self.read_existing()["description"], "Says hello")

    def test_duplicate_version_rejected_and_file_unchanged(self):
        existing = registry_entry()
        path = self.write_existing(existing)
        before = path.read_bytes()
        package = self.write_package(make_cpm())  # same version 1.0.0
        code, out, err = self.run_publish(self.base_args(package))
        self.assertEqual(code, 1)
        self.assertIn("duplicate", err.lower())
        self.assertEqual(path.read_bytes(), before)

    def test_downgrade_rejected_and_file_unchanged(self):
        current = version_entry(make_cpm(), version="2.0.0")
        existing = registry_entry(versions=[current])
        path = self.write_existing(existing)
        before = path.read_bytes()
        package = self.write_package(make_cpm())  # version 1.0.0 < 2.0.0
        code, out, err = self.run_publish(self.base_args(package))
        self.assertEqual(code, 1)
        self.assertIn("downgrade", err.lower())
        self.assertEqual(path.read_bytes(), before)

    def test_identity_mismatch_manifest_name(self):
        existing = registry_entry()
        path = self.write_existing(existing)
        before = path.read_bytes()
        data = make_cpm(manifest_overrides={"version": "1.1.0", "name": "Hello Evil"})
        package = self.write_package(data, name="acme.hello-1.1.0.cpm")
        code, out, err = self.run_publish(self.base_args(package))
        self.assertEqual(code, 1)
        self.assertIn("identity mismatch", err.lower())
        self.assertEqual(path.read_bytes(), before)

    def test_identity_mismatch_license_flag(self):
        existing = registry_entry()
        path = self.write_existing(existing)
        before = path.read_bytes()
        data = make_cpm(manifest_overrides={"version": "1.1.0"})
        package = self.write_package(data, name="acme.hello-1.1.0.cpm")
        code, out, err = self.run_publish(
            self.base_args(package, "--license", "Apache-2.0")
        )
        self.assertEqual(code, 1)
        self.assertIn("identity mismatch", err.lower())
        self.assertEqual(path.read_bytes(), before)

    def test_identity_mismatch_repository_flag(self):
        existing = registry_entry()
        path = self.write_existing(existing)
        before = path.read_bytes()
        data = make_cpm(manifest_overrides={"version": "1.1.0"})
        package = self.write_package(data, name="acme.hello-1.1.0.cpm")
        code, out, err = self.run_publish(
            self.base_args(package, "--repository", "https://github.com/other/repo")
        )
        self.assertEqual(code, 1)
        self.assertIn("identity mismatch", err.lower())
        self.assertEqual(path.read_bytes(), before)

    def test_identity_mismatch_manifest_publisher(self):
        existing = registry_entry()
        path = self.write_existing(existing)
        before = path.read_bytes()
        data = make_cpm(manifest_overrides={"version": "1.1.0", "publisher": "someone-else"})
        package = self.write_package(data, name="acme.hello-1.1.0.cpm")
        code, out, err = self.run_publish(self.base_args(package))
        self.assertEqual(code, 1)
        self.assertIn("identity mismatch", err.lower())
        self.assertEqual(path.read_bytes(), before)


class InvalidInputTests(PublishTestCase):
    def test_invalid_package_not_a_zip(self):
        package = self.write_package(b"this is not a zip archive")
        code, out, err = self.run_publish(self.new_args(package))
        self.assertEqual(code, 1)
        self.assertEqual(list(self.registry_dir.glob("*.json")), [])

    def test_invalid_package_does_not_corrupt_existing(self):
        existing = registry_entry()
        path = self.write_existing(existing)
        before = path.read_bytes()
        package = self.write_package(b"garbage", name="acme.hello-1.1.0.cpm")
        code, out, err = self.run_publish(self.base_args(package))
        self.assertEqual(code, 1)
        self.assertEqual(path.read_bytes(), before)

    def test_invalid_manifests(self):
        cases = {
            "empty id": {"id": ""},
            "empty name": {"name": ""},
            "bad semver": {"version": "1.0"},
            "unknown capability": {"capabilities": ["bogus"]},
            "schemaVersion 2": {"schemaVersion": 2},
        }
        for label, overrides in cases.items():
            with self.subTest(label=label):
                data = make_cpm(manifest_overrides=overrides)
                package = self.write_package(data, name="acme.hello-1.0.0.cpm")
                code, out, err = self.run_publish(self.new_args(package))
                self.assertEqual(code, 1, (label, out, err))
                self.assertEqual(list(self.registry_dir.glob("*.json")), [])

    def test_invalid_license_rejected(self):
        package = self.write_package(make_cpm())
        argv = self.base_args(
            package, "--license", "Not A License", "--category", "extension",
            "--repository", REPO, "--min-crest-version", "0.2.0",
        )
        code, out, err = self.run_publish(argv)
        self.assertEqual(code, 1)
        self.assertIn("license", err.lower())
        self.assertEqual(list(self.registry_dir.glob("*.json")), [])

    def test_missing_license_for_new_extension(self):
        package = self.write_package(make_cpm())
        argv = self.base_args(
            package, "--category", "extension", "--repository", REPO,
            "--min-crest-version", "0.2.0",
        )
        code, out, err = self.run_publish(argv)
        self.assertEqual(code, 1)
        self.assertIn("--license", err)
        self.assertEqual(list(self.registry_dir.glob("*.json")), [])

    def test_missing_min_crest_version_for_new_extension(self):
        package = self.write_package(make_cpm())
        argv = self.base_args(
            package, "--license", "MIT", "--category", "extension",
            "--repository", REPO,
        )
        code, out, err = self.run_publish(argv)
        self.assertEqual(code, 1)
        self.assertIn("--min-crest-version", err)
        self.assertEqual(list(self.registry_dir.glob("*.json")), [])

    def test_invalid_category_rejected_by_argparse(self):
        package = self.write_package(make_cpm())
        argv = self.new_args(package)
        argv[argv.index("theme")] = "bogus-category"
        with mock.patch.object(sys, "stdin", io.StringIO("")):
            with contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    p.main(argv)
        self.assertEqual(list(self.registry_dir.glob("*.json")), [])

    def test_non_cpm_suffix_rejected(self):
        package = self.write_package(make_cpm(), name="acme.hello-1.0.0.zip")
        code, out, err = self.run_publish(self.new_args(package))
        self.assertEqual(code, 1)
        self.assertEqual(list(self.registry_dir.glob("*.json")), [])

    def test_missing_package_file(self):
        code, out, err = self.run_publish(
            self.new_args(self.pkg_dir / "nope.cpm")
        )
        self.assertEqual(code, 1)
        self.assertEqual(list(self.registry_dir.glob("*.json")), [])


class HardeningSecurityTests(PublishTestCase):
    """B1: existing entry content id must match manifest id / filename stem,
    and no generated path may escape its target directory."""

    def _write_raw(self, entry, name="acme.hello.json"):
        path = self.registry_dir / name
        path.write_text(json.dumps(entry, indent=2) + "\n", encoding="utf-8")
        return path

    def test_relative_traversal_id_rejected_no_escape(self):
        marker = Path(tempfile.gettempdir()) / "crest-publish-pwned-marker.json"
        marker.unlink(missing_ok=True)
        self.addCleanup(lambda: marker.unlink(missing_ok=True))
        entry = registry_entry()
        entry["id"] = "../../crest-publish-pwned-marker"
        path = self._write_raw(entry)
        before = path.read_bytes()
        package = self.write_package(
            make_cpm(manifest_overrides={"version": "1.1.0"}), name="acme.hello-1.1.0.cpm"
        )
        code, out, err = self.run_publish(self.base_args(package))
        self.assertEqual(code, 1)
        self.assertIn("content id", err)
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse(marker.exists(), f"traversal wrote outside the registry: {marker}")

    def test_absolute_traversal_id_rejected_no_escape(self):
        marker = Path(tempfile.gettempdir()) / "crest-publish-abs-marker.json"
        marker.unlink(missing_ok=True)
        self.addCleanup(lambda: marker.unlink(missing_ok=True))
        entry = registry_entry()
        entry["id"] = str(Path(tempfile.gettempdir()) / "crest-publish-abs-marker")
        path = self._write_raw(entry)
        before = path.read_bytes()
        package = self.write_package(
            make_cpm(manifest_overrides={"version": "1.1.0"}), name="acme.hello-1.1.0.cpm"
        )
        code, out, err = self.run_publish(self.base_args(package))
        self.assertEqual(code, 1)
        self.assertIn("content id", err)
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse(marker.exists(), f"absolute path wrote outside the registry: {marker}")

    def test_content_id_mismatch_rejected(self):
        entry = registry_entry()
        entry["id"] = "other.id"
        path = self._write_raw(entry)
        before = path.read_bytes()
        package = self.write_package(
            make_cpm(manifest_overrides={"version": "1.1.0"}), name="acme.hello-1.1.0.cpm"
        )
        code, out, err = self.run_publish(self.base_args(package))
        self.assertEqual(code, 1)
        self.assertIn("content id", err)
        self.assertEqual(path.read_bytes(), before)


class MalformedExistingTests(PublishTestCase):
    """B2/B4/B5: malformed or yanked existing entries fail cleanly (no crash,
    no modification) instead of raising KeyError/TypeError/ValueError."""

    def _write_raw(self, obj):
        path = self.registry_dir / "acme.hello.json"
        path.write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8")
        return path

    def _update_package(self):
        return self.write_package(
            make_cpm(manifest_overrides={"version": "1.1.0"}), name="acme.hello-1.1.0.cpm"
        )

    def test_empty_object_existing_rejected_cleanly(self):
        path = self._write_raw({})
        before = path.read_bytes()
        code, out, err = self.run_publish(self.base_args(self._update_package()))
        self.assertEqual(code, 1)
        self.assertIn("content id", err)
        self.assertEqual(path.read_bytes(), before)

    def test_missing_identity_keys_rejected_cleanly(self):
        path = self._write_raw({"id": "acme.hello", "repository": REPO})
        before = path.read_bytes()
        code, out, err = self.run_publish(self.base_args(self._update_package()))
        self.assertEqual(code, 1)
        self.assertIn("malformed", err)
        self.assertEqual(path.read_bytes(), before)

    def test_versions_string_rejected_cleanly(self):
        entry = registry_entry()
        entry["versions"] = "1.0.0"
        path = self._write_raw(entry)
        before = path.read_bytes()
        code, out, err = self.run_publish(self.base_args(self._update_package()))
        self.assertEqual(code, 1)
        self.assertIn("malformed", err)
        self.assertEqual(path.read_bytes(), before)

    def test_versions_dict_rejected_cleanly(self):
        entry = registry_entry()
        entry["versions"] = {"version": "1.0.0"}
        path = self._write_raw(entry)
        before = path.read_bytes()
        code, out, err = self.run_publish(self.base_args(self._update_package()))
        self.assertEqual(code, 1)
        self.assertIn("malformed", err)
        self.assertEqual(path.read_bytes(), before)

    def test_versions_non_dict_entries_rejected_cleanly(self):
        entry = registry_entry()
        entry["versions"] = ["x"]
        path = self._write_raw(entry)
        before = path.read_bytes()
        code, out, err = self.run_publish(
            self.base_args(self._update_package(), "--min-crest-version", "0.2.0",
                           "--max-crest-version", "9.9.9")
        )
        self.assertEqual(code, 1)
        self.assertIn("malformed", err)
        self.assertEqual(path.read_bytes(), before)

    def test_unsorted_existing_versions_rejected(self):
        v_old = version_entry(b"old", version="0.9.0", sha256="a" * 64, sizeBytes=3,
                              downloadUrl=f"{REPO}/releases/download/v0.9.0/acme.hello-0.9.0.cpm")
        v_cur = version_entry(make_cpm(), version="1.0.0")
        entry = registry_entry(versions=[v_old, v_cur])  # ascending = malformed
        path = self._write_raw(entry)
        before = path.read_bytes()
        code, out, err = self.run_publish(self.base_args(self._update_package()))
        self.assertEqual(code, 1)
        self.assertIn("descending", err)
        self.assertEqual(path.read_bytes(), before)

    def test_whole_entry_yanked_rejected(self):
        entry = registry_entry()
        entry["yanked"] = True
        path = self._write_raw(entry)
        before = path.read_bytes()
        code, out, err = self.run_publish(self.base_args(self._update_package()))
        self.assertEqual(code, 1)
        self.assertIn("yanked", err.lower())
        self.assertEqual(path.read_bytes(), before)


class DerivationRegressionTests(PublishTestCase):
    """B3: repository derivation must never fall back to the cwd repo."""

    def test_cwd_repo_not_used_as_fallback(self):
        other = self.root / "other-repo"
        other.mkdir()
        subprocess.run(["git", "init", "-q", str(other)], check=True)
        subprocess.run(
            ["git", "-C", str(other), "remote", "add", "origin",
             "https://github.com/wrong/unrelated.git"],
            check=True,
        )
        package = self.write_package(make_cpm())  # pkg dir has no git repo
        argv = self.base_args(
            package, "--license", "MIT", "--category", "extension",
            "--min-crest-version", "0.2.0",
        )
        old_cwd = Path.cwd()
        try:
            import os
            os.chdir(other)
            try:
                code, out, err = self.run_publish(argv)
            finally:
                os.chdir(old_cwd)
        finally:
            pass
        self.assertEqual(code, 1)
        self.assertIn("repository", err.lower())
        self.assertEqual(list(self.registry_dir.glob("*.json")), [])

    def test_ssh_remote_derivation(self):
        subprocess.run(["git", "init", "-q", str(self.pkg_dir)], check=True)
        subprocess.run(
            ["git", "-C", str(self.pkg_dir), "remote", "add", "origin",
             "git@github.com:acme/crest-hello.git"],
            check=True,
        )
        package = self.write_package(make_cpm())
        argv = self.base_args(
            package, "--license", "MIT", "--category", "extension",
            "--min-crest-version", "0.2.0",
        )
        code, out, err = self.run_publish(argv)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.read_existing()["repository"], REPO)


class SemVerEdgeRegressionTests(PublishTestCase):
    def test_prerelease_downgrade_rejected(self):
        path = self.write_existing(registry_entry())
        before = path.read_bytes()
        package = self.write_package(
            make_cpm(manifest_overrides={"version": "1.0.0-alpha.1"}),
            name="acme.hello-1.0.0-alpha.1.cpm",
        )
        code, out, err = self.run_publish(self.base_args(package))
        self.assertEqual(code, 1)
        self.assertIn("downgrade", err.lower())
        self.assertEqual(path.read_bytes(), before)

    def test_prerelease_to_release_accepted(self):
        alpha = version_entry(
            b"a", version="1.0.0-alpha.1", sha256="b" * 64, sizeBytes=1,
            downloadUrl=f"{REPO}/releases/download/v1.0.0-alpha.1/acme.hello-1.0.0-alpha.1.cpm",
        )
        path = self.write_existing(registry_entry(versions=[alpha]))
        package = self.write_package(make_cpm(), name="acme.hello-1.0.0.cpm")
        code, out, err = self.run_publish(self.base_args(package))
        self.assertEqual(code, 0, err)
        updated = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual([v["version"] for v in updated["versions"]], ["1.0.0", "1.0.0-alpha.1"])

    def test_build_metadata_duplicate_rejected(self):
        path = self.write_existing(registry_entry())
        before = path.read_bytes()
        package = self.write_package(
            make_cpm(manifest_overrides={"version": "1.0.0+build"}),
            name="acme.hello-1.0.0+build.cpm",
        )
        code, out, err = self.run_publish(self.base_args(package))
        self.assertEqual(code, 1)
        self.assertIn("duplicate", err.lower())
        self.assertEqual(path.read_bytes(), before)


class CleanupRegressionTests(PublishTestCase):
    """B6/B7 + atomicity lock-ins."""

    def test_manifest_description_mismatch_warns_and_preserves(self):
        self.write_existing(registry_entry())
        data = make_cpm(manifest_overrides={
            "version": "1.1.0", "description": "A different manifest description",
        })
        package = self.write_package(data, name="acme.hello-1.1.0.cpm")
        code, out, err = self.run_publish(self.base_args(package))
        self.assertEqual(code, 0, err)
        self.assertIn("warning", err.lower())
        self.assertIn("differs from the existing registry description", err)
        self.assertEqual(self.read_existing()["description"], "Says hello")

    def test_max_crest_version_explicit_set_on_new(self):
        package = self.write_package(make_cpm())
        code, out, err = self.run_publish(
            self.new_args(package, "--max-crest-version", "2.0.0")
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(self.read_existing()["versions"][0]["maxCrestVersion"], "2.0.0")

    def test_max_crest_version_null_clears_inherited(self):
        current = version_entry(make_cpm(), version="1.0.0", maxCrestVersion="1.5.0")
        self.write_existing(registry_entry(versions=[current]))
        package = self.write_package(
            make_cpm(manifest_overrides={"version": "1.1.0"}), name="acme.hello-1.1.0.cpm"
        )
        code, out, err = self.run_publish(
            self.base_args(package, "--max-crest-version", "null")
        )
        self.assertEqual(code, 0, err)
        updated = self.read_existing()
        self.assertEqual(updated["versions"][0]["version"], "1.1.0")
        self.assertIsNone(updated["versions"][0]["maxCrestVersion"])
        # Inherited bound of the *old* version is untouched.
        self.assertEqual(updated["versions"][1]["maxCrestVersion"], "1.5.0")

    def test_published_at_override(self):
        package = self.write_package(make_cpm())
        code, out, err = self.run_publish(
            self.new_args(package, "--published-at", "2026-01-02T03:04:05Z")
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(
            self.read_existing()["versions"][0]["publishedAt"], "2026-01-02T03:04:05Z"
        )

    def test_dry_run_existing_leaves_file_unchanged(self):
        path = self.write_existing(registry_entry())
        before = path.read_bytes()
        package = self.write_package(
            make_cpm(manifest_overrides={"version": "1.1.0"}), name="acme.hello-1.1.0.cpm"
        )
        code, out, err = self.run_publish(self.base_args(package, "--dry-run"))
        self.assertEqual(code, 0, err)
        self.assertEqual(path.read_bytes(), before)

    def test_target_is_directory_fails_cleanly_without_leftovers(self):
        target = self.registry_dir / "acme.hello.json"
        target.mkdir()
        package = self.write_package(make_cpm())
        code, out, err = self.run_publish(self.new_args(package))
        self.assertEqual(code, 1)
        self.assertTrue(target.is_dir())
        self.assertEqual(list(self.registry_dir.glob(".*.tmp")), [])
        self.assertEqual(list(self.registry_dir.glob("*.tmp")), [])

    def test_symlinked_registry_target_replaced_victim_intact(self):
        existing = registry_entry()
        victim = self.root / "victim.json"
        victim.write_text(json.dumps(existing, indent=2) + "\n", encoding="utf-8")
        link = self.registry_dir / "acme.hello.json"
        link.symlink_to(victim)
        package = self.write_package(
            make_cpm(manifest_overrides={"version": "1.1.0"}), name="acme.hello-1.1.0.cpm"
        )
        code, out, err = self.run_publish(self.base_args(package))
        self.assertEqual(code, 0, err)
        self.assertFalse(link.is_symlink())
        self.assertEqual(len(json.loads(victim.read_text(encoding="utf-8"))["versions"]), 1)
        self.assertEqual(len(json.loads(link.read_text(encoding="utf-8"))["versions"]), 2)


if __name__ == "__main__":
    unittest.main()
