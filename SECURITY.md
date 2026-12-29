# Security policy

## Reporting a vulnerability

Please report vulnerabilities privately via GitHub Security Advisories
(repository **Security** tab → **Report a vulnerability**) or by contacting the
`Crest-IDE` organization privately. Do not open a public issue for an
unpatched problem in this registry's tooling or in a listed extension.

Include: affected extension ID/version (if any), reproduction steps, and impact.
Maintainers aim to acknowledge reports within a few days.

## What listing does and does not mean

A listed extension is community-provided. CI verifies metadata consistency and
package integrity (SHA-256, ZIP safety, manifest match) — it does **not** audit
extension code for malicious behaviour, and listing is **not** an endorsement.
An extension that declares powerful capabilities (`terminal:exec`, `network`,
`workspace:write`) can do serious damage if installed. Review source code and
capabilities before installing; when in doubt, don't install.

## Takedown process

1. **Yank first.** A maintainer flips `yanked: true` on the affected version (or
   the whole extension) in a reviewed PR. The entry disappears from the public
   index immediately on merge, and the `yanked` list records it.
2. **Investigate.** Check the source repository and release history for the
   affected versions.
3. **Remove only when necessary** (for example confirmed malware, or a legal
   obligation). Removal is a manual maintainer PR deleting the registry file,
   validated with `--allow-extension-removal` — enabled either by the
   maintainer-applied `extension-removal` label on the PR or by the
   `workflow_dispatch` input `allow_extension_removal` — after the yank is
   published, so the deletion is a deliberate, reviewed act, never a silent
   edit. There is intentionally no IssueOps delete: IssueOps can only yank
   (see CONTRIBUTING.md, "Yanking and removing an extension").

Extension authors who need an urgent yank should open a `[yank]` issue
(IssueOps template) or a PR flipping `yanked`, and contact maintainers via
the channels above.
