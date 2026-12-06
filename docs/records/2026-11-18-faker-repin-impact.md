Status: record

# FAKER-MIGRATE S0: what Faker 40.54.0 changes in the engine

Plan: `docs/plans/2026-11-18-faker-migrate.md`, slice S0 (measurement only, no code change). Base: engine `origin/main` `ad36687a6` (0.27.0). Date: 2026-11-18.

## How it was measured

- Node: the Dell (WSL2, CPython 3.10.20). A scratch copy of the lock-synced dev venv with `faker==40.54.0` installed over 40.23.0. Nothing about the pin or the lock is committed.
- The suites ran from a clean checkout of `origin/main`, not a working tree.
- The lock preview in section 3 came from the S1 tool (`output_lock.py`, PR #695) run under 40.54.0 against the S1 lock captured under 40.23.0. It is the diff S2 will render.
- Times: two of the runs shared the node with other jobs, so the durations are upper bounds.

## 1. Suite results under 40.54.0

| Run | Result |
|---|---|
| Full default suite (`-n 12`) | 48322 passed, 5438 skipped, 11 failed. 1 failure is the Faker version pin (section 2). The other 10 are `tests/sentry/layout/test_import_layers.py`, which fail the same way on clean `origin/main` on this node because no import-linter venv exists here; `lint-imports` itself reports the contract kept. |
| `dp_certified` | 92 skipped. The 40.54.0 environment is not a certified row, so `tests/_dp_cert.py` skips the suite. This is the expected move of the dev/CI row. S2 adds the row and must run this lane with no skips. |
| `golden` | 106 passed, 8 skipped |
| `ml` and `ner` | 100 passed, 76 skipped |
| `determinism_harness` | 3 passed, 8 skipped (16 min). `golden_digests.json` and `certified_pairs.json` are unchanged. |
| `tests/native` | 5387 passed, 1977 skipped, 1 failed: `TestGoldenGateCoverage::test_every_routed_vector_reproduced_and_count_is_locked`. It depends on collection order, so it fails when the directory is split across xdist workers. It passed in the full default run. Not Faker related. |
| Proof manifest and capability matrix sentries | 9 passed (both files unchanged) |
| `tests/parity` | 4577 passed, 1203 skipped, 37 xfailed, 1 failed: `test_phase_f_f0_oracle.py::test_dependency_pins` (section 2). The FR0 refreeze checks and every F0 digest check pass. |
| `scripts/test_flight.py` | 58 invariant checks passed, 6 of 6 fingerprints match the golden |
| CLI suite against this engine | 6622 passed, 1 failed (section 5) |

## 2. Every red test maps to an owner (G-1)

- `tests/parity/test_phase_f_f0_oracle.py::test_dependency_pins` asserts `faker.VERSION == PINNED_FAKER_VERSION`. Owner: the F0 recapture row of plan section 5.6. No F0 digest moved.
- The 10 `test_import_layers.py` tests and the one native ordering test are not caused by Faker.

No other test goes red, so no new row is needed in section 5.6.

## 3. Output lock diff, 40.23.0 to 40.54.0

Names only. Counts are cells (a pair has up to two reflected cells or one adapter cell).

| Kind | Count | Main content |
|---|---|---|
| changed | 1243 cells, 632 pairs, all 107 locales | `uuid1` and `uuid7` (all locales); `currency_symbol` (all), `currency_code` and `currency_name` (90 locales); `bank` (26); `bban` and `iban` (11); `vat_id` (`bg_BG`, `de`, `de_DE`, `en_GB`, `it_IT`); `swift`, `swift8`, `swift11` (`bn_BD`, `es_CO`, `pt_BR`); `ko_KR` and `vi_VN` address family; `pt_BR` `cnpj`, `cpf`, `company_id`, `cellphone_number`; `en_CA` and `pt_BR` `ssn`. Adapter cells: `synthetic_account_number` (11 locales), `vi_VN` address names (5), `pt_BR` `person_phone`. |
| removed | 0 | |
| added | 138 | locales `mk_MK`, `si_LK`, `sr_BA`; the `file_path` keyword argument `allowed_path_traversal_elements` in all 107 locales; new `vi_VN`, `es_MX`, `pt_BR` provider names; `use_alphanumeric` on `pt_BR` `cnpj` and `company_id` |
| newly reproducible, newly unstable, newly calendar-dependent | 0 | |
| no longer calendar-dependent | 214 | `uuid1` and `uuid7` in all 107 locales (they are also in `changed`) |

For the five harness locales: `en_US` changes only in `currency_code`, `currency_name`, `currency_symbol`, `uuid1` and `uuid7`. Name, address, email and phone providers are unchanged in `en_US`. The masking (adapter) surface is unchanged in `en_US`.

## 4. The 5.6 golden rows

| Golden | Under 40.54.0 |
|---|---|
| `output_lock.json` and its reviewed lists | moved (section 3) |
| `golden_digests.json`, `certified_pairs.json` | unchanged |
| `tests/parity/_f0_expected.py` digests | unchanged. Only the `PINNED_FAKER_VERSION` literal moves. The capture tool is broken, see section 6. |
| FR0 refreeze data | unchanged |
| `docs/proof-manifest.json` | unchanged |
| `docs/capability-matrix.md` | unchanged |
| `testflight/golden_fingerprints.json` | unchanged |
| `PROBE_GOLDEN` (`support/_probe.py`) | unchanged (the probe test is green in the default run) |
| `_CERTIFIED_STACKS` dev/CI row | moved (the DP lane skips) |
| `NOTICE` | the `faker==` line moves. The license sentries skip on a drifted venv, so S0 did not exercise them. |
| `tests/snapshots/*`, `tests/native/test_draw_site_providers_golden.py`, fixtures, compat corpus | unchanged (green) |
| CLI goldens | unchanged (section 5) |

## 5. CLI

The full CLI suite (CLI `origin/main` `f1da00f5`) ran against a copy of the CLI venv with 40.54.0 installed: 6622 passed, 25 skipped, 1 xfailed, 1 failed in 43 min. The failure is `tests/e2e/first_user/journey/test_cli_journey.py::test_nothing_is_written_outside_the_temp_root`. It lists files under the node's home directory and caught log files that other jobs on the shared node wrote during the run, so it is not a Faker effect. No CLI golden moved. C1 still has to change the requirement files, the sentry and the docs of plan section 4.5.

## 6. Checks by name

| Check | 40.23.0 | 40.54.0 |
|---|---|---|
| `date_time_between` with start equal to end | returns a datetime | returns a datetime |
| `pyint(min_value=5, max_value=5)` | returns an int | returns an int |
| `pyfloat(min_value=1.0, max_value=1.0)` | `ValueError` | `ValueError` |
| `pyfloat(positive=True, max_value=0)` | `RecursionError` | returns a float |
| `pyfloat(positive=True, max_value=-5)` | `ValueError` | `ValueError` |
| `file_path` keyword names | `absolute category depth extension file_system_rule` | adds `allowed_path_traversal_elements` |
| `bank()` in `cs_CZ` (no bank list) | `AttributeError` | `NotImplementedError` |
| `uuid1` twice from one seed | different | equal |

In the engine, `faker_type: bank` in a bank-less locale escapes `generate_tables` as the provider's own exception with no engine code, on both versions (pinned by AT-B1 in PR #695).

## 7. Wheel diff

31 changed and 21 added files between the two wheels. Added: locales `mk_MK`, `si_LK` (person), `sr_BA` (ssn), `es_CO` (bank, internet), `es_MX` automotive, `pt_BR` bank. Changed: bank data in 11 locales, `ssn` in 7, `currency`, `date_time`, `file`, `lorem`, `misc` (`uuid1`, `uuid7` draw their timestamp from the seeded generator), `python`, `pt_BR` `company` (`company_id` now draws with `random_choices`), `pt_BR` `job` and `phone_number`, `ko_KR` and `vi_VN` address. `providers/person/en_US` is unchanged, which agrees with the plan.

## 8. Where the plan was wrong or incomplete

- Plan section 5.1 says `pyfloat(positive=True, max_value<=0)` raises `ValueError` under 40.54.0 where 40.23.0 returns a value. Observed: `max_value=0` goes from `RecursionError` to returning a float, and a negative `max_value` raises `ValueError` on both versions. The S2 pyfloat cell of AT-B1 and the fragment bullet need the observed behavior.
- `python -m tests.parity._f0_capture`, named as the owner of the F0 digests, fails on `origin/main` under 40.23.0 as well. Fixture `rf` raises `generate_column_forward_reference` at plan compile. S2 cannot regenerate `_f0_expected.py` with it as it stands. Since no F0 digest moves, S2 needs only the `PINNED_FAKER_VERSION` literal, and the tool needs its own fix first.
- The plan says the S2 lock diff may hold `newly unstable`. It holds none. The writer finds 239 cells that already differ between processes at one frozen clock under 40.23.0 (for example `passport_full` and `passport_gender` in about 104 locales, and `nif`, `nie`, `cif`, `nuss` in the Spanish locales). They are hash-seed dependent. S1 records them in `EXPECTED_UNSTABLE` with a follow-up note.

## 9. Addendum S0b: the provider route and the goldens engine #661, #778 and #797 touched

Plan: `docs/plans/2026-11-18-faker-migrate.md` (revision 3.12), slice S0b. Date: 2026-12-02. Base: engine `origin/main` `79b8c9b17`, which holds S1b (#890). No code, test or pin was changed to take these measurements. FAKER-REPRO R1 is not merged (`plan/faker-reproducible` is still `5e56127eb`; `tests/sentry/dependencies/test_faker_repro_audit.py` and `tests/integration/faker_repro/` are absent on `origin/main`), so its two rows of plan 5.6 were not run.

### 9.1 How it was measured

- Node: the Dell (`dell-5820-dev`, WSL2, CPython 3.10.20), through `VMRUN_LINUX=1 ~/bin/vm-run engine <worktree> '<command>'` on a snapshot of a clean worktree at `79b8c9b17`.
- Venv: a copy of the lock-synced vm-run venv, with `uv pip install faker==40.54.0` over 40.23.0. `uv pip freeze` of the two venvs differs only in the `faker` line (and the editable-install path). `uv.lock` and the committed lock file kept their 40.23.0 content. The `pyproject.toml` pin stayed at 40.23.0 in the lane and unit runs. For the one `--write` attempt of section 9.3, the node checkout (not the worktree) had the pin edited to 40.54.0 with `sed`; the writer exited 1 and wrote no file.
- Commands: the wheel and sdist hashes come from `urllib` downloads and the PyPI JSON on the node (`node2.sh` step 0). The lock diff counts come from the driver run `time $P2 /tmp/s0b-driver.py` and a per-surface comparison of the old and new lock JSON (`node2.sh` steps 1 and 2).
- Files: the wheel `faker-40.54.0-py3-none-any.whl` has sha256 `2dd88ee8cb63a9149e19ef48bdd73879bc3854d8ba2d6c1535e902a762e603f7` and the sdist `38fba73e32699a9f1071724d67e5a66a84bf057987cffb27c9d0c979fda3f135`. Both match the PyPI values and the plan. Upload time 2026-11-10T22:05Z.
- Times: the Dell showed load 22 on 26 threads (`ssh dell-wsl uptime`, 22:24 CST), about 9 minutes before the first run step. Load during the timed runs was not sampled; durations are as observed.

### 9.2 Result by golden

| Golden | Command (venv with 40.54.0) | Result | Verdict |
|---|---|---|---|
| `route` cells of `output_lock.json` (21 scalar cells, `en_US`) | lock capture and diff, section 9.3 | 21 of 21 digests equal | unchanged |
| `composite` cells (21 `<composite>.<field>` cells, `en_US`) | same | 21 of 21 equal | unchanged |
| `mask_pool` cells (80 cells, 5 harness locales) | same | 79 equal. `es_ES synthetic_account_number` differs | moved (1 cell) |
| `adapter` cells | same | 17 cells differ, all outside `en_US`: `synthetic_account_number` in `da_DK`, `en_IE`, `es`, `es_CO`, `es_ES`, `fa_IR`, `nl_BE`, `no_NO`, `pt_BR`, `ru_RU`, `uk_UA`; `pt_BR person_phone`; the five `vi_VN` address providers (`address_city`, `address_full`, `address_state`, `address_street`, `address_zip`). 63 cells are added, for the 3 new locales | moved |
| `tests/fixtures/gen_providers/composite-digests.json` | `$PY -m pytest tests/unit/generation/kinds/test_provider.py tests/unit/generation/kinds/test_provider_group.py -q -p no:cacheprovider` | 117 passed in 271.39s, exit 0 | unchanged |
| `tests/fixtures/gen_providers/scalar-digests.json` | same run | same run | unchanged |
| `docs/proof-manifest.json` | `$PY -m pytest tests/sentry/test_proof_manifest.py tests/sentry/test_capability_matrix.py -q -p no:cacheprovider` (12 passed in 84.93s, exit 0), then `scripts/gen_proof_manifest.py` and `git diff --stat` | no diff | unchanged |
| `docs/capability-matrix.md` | same sentry run, then `scripts/gen_capability_matrix.py` and `git diff --stat` | no diff | unchanged |
| `testflight/golden_fingerprints.json` | `$PY scripts/test_flight.py` | 61 invariant checks passed, 0 failed, `FINGERPRINTS: 6/6 match golden`, exit 0, `git diff --stat -- testflight` empty | unchanged |
| `test_faker_output_lock_providers.py` (`COMMITTED`, `COMPOSITE_COMMITTED`) | `git ls-tree -r origin/main -- tests/sentry/dependencies/test_faker_output_lock_providers.py` | no entry, retired by S1b | n/a |

All commands ran on the Dell on the snapshot of `79b8c9b17`. The `$PY` of the unit and sentry runs was the 40.54.0 venv.

### 9.3 The lock under 40.54.0

The writer `python scripts/faker-determinism/output_lock.py --write` cannot produce a lock under 40.54.0 on this base, so the plan's step 4 of the S2 build sheet stops at the first run. Facts:

- `output_lock.py --worker --clock 2026-10-16T12:00:00Z --locales en_US` exits 1 under 40.54.0 and exits 0 under 40.23.0 (107451 bytes of JSON) in the same environment. The 40.54.0 traceback ends in `argument_grid.py:250`: `OutputLockError: parameter 'allowed_path_traversal_elements' has no entry in PARAMETER_KIND_BY_NAME`. 40.54.0 adds this keyword argument to `file_path` (`allowed_path_traversal_elements: Optional[Sequence[str]] = None`), and its default is `None`, so the grid classifier fails closed by design (plan 4.1).
- The S2 build sheet (plan 12.1) lists no edit to `scripts/faker-determinism/argument_grid.py`. S2 needs one reviewed `PARAMETER_KIND_BY_NAME` entry before step 4 can run.
- The lock lane `$PY -m pytest tests/sentry/dependencies -m faker_output_lock --tb=line -q -p no:cacheprovider` under 40.54.0, with the 40.23.0 pin in `pyproject.toml`, gave `4 failed, 136 deselected, 28 errors in 50.53s`, exit 1. The captured output kept the last 60 lines: 13 failure traces, every one `OutputLockError: an output-lock worker failed or timed out`, raised at `output_lock.py:452`. Those 13 show no digest comparison failure. The other failures were not captured in full. The failing worker of the first bullet is the one known cause. In plan 5.6 terms these tests belong to the output-lock row, which S2 regenerates.

To measure the rest, a scratch driver (not committed) imported `output_lock`, set `PARAMETER_KIND_BY_NAME["allowed_path_traversal_elements"] = "seq"` in the writer process and in the nine workers (through the worker `--stub` hook), and ran the tool's own `derive_grid`, `capture`, `diff_locales`, `diff_grid` and `render_diff` with the lock file untouched. Run time: `capture` 128s, whole driver 2m18s, exit 0. The kind `seq` is a stand-in chosen for the measurement, so the `argumented` rows for `file_path` are provisional. The route, composite, mask_pool and adapter results do not depend on it.

Counts from that diff, against the committed lock (107 locales, `faker_version` 40.23.0, `lock_version` 3):

| Kind | Count | Main content |
|---|---|---|
| changed | 2054, of which 411 are argument-grid rows | `uuid1`, `uuid7` (all 107 locales); `currency_code`, `currency_name`, `currency_symbol`; `bank`, `bban`, `iban`, `swift`, `swift8`, `swift11`, `vat_id`, `cnpj`, `cpf`, `company_id`, `ssn`; `file_path`; `date_time_between` with equal bounds (107 locales); the adapter and `mask_pool` cells listed in section 9.2 |
| removed | 0 | |
| added | 256, of which 6 are grid rows | locales `mk_MK`, `si_LK`, `sr_BA` (110 locales in all); the `allowed_path_traversal_elements` keyword of `file_path` (a keyword entry and an argument case for each of the 107 existing locales; 215 added `file_path` lines in all: 107 keyword entries, 107 argument cases and 1 grid row); `use_alphanumeric` on `cnpj` and `company_id`; `license_plate_by_state` `state_abbr`; new `vi_VN`, `es_MX` and `pt_BR` provider names |
| newly reproducible, newly unstable, newly calendar-dependent | 0 | |
| no longer calendar-dependent | 428 | `uuid1` and `uuid7`, reflected and argumented, in all 107 locales |

- `en_US`: reflected `currency_code`, `currency_name`, `currency_symbol`, `uuid1`, `uuid7` and three argumented cells (`date_time_between` with equal bounds, `uuid1.cast_to_set`, `uuid7.cast_to_set`) change. No `en_US` adapter, route, composite or mask_pool cell changes.
- The `ROUTE_LOCALES` route and composite cells exist in `en_US` only, because every Faker-backed registry row admits `en_US` only today. No route or composite cell is `raises:` or `unstable` in the new capture. `en_GB address_state` and `fr_FR address_state` in `mask_pool` read `raises:` in both captures and are unchanged.
- The 17 moved adapter cells sit in locales the provider route does not admit today. They matter to S3, which widens the scalar route set.
- These counts come from the current tool and lock version 3. They are not comparable cell for cell with section 3, which used the S1 tool.

### 9.4 Plan rows S0b was asked to decide

- Plan 5.6 row `composite-digests.json`: unchanged, as expected. Plan 5.6 row `scalar-digests.json`: unchanged, as expected.
- Plan 5.6 row `testflight/golden_fingerprints.json`, `docs/proof-manifest.json`, `docs/capability-matrix.md` after #661: all three unchanged under 40.54.0.
- S2 build sheet step 7: no #661 or #778 golden outside `output_lock.json` needs a rewrite.
- S2 build sheet step 4: needs the `argument_grid.py` entry of section 9.3 first.

Owner sign-off (Q12b): approved. Answered 2026-12-02T14:18:04Z; source: decision id 9262da90044786d8 (`OWNER-QUESTIONS.md`, section FAKER-MIGRATE--Q12b).
