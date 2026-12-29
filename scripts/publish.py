#!/usr/bin/env python3
"""Generate a registry entry from a local .cpm package.

Usage:
  python3 scripts/publish.py ./acme.hello-1.0.0.cpm \
      --license MIT --category extension --min-crest-version 0.2.0

The manifest inside the .cpm is the source of truth for id/name/version/
capabilities; SHA-256, size, timestamps and release URLs are derived.
Judgement fields (license, category, minCrestVersion, description) are
never invented: they come from flags, an existing registry entry, the
manifest description, or an interactive prompt.

Nothing is committed or pushed. Existing registry data is preserved:
frozen identity fields are never silently changed, published versions
are never edited, and the registry file is replaced atomically only
after the candidate passes the same validation CI runs (offline).
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from validate import (  # noqa: E402
    CATEGORIES,
    MAX_DOWNLOAD_BYTES,
    inspect_cpm,
    is_valid_id,
    load_registry_dir,
    normalize_repository,
    parse_semver,
    run_validation,
    validate_spdx,
    verify_package_bytes,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_REGISTRY_DIR = REPO_ROOT / "registry"
DEFAULT_SCHEMA = REPO_ROOT / "schemas" / "extension.schema.json"


class PublishError(Exception):
    """User-facing generation failure. The registry file is not touched."""


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------

def _interactive() -> bool:
    try:
        return sys.stdin.isatty() and sys.stdout.isatty()
    except Exception:
        return False


def _require(label: str, value, hint: str):
    """Return value, prompt on a TTY, or fail loudly. Never invents data."""
    if value not in (None, ""):
        return value
    if _interactive():
        entered = input(f"{label}: ").strip()
        if entered:
            return entered
    raise PublishError(f"missing {label}: pass {hint} (or provide it in the manifest/existing entry)")


def _canonical_repo(raw: str, origin: str) -> str:
    text = raw.strip().rstrip("/")
    if text.endswith(".git"):
        text = text[:-4]
    parsed = normalize_repository(text)
    if parsed is None:
        raise PublishError(f"{origin}: must be https://github.com/<owner>/<repo>, got {raw!r}")
    owner, repo = text.split("/")[-2:]
    return f"https://github.com/{owner}/{repo}"


def _parse_github_remote(url: str):
    """Return canonical https://github.com/<owner>/<repo> or None."""
    text = url.strip()
    for prefix in ("git@github.com:", "ssh://git@github.com/"):
        if text.startswith(prefix):
            text = "https://github.com/" + text[len(prefix):]
            break
    if text.startswith("https://github.com/"):
        text = text.rstrip("/")
        if text.endswith(".git"):
            text = text[:-4]
        return text if normalize_repository(text) else None
    return None


