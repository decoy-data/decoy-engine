### Removed (local tooling files leave the source tree, RELEASE-HYGIENE, 2026-12-25)

The repository no longer tracks editor and assistant instruction files, their settings, handoff
notes or two internal note files at the root. `.gitignore` now refuses the paths listed under
`paths.deny` in `ci/hygiene.toml`. The engineering rules from the instruction file are in
`CONTRIBUTING.md` under "Engineering rules". No code or package behavior changes.
