### Fixed (the release tool can certify the CLI bundle for DP fits, DP-BUNDLE-ROW, 2026-12-26)

`scripts/release/stamp_release.py` refused to add the first certified row for the Python 3.12.16
release bundle. It also computed that row without the native companion and the NER model, which the
bundle installs beside its lock, so the row could not match a real bundle. It now adds the first row
and covers both packages. The new required option `--cli-inputs` names the CLI's
`release_inputs.toml`, which pins them. This entry adds no certified row, and the check that refuses
an uncertified install is unchanged.
