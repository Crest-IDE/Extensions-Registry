# Contributing extensions

Thank you for building for Crest IDE. This document is the complete submission workflow.
Listed extensions are **community-provided**: listing is not a security audit or official
endorsement, and maintainers may reject or yank any entry.

## Before you submit

- Your extension source and releases must be public on GitHub.
- Your `.cpm` must contain a valid `extension.json` manifest (flat, or under `extension/`),
  exactly as Crest itself parses it: `schemaVersion: 1`, a SemVer `version`, an `id`
  matching `^[A-Za-z0-9._-]+$`, and only the eight supported capabilities:
  `workspace:read`, `workspace:write`, `commands`, `editor:read`, `editor:edit`,
  `editor:decorations`, `terminal:exec`, `network`.
- The `crest.*` ID namespace is reserved for official Crest extensions. Community
  submissions must use your own publisher prefix (for example `yourname.my-extension`).
- Packages must be **100 MB or smaller**.
- Icons cannot be remote URLs in v1 — omit any `iconUrl`; the manifest's internal
  `icon` path is separate and stays inside your `.cpm`.

## Submission workflow

1. **Publish the `.cpm` on your own GitHub Release.** Use a release tag of exactly
   `v<version>` (for example `v1.2.0` for version `1.2.0`), with the `.cpm` attached
   as a release asset. Do not reuse or move a published release tag afterwards —
   published versions are immutable in this registry (see below).
2. **Calculate the SHA-256** of the file you uploaded:
   `sha256sum your-extension-1.2.0.cpm` (Linux/macOS) or
   `Get-FileHash your-extension-1.2.0.cpm -Algorithm SHA256` (PowerShell).
   Note the exact byte size too.
3. **Add a registry entry.** Copy `examples/sample-extension.json` to
   `registry/<your-extension-id>.json` and replace every placeholder:
   - `id` must equal the filename stem and the `extension.json` id inside the `.cpm`;
     `name`, manifest `schemaVersion`, and `capabilities` must match the package exactly.
   - `downloadUrl` must be
     `https://github.com/<owner>/<repo>/releases/download/v<version>/<file>.cpm`
     where `<owner>/<repo>` is your declared `repository`.
   - `license` must be a valid SPDX identifier (for example `MIT`, `Apache-2.0`,
     `GPL-3.0-only`, or an expression such as `(MIT OR Apache-2.0)`), and it must be
     the license of your extension — not this registry's.
   - `minCrestVersion` is the oldest Crest version you tested on (advisory metadata;
     the current app does not enforce it yet). `maxCrestVersion` is optional (`null`
     means no upper bound).
   - `category` is one of `extension`, `theme`, `language`, `lsp`.
4. **Open a pull request** changing only that one file (plus, if needed, docs).
   Complete the PR template honestly — especially capability justifications.
   PRs that touch `scripts/`, `schemas/`, `.github/`, or `site/` are rejected by CI;
   infrastructure changes are separate maintainer PRs.
5. **CI validates** metadata and package integrity: schema + SemVer + URL format,
   filename/ID match, SHA-256 and size verification, ZIP safety (no traversal,
   symlinks, encryption, bombs), and manifest-vs-registry consistency.
   Extension code is never executed by CI.
6. **A maintainer reviews** the extension and its capabilities. Powerful capabilities
   (`terminal:exec`, `network`, `workspace:write`) need a clear justification and
   may be rejected if broader than necessary. One maintainer approval is required.
7. **Merging publishes automatically.** The next Pages build serves your entry.

## Updating an extension

Open a PR that **appends** a new `versions[]` entry (highest SemVer first; the file
stays sorted descending). You may also flip `yanked` on an existing version or on
the whole extension. You may **not**:

- edit a published version's `version`, `downloadUrl`, `sha256`, `sizeBytes`,
  `publishedAt`, `manifestSchemaVersion`, `capabilities`, compatibility range, or
  `changelogUrl` — CI rejects this;
