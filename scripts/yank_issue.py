#!/usr/bin/env python3
"""Parse and validate a Crest extension yank request from a GitHub Issue.

Local-only like publish_issue.py: no network, no GitHub API calls, and the
submitted content is never executed. A yank request hides an extension (or
one version) from the public index by flipping `yanked: true`; it never
deletes registry files (removal stays a manual maintainer PR — see
SECURITY.md). Request payload (sentinel-wrapped JSON):

    <!-- crest-yank:v1 -->
    {"id": "<extension-id>", "version": "<semver or null>", "reason": "<optional>"}
    <!-- /crest-yank:v1 -->

`version: null` (or omitted) yanks the whole extension.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

import publish_issue as pi  # noqa: E402
import validate as v  # noqa: E402

OPEN_SENTINEL = "<!-- crest-yank:v1 -->"
CLOSE_SENTINEL = "<!-- /crest-yank:v1 -->"
REPO_ROOT = Path(__file__).resolve().parent.parent
ALLOWED_KEYS = {"id", "version", "reason"}
MAX_REASON_CHARS = 500


def parse_request(raw_payload: str):
    """Strict-JSON parse reusing publish_issue's fence/duplicate handling.

    Returns (request_or_None, errors, raw_hash, canonical_hash_or_None).
    """
    return pi.parse_payload(raw_payload)


def _find_entry(registry_dir: Path, ext_id: str):
    """Return (entry_or_None, [errors]) for ext_id in the registry dir."""
    entries, errors, _ = v.load_registry_dir(registry_dir)
    if errors:
        return None, [f"registry: cannot load registry: {errors[0]}"]
    entry = entries.get(ext_id)
    if entry is None:
        # Registry keys are case-sensitive IDs; also catch case-only matches
        # so the error message names the real entry.
        for key in entries:
            if key.lower() == ext_id.lower():
                return None, [f"request: extension ID {ext_id!r} does not exist "
                              f"(registry has {key!r}; IDs are case-sensitive)"]
        return None, [f"request: extension ID {ext_id!r} does not exist in the registry"]
    return entry, []


def validate_yank_request(body: str, *, registry_dir=None,
                          author: Optional[str] = None) -> Dict[str, Any]:
    """Validate a yank request body against the current registry."""
    errors: List[str] = []
    warnings: List[str] = []
    registry_path = Path(registry_dir) if registry_dir else (REPO_ROOT / "registry")

    raw_payload, extract_errors = pi.extract_payload(body, OPEN_SENTINEL, CLOSE_SENTINEL)
    errors.extend(extract_errors)

    request = None
    raw_hash = None
    canonical_hash = None
    if raw_payload is not None:
        request, parse_errors, raw_hash, canonical_hash = parse_request(raw_payload)
        errors.extend(parse_errors)

    ext_id = None
    version = None
    scope = None
    if isinstance(request, dict):
        unknown = sorted(set(request) - ALLOWED_KEYS)
        if unknown:
            errors.append(f"request: unknown field(s) {unknown} (allowed: {sorted(ALLOWED_KEYS)})")
        ext_id = request.get("id")
        if not v.is_valid_id(ext_id):
            errors.append(f"request: id: invalid extension ID {ext_id!r}")
            ext_id = None
        version = request.get("version")
        if version is not None and not isinstance(version, str):
            errors.append("request: version: must be a SemVer string or null")
            version = None
        elif isinstance(version, str) and v.parse_semver(version) is None:
            errors.append(f"request: version: invalid SemVer {version!r}")
            version = None
        reason = request.get("reason")
        if reason is not None and (not isinstance(reason, str) or len(reason) > MAX_REASON_CHARS):
            errors.append(f"request: reason: must be a string of at most {MAX_REASON_CHARS} characters")
        scope = "version" if version is not None else "extension"

    # Registry-state checks (only meaningful with a well-formed request).
    if ext_id is not None and not errors:
        entry, lookup_errors = _find_entry(registry_path, ext_id)
        errors.extend(lookup_errors)
        if entry is not None:
            if author and entry.get("repository"):
                repo = v.normalize_repository(entry["repository"])
                if repo is not None and repo[0] != author.lower():
                    warnings.append(
                        f"ownership: issue author {author!r} does not match the "
                        f"repository owner {repo[0]!r}; a maintainer must verify "
                        "ownership independently before dispatching the yank"
                    )
            if scope == "extension":
                if entry.get("yanked"):
                    errors.append(f"request: extension {ext_id!r} is already yanked")
            else:
                match = [ver for ver in entry.get("versions") or []
                         if isinstance(ver, dict) and ver.get("version") == version]
                if not match:
                    errors.append(f"request: version {version!r} does not exist for {ext_id!r}")
                elif match[0].get("yanked"):
                    errors.append(f"request: version {version!r} of {ext_id!r} is already yanked")

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "extension_id": ext_id,
        "version": version,
        "yank_scope": scope,
        "raw_payload_sha256": raw_hash,
        "canonical_json_sha256": canonical_hash,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--title", default="")
    parser.add_argument("--author", default=None,
                        help="GitHub login of the issue author (ownership warning)")
    parser.add_argument("--registry-dir", default=None)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--body", default=None)
    group.add_argument("--body-file", default=None)
    args = parser.parse_args(argv)

    body = args.body if args.body is not None else Path(args.body_file).read_text(encoding="utf-8")
    result = validate_yank_request(body, registry_dir=args.registry_dir, author=args.author)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