def _derive_repository(package_path: Path):
    """Best-effort: git origin of the package's own repository.

    Only the package directory is consulted (git walks up to the repo
    root). The cwd is deliberately NOT used: deriving a repository from
    whatever repo the user happens to stand in silently produced wrong
    download URLs (review finding B3).
    """
    start = package_path.resolve().parent
    try:
        out = subprocess.run(
            ["git", "-C", str(start), "remote", "get-url", "origin"],
            capture_output=True, text=True, timeout=10, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode == 0:
        return _parse_github_remote(out.stdout or "")
    return None


def _safe_child_path(directory: Path, filename: str) -> Path:
    """Join a plain filename onto a directory, refusing traversal/absolute names."""
    if (
        not filename
        or filename in (".", "..")
        or "/" in filename
        or "\\" in filename
        or "\x00" in filename
    ):
        raise PublishError(f"unsafe generated filename {filename!r}; refusing to write outside the registry directory")
    child = directory / filename
    if child.resolve().parent != directory.resolve():
        raise PublishError(f"unsafe generated path {filename!r}; refusing to write outside the registry directory")
    return child


def _parse_tags(raw):
    if raw is None:
        return None
    return [t.strip() for t in raw.split(",") if t.strip()]


# --------------------------------------------------------------------------
# Existing entry handling
# --------------------------------------------------------------------------

def _validate_existing_shape(entry: dict, path: Path):
    """Reject malformed existing entries cleanly instead of crashing later.

    The content `id` must match the manifest id (and the filename stem):
    an unchecked id was used to build output paths (review finding B1).
    Versions must be a list of objects with valid SemVer versions in
    strictly descending order (B2/B4).
    """
    for field in ("name", "publisher", "license", "repository"):
        if not isinstance(entry.get(field), str) or not entry.get(field):
            raise PublishError(
                f"existing registry file {path} is malformed: missing or invalid {field!r}; "
                "refusing to overwrite it (run scripts/validate.py on the registry)"
            )
    versions = entry.get("versions")
    if not isinstance(versions, list) or not versions:
        raise PublishError(
            f"existing registry file {path} is malformed: 'versions' must be a non-empty array; "
            "refusing to overwrite it (run scripts/validate.py on the registry)"
        )
    keys = []
    for ver in versions:
        if not isinstance(ver, dict) or parse_semver(str(ver.get("version", ""))) is None:
            raise PublishError(
                f"existing registry file {path} is malformed: every version must be an object "
                "with a valid SemVer 'version'; refusing to overwrite it"
            )
        keys.append(parse_semver(str(ver["version"])))
    for prev, cur in zip(keys, keys[1:]):
        if not prev > cur:
            raise PublishError(
                f"existing registry file {path} is malformed: versions are not in strictly "
                "descending SemVer order; refusing to overwrite it (run scripts/validate.py)"
            )


def _load_existing(registry_dir: Path, ext_id: str):
    # ext_id comes from the inspected manifest (is_valid_id-checked in
    # inspect_cpm), so this join cannot traverse. A symlinked target file
    # is safe here: _write_atomic replaces the link itself via rename.
    path = registry_dir / f"{ext_id}.json"
    if not path.is_file():
        return None, path
    try:
        entry = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PublishError(f"existing registry file {path} is unreadable ({exc}); refusing to overwrite it")
    if not isinstance(entry, dict):
        raise PublishError(f"existing registry file {path} is not a JSON object; refusing to overwrite it")
    content_id = entry.get("id")
    if not isinstance(content_id, str) or content_id != ext_id or not is_valid_id(content_id):
        raise PublishError(
            f"existing registry file {path} content id {content_id!r} does not match "
            f"manifest id {ext_id!r}; refusing to overwrite it"
        )
    _validate_existing_shape(entry, path)
    return entry, path


def _check_duplicate_id(registry_dir: Path, ext_id: str, existing):
    if existing is not None or not registry_dir.is_dir():
        return
    entries, errors, _ = load_registry_dir(registry_dir)
    if errors:
        raise PublishError("existing registry has load errors; refusing to generate:\n" + "\n".join(errors))
    for other_id in entries:
        if other_id.lower() == ext_id.lower():
            raise PublishError(
                f"duplicate extension ID {ext_id!r}: case-insensitive match with existing {other_id!r}"
            )


def _check_identity(field: str, current, proposed):
    if proposed not in (None, "") and current is not None and proposed != current:
        raise PublishError(
            f"identity mismatch for {field}: existing entry has {current!r}, "
            f"package/flags propose {proposed!r}. Frozen identity fields are never "
            "silently changed (see CONTRIBUTING.md exceptional metadata process)."
        )


# --------------------------------------------------------------------------
# Candidate construction
# --------------------------------------------------------------------------

def _resolve_identity_fields(args, manifest, existing, repository):
    fields = {}
    # name: manifest is authoritative, frozen once published.
    fields["name"] = str(manifest.get("name", "")).strip()
    _check_identity("name", existing.get("name") if existing is not None else None, fields["name"])
    if existing is not None:
        fields["name"] = existing["name"]

    # publisher: explicit flag > manifest > existing > repository owner.
    publisher = args.publisher or str(manifest.get("publisher") or "").strip()
    _check_identity("publisher", existing.get("publisher") if existing is not None else None, publisher)
    if existing is not None:
        fields["publisher"] = existing["publisher"]
    else:
        owner = repository.split("/")[-2]
        fields["publisher"] = publisher or owner

    # license: frozen; flag or preserved, never invented.
    if existing is not None:
        _check_identity("license", existing.get("license"), args.license)
        fields["license"] = existing["license"]
    else:
        fields["license"] = _require("license", args.license, "--license")

    # repository: frozen; explicit/derived is identity-checked for updates.
    if existing is not None:
        if normalize_repository(repository) != normalize_repository(str(existing.get("repository", ""))):
            raise PublishError(
                f"identity mismatch for repository: existing entry has {existing.get('repository')!r}, "
                f"proposed {repository!r}. Frozen identity fields are never silently changed."
            )
        fields["repository"] = existing["repository"]
    else:
        fields["repository"] = repository

    # homepage: frozen.
    if existing is not None:
        _check_identity("homepage", existing.get("homepage"), args.homepage)
        fields["homepage"] = existing.get("homepage")
    else:
        fields["homepage"] = args.homepage or None

    return fields


def _resolve_entry_fields(args, manifest, existing):
    if existing is not None and args.description is None:
        description = existing.get("description", "")
    else:
        description = args.description or str(manifest.get("description") or "").strip()
    description = _require("description", description, "--description")

    if args.category is not None:
        category = args.category
    elif existing is not None:
        category = existing.get("category")
    else:
        category = _require("category", None, "--category")

    if args.tags is not None:
        tags = args.tags
    elif existing is not None:
        tags = existing.get("tags") or []
    else:
        tags = []
    return description, category, tags


def _build_candidate(args, package_path, data, manifest, existing, repository):
    ext_id = str(manifest["id"]).strip()
    version = str(manifest["version"]).strip()
    identity = _resolve_identity_fields(args, manifest, existing, repository)
    description, category, tags = _resolve_entry_fields(args, manifest, existing)

    latest_existing = None
    if existing is not None and existing.get("versions"):
        latest_existing = existing["versions"][0]

    min_crest = args.min_crest_version
    if min_crest is None and latest_existing:
        min_crest = latest_existing.get("minCrestVersion")
    min_crest = _require("minCrestVersion", min_crest, "--min-crest-version")
    raw_max = getattr(args, "max_crest_version", None)
    if raw_max is not None:
        # Explicit "null" clears an inherited upper bound (Phase 1.1, B7);
        # omitting the flag keeps the previous inherit behavior.
        max_crest = None if str(raw_max).lower() == "null" else raw_max
    elif latest_existing:
        max_crest = latest_existing.get("maxCrestVersion")
    else:
        max_crest = None

    file_name = package_path.name
    conventional = f"{ext_id}-{version}.cpm"
    if file_name != conventional:
        print(
            f"warning: package file is named {file_name!r}; conventional name is "
            f"{conventional!r}. The download URL will use the actual basename.",
            file=sys.stderr,
        )

    new_version = {
        "version": version,
        "publishedAt": args.published_at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "downloadUrl": f"{repository}/releases/download/v{version}/{file_name}",
        "sha256": hashlib.sha256(data).hexdigest(),
        "sizeBytes": len(data),
        "manifestSchemaVersion": manifest.get("schemaVersion", 1),
        "capabilities": list(manifest.get("capabilities") or []),
        "minCrestVersion": min_crest,
        "maxCrestVersion": max_crest,
        "changelogUrl": f"{repository}/releases/tag/v{version}",
        "yanked": False,
    }

    if existing is None:
        return {
            "registrySchemaVersion": 1,
            "id": ext_id,
            "name": identity["name"],
            "publisher": identity["publisher"],
            "description": description,
            "category": category,
            "tags": tags,
            "license": identity["license"],
            "repository": identity["repository"],
            "homepage": identity["homepage"],
            "yanked": False,
            "versions": [new_version],
        }, new_version

    # Existing extension: preserve everything, append only the new version.
    manifest_description = str(manifest.get("description") or "").strip()
    if args.description is None and manifest_description and manifest_description != description:
        print(
            f"warning: manifest description {manifest_description!r} differs from the "
            f"existing registry description {description!r}; preserving the registry value "
            "(pass --description to update it).",
            file=sys.stderr,
        )
    new_key = parse_semver(version)
    existing_versions = copy.deepcopy(existing.get("versions") or [])
    for ver in existing_versions:
        if not isinstance(ver, dict):
            continue
        other = parse_semver(str(ver.get("version", "")))
        if other is not None and new_key is not None and other == new_key:
            raise PublishError(
                f"duplicate version {version!r}: already published for {ext_id} "
                "(yank it instead of re-publishing, or bump the version)"
            )
    if existing_versions and new_key is not None:
        # _load_existing guarantees dict versions with valid SemVer.
        latest_key, latest_version = max(
            ((parse_semver(str(v["version"])), str(v["version"])) for v in existing_versions),
            key=lambda item: item[0],
        )
        if new_key <= latest_key:
            raise PublishError(
                f"downgrade rejected: {version!r} is not greater than the "
                f"already-published latest version {latest_version!r}. "
                "Published versions are immutable and append-only."
            )
    candidate = copy.deepcopy(existing)
    candidate["description"] = description
    candidate["category"] = category
    candidate["tags"] = tags
    merged = existing_versions + [new_version]
    merged.sort(key=lambda v: parse_semver(str(v.get("version", ""))) or (), reverse=True)
    candidate["versions"] = merged
    return candidate, new_version


# --------------------------------------------------------------------------
# Validation (reuses validate.py; check_packages=none + local bytes check)
# --------------------------------------------------------------------------

def _validate_candidate(args, candidate, new_version, data, registry_dir, schema_path):
    """Local package check + the same full-registry validation CI runs (offline).

    Package integrity is verified against the author's local bytes (the
    bytes that must be uploaded to the Release); metadata/schema/
    immutability are verified by validate.run_validation on a temp copy
    of the registry where only the candidate file differs.
    """
    errors = []
    errors.extend(verify_package_bytes(data, new_version, candidate))

    base_dir = registry_dir if registry_dir.is_dir() else None
    with tempfile.TemporaryDirectory(prefix="crest-publish-") as td:
        target = Path(td) / "registry"
        target.mkdir()
        if base_dir:
            for src in sorted(base_dir.glob("*.json")):
                shutil.copyfile(src, target / src.name)
        dest = _safe_child_path(target, f"{candidate['id']}.json")
        dest.write_text(json.dumps(candidate, ensure_ascii=False) + "\n", encoding="utf-8")
        errors.extend(run_validation(
            registry_dir=target,
            base_registry_dir=base_dir,
            schema_path=schema_path,
            check_packages="none",
            allow_crest_namespace=args.allow_crest_namespace,
        ))
    return errors


def _write_atomic(path: Path, payload_text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload_text)
        try:
            os.chmod(tmp_name, 0o644)
        except OSError:
            pass
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


# --------------------------------------------------------------------------
# Main flow
# --------------------------------------------------------------------------

def generate(args) -> dict:
    package_path = Path(args.package).expanduser()
    if not package_path.is_file():
        raise PublishError(f"package not found: {package_path}")
    if package_path.suffix != ".cpm":
        raise PublishError(f"package must be a .cpm file, got {package_path.name!r}")
    size = package_path.stat().st_size
    if size > MAX_DOWNLOAD_BYTES:
        raise PublishError(f"package exceeds the {MAX_DOWNLOAD_BYTES}-byte (100 MB) limit ({size} bytes)")
    if size == 0:
        raise PublishError("package is empty")

    registry_dir = Path(args.registry_dir).expanduser()
    schema_path = Path(args.schema).expanduser()
    data = package_path.read_bytes()

    manifest, pkg_errors = inspect_cpm(io.BytesIO(data))
    if pkg_errors:
        raise PublishError("invalid .cpm package:\n" + "\n".join(pkg_errors))
    if manifest is None:
        raise PublishError("invalid .cpm package: missing manifest")

    ext_id = str(manifest.get("id", "")).strip()
    existing, target_path = _load_existing(registry_dir, ext_id)
    _check_duplicate_id(registry_dir, ext_id, existing)
    if existing is not None and existing.get("yanked") is True:
        raise PublishError(
            f"extension {ext_id} is yanked as a whole; refusing to publish a new version "
            "to a yanked entry (unyank it via a reviewed registry PR first)"
        )

    # Early judgement-field sanity (full validation still runs below).
    if args.license is not None and not validate_spdx(args.license):
        raise PublishError(f"invalid --license {args.license!r}: not a recognized SPDX identifier or expression")
    if args.min_crest_version is not None and parse_semver(args.min_crest_version) is None:
        raise PublishError(f"invalid --min-crest-version {args.min_crest_version!r}: not valid SemVer")
    raw_max = getattr(args, "max_crest_version", None)
    if raw_max is not None and str(raw_max).lower() != "null" and parse_semver(str(raw_max)) is None:
        raise PublishError(f"invalid --max-crest-version {raw_max!r}: not valid SemVer (or 'null' to clear)")

    # Repository: explicit > existing entry > git origin > prompt/error.
    repository = None
    if args.repository:
        repository = _canonical_repo(args.repository, "--repository")
    elif existing is not None:
        repository = str(existing.get("repository", ""))
        if normalize_repository(repository) is None:
            raise PublishError(f"existing registry entry has invalid repository {repository!r}; refusing to regenerate")
    if repository is None:
        repository = _derive_repository(package_path)
    if repository is None:
        repository = _canonical_repo(_require("repository", None, "--repository"), "--repository")

    candidate, new_version = _build_candidate(args, package_path, data, manifest, existing, repository)

    try:
        errors = _validate_candidate(args, candidate, new_version, data, registry_dir, schema_path)
    except ImportError as exc:
        raise PublishError(
            f"validator dependency missing ({exc}). Install the pinned validator deps: "
            'pip install "jsonschema==4.26.0" "rfc3339-validator==0.1.4"'
        )
    if errors:
        raise PublishError("validation failed:\n" + "\n".join(errors))

    payload = json.dumps(candidate, indent=2, ensure_ascii=False) + "\n"
    if not args.dry_run:
        _write_atomic(target_path, payload)

    return {
        "candidate": candidate,
        "new_version": new_version,
        "target_path": target_path,
        "is_new": existing is None,
        "dry_run": args.dry_run,
    }


def _print_summary(result):
    candidate = result["candidate"]
    version = result["new_version"]
    action = "new extension" if result["is_new"] else "new version"
    print(f"{'Dry run — ' if result['dry_run'] else ''}registry entry ready ({action}):")
    print(f"  id:               {candidate['id']}")
    print(f"  name:             {candidate['name']}")
    print(f"  publisher:        {candidate['publisher']}")
    print(f"  version:          {version['version']}")
    print(f"  category:         {candidate['category']}")
    print(f"  capabilities:     {', '.join(version['capabilities']) or '(none)'}")
    print(f"  sha256:           {version['sha256']}")
    print(f"  sizeBytes:        {version['sizeBytes']}")
    print(f"  downloadUrl:      {version['downloadUrl']}")
    print(f"  file:             {result['target_path']}")
    print("Validation: passed (package inspected locally; CI will re-verify the Release asset).")
    if result["dry_run"]:
        print("Dry run: file NOT written.")
        return
    print("\nNext steps (nothing was committed or pushed):")
    print(f"  git checkout -b publish/{candidate['id']}-{version['version']}")
    print(f"  git add registry/{candidate['id']}.json")
    print(f'  git commit -m "publish: {candidate["id"]}@{version["version"]}"')
    print(f'  gh pr create --base main --title "publish: {candidate["id"]}@{version["version"]}"')


def build_parser():
    parser = argparse.ArgumentParser(
        description="Generate a registry entry from a local .cpm package (no commit/push).",
        epilog="Example: publish.py ./acme.hello-1.0.0.cpm --license MIT "
               "--category theme --min-crest-version 0.2.0",
    )
    parser.add_argument("package", help="Path to the .cpm package to publish")
    parser.add_argument("--license", default=None, help="SPDX license id/expression (required for new extensions unless prompted)")
    parser.add_argument("--category", choices=sorted(CATEGORIES), default=None, help="extension|theme|language|lsp (required for new extensions)")
    parser.add_argument("--repository", default=None, help="https://github.com/<owner>/<repo>; default: existing entry or git origin")
    parser.add_argument("--publisher", default=None, help="Publisher slug (default: manifest publisher, else repository owner)")
    parser.add_argument("--description", default=None, help="Override description (default: existing entry, else manifest)")
    parser.add_argument("--tags", default=None, help="Comma-separated tags (default: existing entry, else empty)")
    parser.add_argument("--homepage", default=None, help="Homepage URL (new extensions; frozen for existing ones)")
    parser.add_argument("--min-crest-version", default=None, help="Oldest tested Crest version, SemVer (required for new extensions)")
    parser.add_argument("--max-crest-version", default=argparse.SUPPRESS, help="Newest supported Crest version, SemVer, or 'null' to clear an inherited bound (default: inherit latest/null)")
    parser.add_argument("--published-at", default=None, help="Override publishedAt ISO-8601 timestamp (default: now, UTC)")
    parser.add_argument("--registry-dir", default=str(DEFAULT_REGISTRY_DIR), help="Registry directory (default: repo registry/)")
    parser.add_argument("--schema", default=str(DEFAULT_SCHEMA), help="Extension JSON schema path")
    parser.add_argument("--allow-crest-namespace", action="store_true", help="Official extensions only: permit crest.*/crest-ide.* IDs")
    parser.add_argument("--dry-run", action="store_true", help="Validate and print the summary without writing the file")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    args.tags = _parse_tags(args.tags)
    try:
        result = generate(args)
    except PublishError as exc:
        for line in str(exc).splitlines():
            print(f"ERROR: {line}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    except (KeyError, TypeError, ValueError) as exc:
        # Defense in depth: malformed inputs must fail cleanly, never traceback.
        print(f"ERROR: malformed input ({type(exc).__name__}: {exc}); refusing to generate", file=sys.stderr)
        return 1
    _print_summary(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
