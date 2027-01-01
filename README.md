# Crest Extensions Registry

The zero-cost, GitHub-native marketplace index for [Crest IDE](https://github.com/Crest-IDE/Crest-IDE) extensions.

**Marketplace:** <https://crest-ide.github.io/Extensions-Registry/>
**Registry index:** <https://crest-ide.github.io/Extensions-Registry/registry.json>

## How it works

There is no backend, database, paid hosting, or marketplace API. Everything is static files in git plus GitHub Actions and GitHub Pages:

1. Extension developers host their `.cpm` packages on **their own GitHub Releases**.
2. This repository stores one reviewed metadata file per extension: `registry/<extension-id>.json`
   (download URL, SHA-256, capabilities, compatibility, …).
3. Pull requests are validated by CI (schema, integrity, package inspection — see `scripts/validate.py`).
4. Merging an approved PR to `main` runs `scripts/build_registry.py`, which generates
   `dist/registry.json` + per-extension detail JSON, and GitHub Pages publishes the site + index automatically.
5. Browsers and (in a future app update — not part of this repo) Crest IDE read that static index over HTTPS
   and download packages directly from the developer's Release.

```
Developer GitHub Release (.cpm) ──► PR adds registry/<id>.json ──► CI validates ──► merge ──► Pages publishes
                                                                                                          │
                                                              Crest IDE / browser ◄── registry.json + site ┘
```

## Submissions

Want to list an extension? See [CONTRIBUTING.md](CONTRIBUTING.md). Short version:

1. Publish your `.cpm` on a GitHub Release (tag strictly `v<version>`).
2. Compute its SHA-256.
3. Add `registry/<extension-id>.json` (start from `examples/sample-extension.json`).
4. Open a PR. CI validates metadata + package integrity; a maintainer reviews capabilities.
5. An approved merge publishes automatically.

Listed extensions are **community-provided**. Listing is not a security audit or
official endorsement — review the requested capabilities (especially `terminal:exec`,
`network`, and `workspace:write`) before installing anything.

## Repository layout

| Path | Purpose |
|---|---|
| `registry/<id>.json` | One reviewed metadata file per extension (CC0-1.0) |
| `schemas/extension.schema.json` | JSON Schema (draft 2020-12) for registry entries |
| `scripts/validate.py` | CI validator: schema, SemVer, URLs, immutability, safe package inspection |
| `scripts/build_registry.py` | Generates `dist/` (site + `registry.json` + `extensions/<id>.json`) |
| `scripts/test_validate.py` | Unit tests with synthetic fixtures only |
| `site/` | Static marketplace website (vanilla HTML/CSS/JS, no trackers) |
| `site/assets/nav.js`, `site/assets/nav.css` | Vendored shared Crest navigation v1.0.0 (canonical source: `Crest-IDE/Crest-IDE.github.io/shared/`; refresh via `scripts/sync-shared-nav.sh`, then rebuild) |
| `.github/workflows/validate.yml` | PR/push validation with trusted base-branch code |
| `.github/workflows/pages.yml` | Builds and deploys GitHub Pages on merge to `main` |
| `examples/sample-extension.json` | Submission template (replace every placeholder) |

## Licensing

- Code and tooling in this repository: **MIT** (`LICENSE`).
- Registry metadata (`registry/*.json`, generated index): **CC0-1.0** (`LICENSE-METADATA`).
- Extension packages stay under their authors' own licenses, declared per entry.

## Limitations (v1)

- `minCrestVersion` / `maxCrestVersion` are advisory metadata; the current Crest app
  does not yet fetch this registry or enforce them (installing from local `.cpm` files only).
- The generated index is not digitally signed yet (integrity comes from HTTPS + the
  pinned per-version SHA-256 checked by CI).
- The registry launches empty; extensions appear as reviewed PRs merge.

## Security

See [SECURITY.md](SECURITY.md) for responsible reporting and the maintainer takedown process.
