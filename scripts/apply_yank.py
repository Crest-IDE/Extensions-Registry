#!/usr/bin/env python3
"""Apply a validated yank request to a registry manifest (local only).

Flips `yanked: true` on the whole extension or one version. Never deletes
files or versions, never changes immutable fields. Deterministic, atomic,
fail-closed — mirrors scripts/apply_submission.py write discipline.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

import validate as v  # noqa: E402
from apply_submission import _resolve_contained, is_safe_id  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent
ALLOWED_KEYS = {"id", "version", "reason"}


def _fail(errors: List[str]) -> Dict[str, Any]:
    return {"valid": False, "errors": errors, "written_path": None, "changed": False}


def apply_yank(request: Any, registry_dir, *, allow_crest_namespace: bool = False,
               allow_metadata_change: bool = False) -> Dict[str, Any]:
    registry_path = Path(registry_dir)
    if not registry_path.is_dir():
        return _fail([f"registry directory does not exist: {registry_path}"])
    if not isinstance(request, dict):
        return _fail(["request: must be a JSON object"])
    unknown = sorted(set(request) - ALLOWED_KEYS)
    if unknown:
        return _fail([f"request: unknown field(s) {unknown}"])

    ext_id = request.get("id")
    if not is_safe_id(ext_id):
        return _fail([f"request: invalid extension ID {ext_id!r}"])
    version = request.get("version")
    if version is not None and (not isinstance(version, str) or v.parse_semver(version) is None):
        return _fail([f"request: version: invalid SemVer {version!r}"])

    dest = _resolve_contained(registry_path, ext_id)
    if dest is None:
        return _fail(["request: unsafe destination path"])
    if dest.is_symlink():
        return _fail([f"destination is a symlink: {dest}"])
    if not dest.exists():
        return _fail([f"request: extension ID {ext_id!r} does not exist in the registry"])
    if not dest.is_file():
        return _fail([f"destination is not a regular file: {dest}"])
    try:
        base_entry = json.loads(dest.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return _fail([f"existing manifest unreadable: {exc}"])
    if not isinstance(base_entry, dict):
        return _fail([f"existing manifest is not an object: {dest}"])

    new_entry = copy.deepcopy(base_entry)
    if version is None:
        if new_entry.get("yanked"):
            return _fail([f"{ext_id}.json: extension is already yanked"])
        new_entry["yanked"] = True
    else:
        match = [ver for ver in new_entry.get("versions") or []
                 if isinstance(ver, dict) and ver.get("version") == version]
        if not match:
            return _fail([f"request: version {version!r} does not exist for {ext_id!r}"])
        if match[0].get("yanked"):
            return _fail([f"{ext_id}.json: version {version!r} is already yanked"])
        match[0]["yanked"] = True

    # Re-validate the full resulting entry before touching disk: schema,
    # semantics (existing entry, changed — crest namespace needs the flag),
    # and immutability vs the published entry (only yanked may differ).
    errors: List[str] = []
    try:
        validator = v.load_schema(REPO_ROOT / "schemas" / "extension.schema.json")
        fname = f"{ext_id}.json"
        errors.extend(v.schema_errors(validator, new_entry, fname))
        errors.extend(v.validate_entry_semantics(
            new_entry, fname, is_new=False,
            allow_crest_namespace=allow_crest_namespace, is_changed=True,
        ))
        errors.extend(v.compare_immutable(
            base_entry, new_entry, fname,
            allow_metadata_change=allow_metadata_change,
        ))
    except Exception as exc:  # infrastructure error: fail closed
        errors.append(f"validation: infrastructure error: {exc}")
    if errors:
        return _fail(errors)

    content = json.dumps(new_entry, indent=2, ensure_ascii=False) + "\n"
    try:
        fd, tmp_path = tempfile.mkstemp(prefix=f".{ext_id}.", dir=str(registry_path))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(content)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_path, dest)
        except Exception:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise
    except Exception as exc:
        return _fail([f"write failed: {exc}"])

    return {
        "valid": True,
        "errors": [],
        "written_path": str(dest),
        "changed": True,
        "extension_id": ext_id,
        "version": version,
        "yank_scope": "version" if version is not None else "extension",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--request", required=True, help="Path to yank request JSON file")
    parser.add_argument("--registry-dir", required=True)
    parser.add_argument("--allow-crest-namespace", action="store_true")
    parser.add_argument("--allow-metadata-change", action="store_true")
    args = parser.parse_args(argv)
    request = json.loads(Path(args.request).read_text(encoding="utf-8"))
    result = apply_yank(request, args.registry_dir,
                        allow_crest_namespace=args.allow_crest_namespace,
                        allow_metadata_change=args.allow_metadata_change)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
