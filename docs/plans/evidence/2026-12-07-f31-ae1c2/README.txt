Evidence for docs/plans/2026-12-07-f31-ae1c2.md. All runs: 2026-12-07, engine origin/main
3bfb99135, on the Dell test node through vm-run. Nothing was run on the devbox and no test ran.

check-main-3bfb99135.txt
  `$PY scripts/dev/codemods/safe_text_const.py check src/decoy_engine`. Exit 1 (convert rows
  exist). Rows hold a path, a line, a class name and a reason word.

measure.py, measure-3bfb99135.txt
  `$PY docs/plans/evidence/2026-12-07-f31-ae1c2/measure.py`. Read only. Loads the codemod by
  path, walks the same sites and adds: where the literal sits, the constructor that marks the
  class, the reason family of the class (read from the running engine), the classes with a
  pickle hook, and the ConfigRuleError sites.

dry_run.sh, dry-run-3bfb99135.txt
  `PY=$PY bash docs/plans/evidence/2026-12-07-f31-ae1c2/dry_run.sh`. Copies src/ to a temp
  folder, runs `apply`, then `ruff check --select I --fix` and `ruff format`, and reports the
  diff size, the line counts and the lint result. The checkout is not changed. Exit 1 is the one
  lint error it reports.

stack-head.txt
  The same check on a temp copy of src/ with the source change of origin/feat/f31-ae1b3
  (07139cfc4, `git diff origin/main...origin/feat/f31-ae1b3 -- src`, 5 files) applied by `patch`.
  This is the tree AE1c2 starts from.

Handler count (plan section 4, F7): `grep -rn "except <Class>" src/decoy_engine` for the seven
converted classes other than DecoyError and ConfigError gives 20 handlers. A grep, not a walk.
