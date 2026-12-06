### Changed (One more certified CLI runtime row for the repinned advisory fixes, 24zc E1, 2026-12-06)

The DP certified rows gain one CLI runtime row for engine 0.28.11 with decoy-cli 0.1.0. It covers
the CLI pin file that moves certifi, cryptography, pyasn1 and urllib3 past their advisories. No row
is removed, so snapshots recorded on earlier rows still compile. The distribution-integrity guide
now counts 70 third-party pins in the CLI runtime profile.