- remove a published version or delete the extension file — yank instead;
- publish a version lower than one already listed (no downgrades).

If a release asset was uploaded incorrectly, yank that version, publish a corrected
release under a new version/tag, and append it.

## Exceptional metadata changes (maintainers only)

An existing entry's identity fields — `name`, `publisher`, `license`, `repository`,
and `homepage` — are frozen once published, so a routine PR cannot silently rebrand
an extension or redirect its homepage. Changing them requires this deliberate process:

1. The maintainer verifies the requested change independently (for `name`: it must
   match the `extension.json` inside the latest published `.cpm`; for `repository`:
   the new repository must actually host every listed release).
2. The maintainer applies the **`trusted-infra`** label to the PR (this is the only
   maintainer-controlled input that enables validation with
   `--allow-metadata-change`; a plain PR, and any fork PR, never enables it). The
   label must only be applied after step 1, and CODEOWNERS approval is still required.
3. The PR diff is reviewed like any other change; merging publishes the new metadata.

There is no self-service path for authors: if you need an identity change, ask a
maintainer to run this process with you — or yank the old entry and submit a new
entry under a new extension ID.

## Repository protection (required maintainer setup)

CODEOWNERS and CI only *request* review — they enforce nothing until these GitHub
settings are enabled by a repository admin. **Do not merge community PRs until this
setup is complete:**

1. Create a maintainers team for this repository (org Settings → Teams), and point
   `.github/CODEOWNERS` at it instead of `@Crest-IDE/owners`.
2. Settings → Branches → add a ruleset (or branch protection rule) for `main`:
   - Require a pull request before merging (no direct pushes); dismiss stale approvals on new pushes.
   - Require review from Code Owners, with at least 1 approval.
   - Require status checks to pass (the `validate` workflow) and require branches to be up to date.
   - Block force pushes and deletions.
3. Settings → Pages → Source: **GitHub Actions** (deployment itself is push-to-`main` only).
4. Repository settings: description/topics/homepage, and enable private vulnerability reporting (see SECURITY.md).

## Local checks

```
python3 -m pip install "jsonschema==4.26.0" "rfc3339-validator==0.1.4"
python3 scripts/test_validate.py
python3 scripts/validate.py --check-packages none
python3 scripts/build_registry.py            # writes dist/ (git-ignored)
```

`--check-packages none` validates everything except downloading packages.
The default (`changed`) also downloads and inspects *new* versions only.

## Yanking and removing an extension

Yanking and removal are deliberately different operations:

- **Yank (hide, reversible in git history):** sets `yanked: true` on one version or
  the whole extension. The entry disappears from the public index on merge; the
  registry file stays. Two paths:
  - **IssueOps:** open a `[yank]` issue from the "Crest Extension Yank Request"
    template (sentinel payload with `id`, optional `version`, optional `reason`;
    `version: null` yanks the whole extension). The bot validates it and comments
    VALID + canonical hash. A maintainer verifies ownership/reason, then dispatches
    the **Yank Submission PR** workflow with the issue number + canonical hash.
    The generated PR flips only `yanked`, carries `Fixes #<issue>` (auto-close on
    merge), and still needs maintainer review + merge.
  - **Manual PR:** flip `yanked` in `registry/<id>.json` (whole extension or one
    version) and open a PR. CI allows yank flips on published entries; maintainer
    review + merge publishes the yank.
- **Remove (delete the registry file):** irreversible and rare (e.g. confirmed
  malware or legal obligation, per [SECURITY.md](SECURITY.md)). Removal is
  **manual-PR only** — there is intentionally no IssueOps delete. Order matters:
  yank first and let it publish, investigate, then open a maintainer PR deleting
  `registry/<id>.json` and apply the **`extension-removal`** label (maintainer-only)
  so validation runs with `--allow-extension-removal`. Without that label CI
  rejects the deletion; the label is the deliberate act, never a silent edit.
