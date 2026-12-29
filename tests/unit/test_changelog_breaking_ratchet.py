"""CHANGELOG ratchet: a consumer-visible break is in its release's Breaking list.

Two named limits:

1. In a release that has a "### Breaking for consumers" list, every entry outside that list
   that says something now fails, is refused or rejected, or raises must be triaged in
   `TRIAGED` by its opening words, with the reason it is not a separate break (normally: the
   Breaking bullet that already covers it). An untriaged entry fails, and so does a stale key.
2. A release section, once a newer release sits above it, is frozen at the digest in
   `tests/fixtures/changelog_released_sections.json`. A post-release change filed under an old
   heading (0.18.0 shipped three breaks filed under `[0.9.0]` this way) changes the digest; a
   genuine correction to an old entry updates the pin in the same diff, so it is reviewed.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from scripts.release.stamp_release import release_sections as _releases
from scripts.release.stamp_release import section_digest as _digest

ROOT = Path(__file__).resolve().parents[2]
CHANGELOG = ROOT / "CHANGELOG.md"
PINS = ROOT / "tests" / "fixtures" / "changelog_released_sections.json"

_SUBSECTION = re.compile(r"^### (.+)$", re.M)
_BREAKING = "Breaking for consumers"
_BREAK_WORDS = re.compile(r"now fails?|\brefus(?:e|es|ed)\b|\braises?\b|\brejected\b", re.I)
_KEY_CHARS = 60

# (release, the entry's first 60 normalized characters) -> why it is not a separate break.
TRIAGED: dict[tuple[str, str], str] = {
    ("0.28.25", "- `decoy validate` refuses a `composite_custom` bundle that "): (
        "validate now says in advance what a run could not draw before; no config that ran is refused"
    ),
    ("0.28.25", "- `decoy validate` refuses a `nested` column in the single f"): (
        "validate now says in advance what a run could not draw before; no config that ran is refused"
    ),
    ("0.28.25", '- `column_types={"zip": str, "day": date}` declares the type'): (
        "a new option; its refusal applies only to a call that uses it"
    ),
    ("0.28.25", "- A relationship whose two key columns can never hold an equ"): (
        "the Breaking bullet on a relationship between key types that never match covers it"
    ),
    ("0.28.25", "- `decoy validate` refuses it when it can see both types, al"): (
        "the Breaking bullet on a relationship between key types that never match covers it"
    ),
    ("0.28.25", "- A column of unknown type or with only empty cells is not r"): (
        "the Breaking bullet on a relationship between key types that never match covers it"
    ),
    ("0.28.25", "- A result above the `int64` range is `uint64`. A result tha"): (
        "the Breaking bullet on whole-number calculations in `derive` and `filter` covers it"
    ),
    ("0.28.25", "- A column of whole numbers to a negative power (`v ** -1`) "): (
        "the Breaking bullet on whole-number calculations in `derive` and `filter` covers it"
    ),
    ("0.28.25", "- `//` and `%` by zero are refused with the same codes. `//`"): (
        "the Breaking bullet on whole-number calculations in `derive` and `filter` covers it"
    ),
    ("0.28.25", "- `code == '007'` on a declared number is refused. Remove th"): (
        "the Breaking bullet on declared types in transforms covers it"
    ),
    ("0.28.25", "- `age != 'n/a'` is refused. Declare `n/a` in `sentinel_to_n"): (
        "the Breaking bullet on declared types in transforms covers it"
    ),
    ("0.28.25", "- `'x' + code` is refused. Join a text copy of the column. A"): (
        "the Breaking bullet on declared types in transforms covers it"
    ),
    ("0.28.25", "- A comparison of the column with a text column is refused. "): (
        "the Breaking bullet on declared types in transforms covers it"
    ),
    ("0.28.25", "- A decimal column compares with the number as it is written"): (
        "a comparison that found nothing finds its rows now; the ten-digit exponent refusal is the one of the entry on huge exponents, which stopped Python before"
    ),
    ("0.28.25", "- A text column beside a column of another type is refused i"): (
        "the Breaking bullet on a `filter` or `derive` that compares a column with a literal of another type covers it"
    ),
    ("0.28.25", "The column must be stored as an integer or as a decimal with"): (
        "a new option; its refusal applies only to a call that uses it"
    ),
    ("0.28.25", "- The rules are the same for local, compressed and cloud fil"): (
        "the Breaking bullet on a CSV record with an extra field covers it"
    ),
    ("0.28.25", "- A `derive` follows the type rule of a `filter`. A comparis"): (
        "the Breaking bullet on a `filter` or `derive` that compares a column with a literal of another type covers it"
    ),
    ("0.28.25", "- `None` or a column in a list, a text that is no day beside"): (
        "the Breaking bullet on a `filter` or `derive` that compares a column with a literal of another type covers it"
    ),
    ("0.28.25", "- A calculation is judged by the type of its result, in a `f"): (
        "the Breaking bullet on a `filter` or `derive` that compares a column with a literal of another type covers it"
    ),
    ("0.28.25", "- A `filter` that compares a text column with a number (`age"): (
        "the Breaking bullet on a `filter` or `derive` that compares a column with a literal of another type covers it"
    ),
    ("0.28.25", "- A type that only the values show is refused with `runtime/"): (
        "the Breaking bullet on a `filter` or `derive` that compares a column with a literal of another type covers it"
    ),
    ("0.28.25", "- A `filter` or `derive` that calculates with a text column "): (
        "the Breaking bullet on a `filter` or `derive` that compares a column with a literal of another type covers it"
    ),
    ("0.28.25", "- A `filter` compares a timestamp column as a `when:` does: "): (
        "the Breaking bullet on a `filter` or `derive` that compares a column with a literal of another type covers it"
    ),
    ("0.28.25", "- A list in a `filter` takes text, numbers, `True` and `Fals"): (
        "the Breaking bullet on a `filter` or `derive` that compares a column with a literal of another type covers it"
    ),
    ("0.28.25", "- Every other pair of types is refused. When the schema is k"): (
        "the Breaking bullet on a `when:` with a value of another type covers it"
    ),
    ("0.28.25", "- `now`, `today`, a time with no day (`10:00`) and a time wi"): (
        "the Breaking bullet on a `when:` with a value of another type covers it"
    ),
    ("0.28.25", "- An empty text (`seen == ''`) on a timestamp column is refu"): (
        "the Breaking bullet on a `when:` with a value of another type covers it"
    ),
    ("0.28.25", "A `faker` or composite value differs from its row's source i"): (
        "the Breaking bullet on a `faker` or composite value that differs from its source covers it"
    ),
    ("0.28.25", "A foreign key child column holds the masked values of its pa"): (
        "the Breaking bullet on a foreign key child column of a masked parent key covers it"
    ),
    ("0.28.25", "- To fix it, write `strategy: from_parent` on the child, or "): (
        "the Breaking bullet on a foreign key child column of a masked parent key covers it"
    ),
    ("0.28.25", "- `passthrough` under a masked parent key is refused. It sta"): (
        "the Breaking bullet on a foreign key child column of a masked parent key covers it"
    ),
    ("0.28.25", "The message names the strategy, the option and the valid val"): (
        "the Breaking bullet on option values that would write wrong data covers it"
    ),
    ("0.28.25", "- A `when:` that compares a text column with a number (`code"): (
        "the Breaking bullet on a `when:` with a value of another type covers it"
    ),
    ("0.28.25", "`distribution_snapshot_document` takes the optional `detecti"): (
        "a new optional parameter; no call that omits it changes"
    ),
    ("0.28.24", "A `truncate` rule runs on a column of whole numbers with emp"): (
        "the column was refused before and runs now; the Breaking bullet on error types covers the chunked entry"
    ),
    ("0.28.24", "`scripts/release/stamp_release.py` refused to add the first "): (
        "a fix of the release tool; the installed package does not hold it"
    ),
    ("0.28.24", "A text cell that cannot be encoded (a lone surrogate) under "): (
        "the Breaking bullet on error types covers it"
    ),
    ("0.28.24", "`date_shift` `group_by` is now described in `docs/strategies"): (
        "the refusal of a missing column is older, only its text changed; the Breaking bullet on `group_by` covers the blank group values"
    ),
    ("0.28.24", "`unmask_pipeline` fills in the same default namespaces the m"): (
        "the Breaking bullet on `unmask_pipeline` names the `PipelineConfigError`"
    ),
    ("0.28.24", "To compare or join old and new masked dates, mask the source"): (
        "the Breaking bullets on day bounds and `date_format` cover it"
    ),
    ("0.28.24", "Each mask strategy and each `nested` child takes only the op"): (
        "the Breaking bullet on unknown options covers it"
    ),
    ("0.28.24", "The `date_format` of a `date_shift` column (and of a `date_s"): (
        "the Breaking bullet on `date_format` covers it"
    ),
    ("0.28.24", "The `date_format` of a `bucket_perturb` column is fine enoug"): (
        "the Breaking bullet on `date_format` covers it"
    ),
    ("0.28.24", "Both strategies refuse a week form the parser refuses: `%U` "): (
        "the Breaking bullet on `date_format` covers it"
    ),
    ("0.28.24", "A config passed as a mapping holds lists (`list` or a subcla"): (
        "the Breaking bullet on config lists covers it"
    ),
    ("0.28.24", "`min_days`, `max_days` and `jitter_days` of `date_shift`, `m"): (
        "the Breaking bullet on day bounds covers it"
    ),
    ("0.28.24", "`provider_config.columns` of a `joint_mask` column is a list"): (
        "the Breaking bullet on `joint_mask` covers it"
    ),
    ("0.28.24", "A relationship child key column takes the value of its paren"): (
        "the Breaking bullet on relationship child keys covers it"
    ),
    ("0.28.24", "A `remap` or `fail` relationship below a `preserve` or `warn"): (
        "the Breaking bullet on relationship child keys covers it"
    ),
    ("0.28.24", "A relationship that reads a masked member of a composite chi"): (
        "the Breaking bullet on relationship child keys covers it"
    ),
    ("0.28.24", "The full-frame and sequential routes refuse a job where two "): (
        "the Breaking bullet on relationship child keys names the route refusals"
    ),
    ("0.28.24", "`decoy validate` and `decoy run` refuse a `text_redact` colu"): (
        "the Breaking bullet on `text_redact`, `text_mask` and `nested` options covers it"
    ),
    ("0.28.23", "The `route` block of a `decoy-run-result/v1` document now sa"): (
        "the Breaking bullets on `RouteView` and on the new `route` keys cover it"
    ),
    ("0.28.23", "Without `names_later` the pointer rule is as before: a point"): (
        "the refusals are the ones 0.28.22 already gave; `names_later` is new and optional"
    ),
    ("0.28.22", "A failure while one of these streams is read now keeps its t"): (
        "the Breaking bullet on key stream failures covers it"
    ),
    ("0.28.22", "The test registries write a dated decision as `decided DATE`"): (
        "the refusal is a repository test's, on the wording of the test registries; no public call changes"
    ),
    ("0.28.22", "The pinned release public key in `.github/release-keys/` is "): (
        "the refusal is the native release script's, a maintainer step; no public call changes"
    ),
    ("0.28.22", "The repository no longer tracks editor and assistant instruc"): (
        "the refusal is .gitignore's, on files added to the source tree; no public call changes"
    ),
    ("0.28.21", "A CSV object read from S3 or GCS and a CSV read through the "): (
        "the Breaking bullets on a CSV object read from S3 or GCS and on iter_csv_chunks cover the NUL and lone CR refusals"
    ),
    ("0.28.21", "A CSV source with `has_header: true` now refuses a NUL byte "): (
        "the Breaking bullet on a local CSV read with a header covers the NUL and lone CR refusals"
    ),
    ("0.28.20", "A `composite_custom` slot with fewer than two values, or two"): (
        "the Breaking bullet on the own-value refusals covers it: the same own_value_no_alternative and own_value_forced_swap refusals, now raised for a composite_custom slot"
    ),
    ("0.28.20", "The six rollout switches are set only through `tuning=RunTun"): (
        "the Breaking bullet on the six removed run_pipeline keywords covers the TypeError"
    ),
    ("0.28.20", "The pool byte budgets now count each masking pool's own-valu"): (
        "the Breaking bullet on the masking pool byte budgets covers pool_exceeds_cache_budget and out_of_core_faker_pool_budget_exceeded"
    ),
    ("0.28.20", "`composite_city_state_zip` and `composite_address` take `pro"): (
        "the Breaking bullet on keep covers it, including a stray free-form keep that 0.28.19 ignored and composite_keep_invalid can now refuse"
    ),
    ("0.28.20", "In framed masking with `composite_address` and `composite_ci"): (
        "the Breaking bullet on generate_bundle with frames covers the member_sources refusal, and the Breaking bullet on masked output changing once covers the address change"
    ),
    ("0.28.20", "#### Changed (a composite column its group does not write is"): (
        "the Breaking bullet on a composite column its group does not write covers runtime/composite_output_column_missing"
    ),
    ("0.28.20", "A column whose provider is a composite under the registry of"): (
        "the Breaking bullet on a composite column its group does not write covers it"
    ),
    ("0.28.20", "A field with no declaration is refused with the new reason c"): (
        "the Breaking bullet on parent_window_respected covers runtime/validator_date_binding_undeclared"
    ),
    ("0.28.20", "`RunTuning.from_json` builds a `RunTuning` from a decoded JS"): (
        "a new constructor; its refusals apply only to the new call, and the Breaking bullet on the six removed run_pipeline keywords covers the isolated worker"
    ),
    ("0.28.20", "`run_pipeline_isolated` could not pass a `RunTuning` to its "): (
        "a relaxation: tuning= now works through run_pipeline_isolated; the refusal of a dict, an unknown field and a non-boolean value applies only to the new tuning path, and the Breaking bullet on the six removed run_pipeline keywords covers it"
    ),
    ("0.28.20", "The shipped table `us_zip5_city_state` now holds 40,977 rows"): (
        "the Breaking bullet on the shipped reference table covers joint_mask_column_not_in_reference"
    ),
    ("0.28.20", "A masking `faker` pool now keeps an index of its values (its"): (
        "the Breaking bullet on the masking pool byte budgets covers it"
    ),
    ("0.28.20", "A `code_set` column over an integer source could not be asse"): (
        "the Breaking bullet on a cell a handler could not mask covers RowErrorsFailedError, quarantine and the two new row-error refusals; the masked_output_not_convertible stop it describes is removed, not added"
    ),
    ("0.28.19", "A `nested` child now takes its scope in this order: its own "): (
        "the Breaking bullet on nested namespace_ambiguity and nested_rule_namespace_invalid covers it"
    ),
    ("0.28.19", "A text key that holds a lone surrogate (for example a nested"): (
        "the Breaking bullet on the lone surrogate covers it: the job failed in both versions, and the exception changed from UnicodeEncodeError to UnreadableCellError"
    ),
    ("0.28.19", "- A failed `filter` or `derive` expression, or a `filter` th"): (
        "a failed expression already failed the call with TransformError; only the text changed, and the Breaking bullet on the four coded refusals covers it"
    ),
    ("0.28.19", "- `check_dp_fit_request` and `fit_dp_snapshot` refusals for "): (
        "the refusal already existed; it now names the column and the allowed choices instead of the rejected value, and the Breaking bullet on the four coded refusals covers the signature change"
    ),
    ("0.28.19", "- `CarrierError` now builds its message from the reason code"): (
        "the Breaking bullet on the four coded refusals covers the CarrierError text and signature"
    ),
    ("0.28.19", "- The four coded public refusals (`CarrierError`, `Transform"): (
        "the Breaking bullet on the four coded refusals covers it"
    ),
    ("0.28.19", "- A public refusal boundary no longer reads the exception it"): (
        "a fix: the refusal boundary no longer takes its type from a surrounding exception handler; no working call changes"
    ),
    ("0.28.19", "A gated write of a nested integer column (`formula` with a `"): (
        "the Breaking bullet on exact integer types covers the list<int32> output where list<int64> was delivered, and the Breaking bullet on masked_output_not_convertible covers the refusal"
    ),
    ("0.28.19", "Each cell is checked against the proven type before Arrow bu"): (
        "the Breaking bullet on masked_output_not_convertible covers it"
    ),
    ("0.28.19", "1. Every `code_set` gen job changes once, even a column with"): (
        "the Breaking bullet on masked output changing once covers it"
    ),
    ("0.28.19", "`redact` (a nested child, or the fallback for a column Arrow"): (
        "the refusal of a redact_with integer outside int64 is unchanged; the output type change is in the Breaking bullet on exact integer types"
    ),
    ("0.28.19", "A composite group is value-keyed as a whole. Each member is "): (
        "the Breaking bullets on composite masked output and on composite refusals (deterministic false, the mask secret, namespace_ambiguity) cover it"
    ),
    ("0.28.19", "A group with no `namespace` and no binding takes the kind sc"): (
        "the Breaking bullet on masked output changing once covers the new composite scope, and the bullet on composite refusals covers the new namespace_ambiguity cases"
    ),
    ("0.28.19", "A null-bearing integer column that a deterministic Faker, an"): (
        "a gated write into such a column follows the gated write rule of the 0.28.18 Breaking bullet on gated redact; the Breaking bullet on exact integer types covers the type"
    ),
    ("0.28.19", "A source column such as `list<int64>` that held a null insid"): (
        "the Breaking bullet on exact integer types covers it; the gated write that refused or returned a rounded integer is now exact"
    ),
    ("0.28.19", "A whole-frame run no longer refuses a `when`-gated `categori"): (
        "a relaxation: a gated categorical over a large_string source now runs; the numeric-source refusal is unchanged"
    ),
    ("0.28.19", "The column type of a `when`-gated text categorical no longer"): (
        "the Breaking bullet on the gated text categorical covers the string type and the chunked_schema_mismatch refusal of one output value of 2 GiB or more, kept or picked as a label; a column of many smaller values delivers as several string arrays"
    ),
    ("0.28.19", "The final conversion to Arrow now checks object columns firs"): (
        "the Breaking bullet on masked_output_not_convertible covers it"
    ),
    ("0.28.19", "Bounds are parsed once and clipped exactly. A quoted integer"): (
        "the Breaking bullet on derived bounds covers the exact clipping, the Float32 clip, the row failure when no float fits the interval and the derived_bounds_invalid refusal"
    ),
    ("0.28.19", "A derived column in generation keeps exact integers: `int64`"): (
        "the Breaking bullet on masked_output_not_convertible covers generation_value_type_mismatch"
    ),
    ("0.28.18", "A `when:`-gated `faker` (`random_int_range`) or `formula` ov"): (
        "a 0.28.17 job in this case already failed with a raw ArrowInvalid; it now fails with a coded "
        "refusal that names no value. The gated numeric mixes that used to be written are in the new Breaking bullet"
    ),
    ("0.28.18", "New reason `runtime/masked_output_not_convertible` (registry"): (
        "a new reason code; it replaces a raw ArrowInvalid on a masked column no Arrow type can hold, "
        "so a job that ran in 0.28.17 still runs"
    ),
    ("0.28.18", "`decoy_engine.publication.measure_checkpoint(fd, name)` meas"): (
        "a new function; the ValueError applies only to the new call, so no existing call changes"
    ),
    ("0.28.18", "A masking `faker` rule is value-keyed in every cardinality m"): (
        "the Breaking bullets on the output change, on `deterministic: false` and `from_profile: true`, on the mask secret outside composite groups, the scale-mode failures and the changed output of successful runs, the categories list, on the profiled overflow error, on the categorical labels, gated source and chunked predicate refusals, and on the forced out-of-core refusal cover it"
    ),
    ("0.28.18", "An out-of-core `categorical` now admits only string, large_s"): (
        "the Breaking bullets on the forced out-of-core categorical refusal and on the all-null or empty column label type cover it; the automatic route falls back"
    ),
    ("0.28.18", "A linked job that `decoy run` would read whole for the seque"): (
        "the Breaking bullet on `runtime/fk_sequential_capacity_exceeded` (exit 5) covers the refusal, which is new since 0.28.17; this entry only moves the check before the read; a job that fits is unchanged"
    ),
    ("0.28.18", "A Parquet file with a repeated top-level column name is refu"): (
        "the Breaking bullet on a PyArrow 26 projection of unique columns from a file with a repeated column name covers the one read that worked before and now fails; the rest is equal refusal text, as `ArrowInvalid` under permissive access or `FileAccessReadError` under strict access"
    ),
    ("0.28.18", "One-to-one pool placement takes an optional per-key set of v"): (
        "a new optional argument that no caller passes yet; the placement error applies only when the argument is used"
    ),
    ("0.28.18", "- `apply_review` keeps `reasons` in step with `notes`: a con"): (
        "a new field kept in step with notes; a reject writes a note, not a refusal, so no existing call changes"
    ),
    ("0.28.18", "`generation/pool/_modes/_one_to_one.py` holds `place_one_to_"): (
        "the unique and match_source_cardinality samplers call it, and the Breaking bullets on the mask secret and uniqueness_impossible cover what they now refuse; the module adds no other call"
    ),
    ("0.28.17", "The four refusals that stop a linked job before it reads (`f"): (
        "the Breaking bullet on constructing ExecutionError with the two capacity codes covers the one call that now fails; the rest is message text"
    ),
    ("0.28.17", "On the Python 3.12.16 bundle stack (pyarrow 26) two source r"): (
        "the Breaking bullet on the arrow_to_frame family refusing a uint64 dictionary under a non-Arrow types_mapper claim covers the one call that now fails; the zone and default dictionary fixes remove failures"
    ),
    ("0.28.17", "A composite spec with no seed, and a `generate_batch` call w"): (
        "the Breaking bullet on resolve_seed and the unseeded generate_batch and composite calls covers it"
    ),
    ("0.28.17", "- A `faker` column over non-null floats or timezone-naive ti"): (
        "the value-keyed faker default never reached a release, so no released call fails; the entry removes a failure the unreleased default had"
    ),
    ("0.28.17", "- An orphan foreign key under `orphan_policy: remap` is mask"): (
        "the Breaking bullet on `orphan_policy: remap` on the sequential and pandas routes covers the pair refusals and the required parent"
    ),
    ("0.28.17", "- A key column that mixes classes (a naive and a zone-aware "): (
        "the Breaking bullet on `derive_validated_indices` without a kernel and mixed-class key columns covers it"
    ),
    ("0.28.17", "- The key pair check now runs at one choke point that both o"): (
        "the Breaking bullet on `orphan_policy: remap` on the sequential and pandas routes names the pair refusals and the missing parent"
    ),
    ("0.28.17", "- The module-level `run_sequential` and the physical driver "): (
        "both functions are internal entry points, not a consumer surface; no public call changes"
    ),
    ("0.28.17", "- Chunked and stream foreign-key keys follow the same pair r"): (
        "the Breaking bullet on run_mask_pipeline_chunked and run_pipeline with execution_mode stream, qualified by remap policy, covers it"
    ),
    ("0.28.17", "- On the out-of-core route a `float`/`int`, `float`/`decimal"): (
        "the same foreign-key pair refusals the Breaking bullet covers, reported by the parent column key-hashing refusal (float_canonicalization_unsupported or timezone_naive_datetime) that fires first; nothing is published"
    ),
    ("0.28.17", "A masking `faker` rule that omits `deterministic` (with `car"): (
        "the Breaking bullet on the top-level faker rule and the mask secret covers it"
    ),
    ("0.28.17", "`decoy_engine.RunTuning` is a frozen options object with the"): (
        "a new options object; the TypeError applies only to mixing tuning with an old keyword, so no existing call changes"
    ),
    ("0.28.17", "`keyed_slots` and `nth_allowed_slot` in `decoy_engine.genera"): (
        "new helpers that nothing calls yet; the refusals apply only to those helpers"
    ),
    ("0.28.17", "A record kind can list exact older payload tags it still rea"): (
        "a new opt-in field on KindSpec; only the evidence kind lists an alias in this release (cli-local-1, read-only), covered by the evidence Breaking bullet, and any other tag is refused as before"
    ),
    ("0.28.17", "Three pending runtime reasons for masking draws that would d"): (
        "new registered reason codes that nothing raises yet, so no existing call changes"
    ),
    ("0.28.15", "The `cli-local-1` evidence payload accepts the optional `com"): (
        "an optional key is added to the evidence payload; a manifest without it reads as before, and only a reader from before this change refuses the new key, so no existing call changes"
    ),
    ("0.28.15", "The plan check that refuses `keep_bin` inside a `nested` col"): (
        "the refusal of keep_bin inside a nested column already existed; the check now finds every nested form, and no config that planned before is refused for another reason"
    ),
    ("0.28.15", "Plan compile refuses a bad value or combination with three n"): (
        "the three codes apply only to the new opt-in keep_bin option, so no config that compiled before is refused"
    ),
    ("0.28.12", "On the chunked routes, `bucketize` on an `int8` to `int64`, "): (
        "a native column beside a pandas column still returns every row error, in order, as the pandas path does; no call that worked now fails"
    ),
    ("0.28.12", "A plan with a declined column no longer always runs the whol"): (
        "the new error applies to a held column on the per-column route, and the Breaking bullet on the generation_route block covers that route change"
    ),
    ("0.28.12", "`scripts/test_flight.py --update-fingerprints --accept-data-"): (
        "a repository test script flag, not a consumer surface; no engine call changes"
    ),
    ("0.28.12", "The run card changes with it. The planned backend for `text_"): (
        "the splice failure applies only to the new Rust path of text_redact columns, and the new codes are registered additions; no existing call changes"
    ),
    ("0.28.12", "A schema hold-back that spills to disk now goes into a scrat"): (
        "the Breaking bullet on ParquetTransactionalSink.spill_parent and open_spill_scratch covers it; the win32 refusal applies only where the arena is unavailable"
    ),
    ("0.28.12", "`generate_rows` cannot serve a pooled column from a window. "): (
        "the Breaking bullet on the legacy-ten Faker types, which names the generate_rows refusal with CODE_NOT_CLASS_A, covers it"
    ),
    ("0.28.12", "The post-scan check and the subset stage now take their scra"): (
        "the refusal applies only where the arena is unavailable (win32), and the post-scan check and the subset stage opt into the stand-in there; no other call changes"
    ),
    ("0.28.11", "The text_redact splice helper over the Arrow entry of the na"): (
        "no job route calls the splice helper yet, so no existing call changes; the new codes apply only to that helper"
    ),
    ("0.28.10", "A fit can now count chosen calendar dates exactly. `distribu"): (
        "the refusal applies only to the new preserve_values_by_column option on a redacted fit; no existing call changes"
    ),
    ("0.28.10", "A `statistical` generate column names the same dates in `pre"): (
        "the loader refusals apply only to the new preserve_values declaration and its snapshot block; no existing config or snapshot changes"
    ),
    ("0.28.10", "A fitted datetime bound with more than microsecond precision"): (
        "the Breaking bullet on a fitted datetime bound with sub-microsecond precision or a UTC offset covers it"
    ),
    ("0.28.9", "Each row now seeds its own Random from the mask secret, the "): (
        "the Breaking bullet on drawing mask formulas needing a mask secret and giving different output covers it"
    ),
    ("0.28.9", "A source date or timestamp cell that pandas and Python canno"): (
        "the Breaking bullet on a source date cell outside years 1 to 9999 failing the job covers it"
    ),
    ("0.28.9", "An anchor outside 1700-01-01 to 2200-12-31 that is not decla"): (
        "the anchor is refused with the code date_shift and bucket_perturb already use; an out-of-range anchor was refused before under the deprecated windowed_date code"
    ),
    ("0.28.9", 'The kept rows are counted in `quality_metrics["date_preserve'): (
        "a malformed declared day was already unusable as an anchor; it now gets a clear refusal, and no valid config changes"
    ),
    ("0.28.9", "A mask column with `strategy: formula` and no usable formula"): (
        "a fix: the job used to publish the raw source values with a warning; refusing it is the safe outcome and no working config changes"
    ),
    ("0.28.9", "A row that fails now raises `runtime/mask_formula_evaluation"): (
        "a row that fails already failed the run; only the reason code and its text changed"
    ),
    ("0.28.9", "The formula is parsed once per column instead of once per ro"): (
        "a formula that does not parse was already refused by the config layer; the plan check now refuses it earlier with the same outcome"
    ),
    ("0.28.9", "A `source_loader` that returns field types different from it"): (
        "a fix: a loader that returned mismatched key types slipped past the routing check; no matching loader changes"
    ),
    ("0.28.8", "A relationship job whose parent keys mask to different types"): (
        "a fix: the job used to fail and now runs on the sequential route; the forced out-of-core refusal is unchanged"
    ),
    ("0.28.8", "Testflight fingerprints now record a data-only digest (cell "): (
        "testflight is the engine's own golden gate script, not a consumer surface; masking output is unchanged"
    ),
    ("0.28.8", "Integral floats and ints share one data-only encoding. A re-"): (
        "testflight is the engine's own golden gate script, not a consumer surface; masking output is unchanged"
    ),
    ("0.28.8", "Changed: `pyfloat(positive=True, max_value=0)` raised `Recur"): (
        "not a break: a call that used to raise `RecursionError` now returns a float"
    ),
    ("0.28.7", "The source date check now bounds the lazy date scan read lik"): (
        "the Breaking bullet on `date_shift` and `bucket_perturb` refusing a date they cannot compute covers it, including the limit that text dates are not parsed at ingest"
    ),
    ("0.28.7", "An admitted run used to fall back to the pandas route on any"): (
        "the Breaking bullet on an admitted run no longer falling back to the pandas route on any unified-slice exception covers it"
    ),
    ("0.28.7", "The source date check now also runs where data enters execut"): (
        "the Breaking bullet on `date_shift` and `bucket_perturb` refusing a date they cannot compute covers it, including the `date64` refusal"
    ),
    ("0.28.7", "Profile reads now widen a far date or a nanosecond time that"): (
        "a relaxation: profile reads now succeed on a far date or nanosecond time; the refusal of a time outside one day is unchanged"
    ),
    ("0.28.7", "The out-of-core route masks a `code_set` column only when it"): (
        "the Breaking bullet on an `auto` or forced out-of-core `code_set` integer column with a null covers it"
    ),
    ("0.28.7", "`decoy_engine` now also exports `FileAccessDenied` and `File"): (
        "an addition: two names are exported and none is removed or renamed"
    ),
    ("0.28.7", "`text_mask` spans for the `pan` (luhn) and `npi` detectors n"): (
        "output bytes do not change; a span the scheme refuses falls back to the Python path as before"
    ),
    ("0.28.7", "The Faker output lock now records what each provider route p"): (
        "a test lock change: it fails on a Faker upgrade that changes masked output and changes no engine behavior"
    ),
    ("0.28.7", "The structured-event helpers now share one dispatcher. A sin"): (
        "the Breaking bullet on `emit_step` always passing `error_class` and `error_msg` to a step sink covers it"
    ),
    ("0.28.7", "A `provider` column that draws from a pool or through a keye"): (
        "a relaxation: the column now streams to a bounded sink with the same bytes; the byte-budget refusal is unchanged"
    ),
    ("0.28.7", "`generate_rows` cannot serve a pooled column from a window, "): (
        "the Breaking bullet on pooled Faker types at 50,000 rows or more names the `generate_rows` refusal with `CODE_NOT_CLASS_A`"
    ),
    ("0.28.7", "`scripts/dev/gates.sh` now fails when a test skips and no CI"): (
        "a developer gate script, not a consumer surface"
    ),
    ("0.28.7", "The date range check now runs before a run starts. It reads "): (
        "the Breaking bullet on `date_shift` and `bucket_perturb` refusing a date they cannot compute covers it"
    ),
    ("0.28.7", "`run_mask_chunked` has a new keyword, `sources`, a `SourceFa"): (
        "an addition: `sources` is a new optional keyword and `None` keeps the old behavior"
    ),
    ("0.28.7", "`date_shift` and `bucket_perturb` now refuse a date they can"): (
        "the Breaking bullet on `date_shift` and `bucket_perturb` refusing a date they cannot compute covers it"
    ),
    ("0.28.7", "Behavior changes. A text date outside the pandas range, or w"): (
        "the Breaking bullet on `date_shift` and `bucket_perturb` refusing a date they cannot compute covers it"
    ),
    ("0.28.7", "`date_shift` now refuses `date_format: mixed`, `ISO8601` and"): (
        "the Breaking bullet on `date_shift` refusing `date_format: mixed`, `ISO8601` and a pattern with no date directive covers it"
    ),
    ("0.28.7", "A `lookup` column now generates through the streamed core. A"): (
        "a relaxation: the column now streams to a bounded sink with the same bytes; the byte-budget refusal is unchanged"
    ),
    ("0.28.7", "`code_set` error text, `codesets verify` reports and corpus "): (
        "the Breaking bullet on `code_set` and `corpus_source` values refused at compile, and an unsupported `mode` refused at config read, covers it"
    ),
    ("0.28.7", "A `code_set` `corpus_source` or `code_set` name that holds U"): (
        "the Breaking bullet on `code_set` and `corpus_source` values refused at compile covers it"
    ),
    ("0.28.7", "A `code_set` or `corpus_source` value that is a list or a ma"): (
        "the Breaking bullet on `code_set` and `corpus_source` values refused at compile covers it"
    ),
    ("0.28.6", "An untouched column that `pandas` cannot hold, such as a `ti"): (
        "a relaxation: the unified slice now writes a column it refused before; the full-frame refusal is unchanged"
    ),
    ("0.28.6", "Two reason codes for the checked source read: `runtime/sourc"): (
        "an addition: the reason codes and `check_source_dates` are new, and no run route raises either yet"
    ),
    ("0.28.6", "`ScratchArena.remove_tree(component)` removes a child direct"): (
        "an addition: `remove_tree` is new and the existing `remove` is unchanged"
    ),
    ("0.28.6", "A default library export (`records.export_lines` without `ke"): (
        "a security redaction of the default export; `keep_paths` output is unchanged, and the refusal named is `approve_name` judging a name"
    ),
    ("0.28.6", "A generate column can now use a composite provider: `composi"): (
        "an addition: composite providers are new; `composite_custom` stays refused as before"
    ),
    ("0.28.6", "`decoy validate` refuses a composite column with no `field`,"): (
        "the Breaking bullet on the three refusals on a `provider` column covers it; the other refusals apply to composites, which were refused before"
    ),
    ("0.28.6", "A `validators:` block no longer keeps a job resident or off "): (
        "the Breaking bullet on a job with a `validators:` block on the auto-chunk streamed and out-of-core routes covers it; `validator_table_not_observed` fires only on a sink wired around the proxy, an engine invariant"
    ),
    ("0.28.6", "- The resident-frame residual-PII check now reports an error"): (
        "the Breaking bullet on the post-scan residual-PII checks giving an error finding for a column whose source comparison raised covers it"
    ),
    ("0.28.6", "- The detectors and the post-scan runner read every cell as "): (
        "the Breaking bullet on the post-scan residual-PII checks giving an error finding for cells they cannot read covers it"
    ),
    ("0.28.6", "- A relationship that cannot be read now raises from the gat"): (
        "a guard: an unreadable relationship already failed the check; it now raises earlier, from the gate hooks"
    ),
    ("0.28.6", "- One comparison authority (`decoy_engine.internal.cell_iden"): (
        "the Breaking bullet on the post-scan residual-PII checks giving an error finding for cells they cannot read covers the `CellNotComparableError` case"
    ),
    ("0.28.6", "The chunked native route and the unified slice already read "): (
        "the Breaking bullet on a `when:` reading the original value covers it; out-of-core refused `when:` before and still does"
    ),
    ("0.28.6", "On the pandas routes, a `when:` on a masked column must name"): (
        "the new Breaking bullet on a `when:` that names a column only a masking column creates covers it"
    ),
    ("0.28.6", "Work order is unchanged: the order of masking nodes is the o"): (
        "unchanged behavior: the sentence says `cyclic_work_ordering` is raised exactly when it was"
    ),
    ("0.28.6", "Changed: a gated joint mask feeding deterministic Faker on a"): (
        "the new Breaking bullet on a gated `joint_mask` feeding deterministic `faker` on a rewritten nullable-int column covers it"
    ),
    ("0.28.6", "`run_pipeline_isolated` refuses to read a child's staged out"): (
        "a guard: a strict lower bound above the memory ceiling could not read back; the run now ends `crashed` with a code instead of running out of memory"
    ),
    ("0.28.6", "On the isolated route, a memory error once publication may h"): (
        "out of memory only: the run failed before and fails now; only the form of the failure changes"
    ),
    ("0.28.6", "An `ArrowMemoryError` during publication measurement or vaul"): (
        "out of memory only: the call already failed and now raises as a bare `MemoryError` did; `fileaccess.reraise_memory` had no stability tier"
    ),
    ("0.28.6", "`run_pipeline_isolated(staging_dir=...)` now works in its ow"): (
        "a relaxation: a file already in `staging_dir` is kept instead of refused; the run's own files were never a public layout and `fileaccess.remove_tree` had no stability tier"
    ),
    ("0.28.6", "A8a: a `targets:` key that names no configured table is now "): (
        "a `targets:` key that names no table never wrote anything; the config was always invalid and the loader only starts checking it"
    ),
    ("0.28.6", "A2: `geo_generalize` with `state` in its cascade raises `Exe"): (
        "a guard: the reference table ships with the engine, so it fails to load only on a broken install, which blanked every state before"
    ),
    ("0.28.6", "`scripts/dev/impact_map.py build` now records, for every def"): (
        "test tooling only: the impact map is a repo build artifact, not a consumer input"
    ),
    ("0.28.6", "The fitted datetime sampler refuses a snapshot it cannot hol"): (
        "a snapshot the sampler cannot hold already failed with an uncoded error; it now fails earlier with a code"
    ),
    ("0.28.6", "- A fitted bound outside the pandas nanosecond limits (1677-"): (
        "the same bound already failed with an uncoded error; only the error type and its text change"
    ),
    ("0.28.6", "- Behavior change on `ColumnGenerator.generate_column` (QA F"): (
        "a guard: profiling never writes a year bin outside the snapshot's own min and max, so only a hand-built inconsistent snapshot meets it"
    ),
    ("0.28.6", "- The statistical generator now refuses a live year bin outs"): (
        "the same bin already failed at draw time with an uncoded `ValueError`; it now fails at compile with a code"
    ),
    ("0.28.6", "`execute_route` opens one validation session beside the post"): (
        "the Breaking bullet on a job with a `validators:` block on the unified slice, mixed route and physical drivers covers it"
    ),
    ("0.28.6", "A validator parameter error or finding never carries the par"): (
        "error text only: the parameter text leaves the message; the session refusals fire only on an engine-internal mismatch no job input can cause"
    ),
    ("0.28.6", "Every table a run delivers is judged exactly once. Marking a"): (
        "the Breaking bullet on a job with a `validators:` block on the unified slice, mixed route and physical drivers covers it; a table no caller judged was a missed check"
    ),
    ("0.28.6", "When the recovery does not apply, a column pandas cannot hol"): (
        "error text only: these conversions already failed; the message drops the value and the column names"
    ),
    ("0.28.6", "Bucketize and top_code now have shared array kernels that gi"): (
        "an addition: the kernels are unused by any route yet; a width of 2**53 or more could not give exact labels, and no real config uses one"
    ),
    ("0.28.6", "Plan checks and kernels refuse a label or truncate mask char"): (
        "a label or mask character with no UTF-8 form could never be written; the rest is error text only"
    ),
    ("0.28.6", "`to_frame` on the S3 and GCS profile readers no longer downl"): (
        "the new Breaking bullet on a CSV sample through the S3 or GCS profile readers covers the 64 MiB window; the other refusals replace a generic error the same object already raised"
    ),
    ("0.28.6", "The starter config writes `date_format` for a date column th"): (
        "a fix to a scaffold: the starter config no longer writes a `date_shift` the compiler would refuse"
    ),
    ("0.28.6", "`decoy-run-result/v1` gains the optional `route.sink`, and `"): (
        "an addition: `route.sink` is a new optional field, and the refusal covers only its own value"
    ),
    ("0.28.6", "Every route that admits an fpe column now asks one function "): (
        "unchanged output: no checksum config runs natively yet; the refusal is on a direct kernel call no job makes"
    ),
    ("0.28.6", "An fpe charset or checksum scheme string no longer appears i"): (
        "error text only, plus a relaxation: a non-string scheme now declines instead of raising `TypeError`"
    ),
    ("0.28.6", "Unmask refuses an unrecognized checksum scheme before any ro"): (
        "unmask already refused an unrecognized scheme; it now refuses before row work and without copying the text"
    ),
    ("0.28.6", 'An over-length NPI or other fixed-width value now reports "m'): (
        "unmask already refused an `iban` column; an all-null one slipped through and now gets the same refusal"
    ),
    ("0.28.6", "A `pre_scan` or `post_scan` detector list without `regex` is"): (
        "a relaxation: a detector list without `regex` was refused and is now completed"
    ),
    ("0.28.6", "A source column that pandas cannot hold, such as a `date32` "): (
        "the new Breaking bullet on a resident table with a source column pandas cannot hold covers it"
    ),
    ("0.28.6", "The public chunked oracles `run_mask_chunked` and `run_mask_"): (
        "the new Breaking bullet on `run_mask_chunked` and `run_mask_pipeline_chunked` raising `ExecutionError` covers it"
    ),
    ("0.28.6", "Experimental: `arrow_to_frame`, `arrow_to_series` and `arrow"): (
        "an addition: the conversions are new experimental names"
    ),
    ("0.28.6", "- A Faker column with no `locale` now fails validation when "): (
        "the new Breaking bullet on a `faker` column with no `locale` and an unknown platform default locale covers it"
    ),
    ("0.28.6", 'Fixed: a validated locale list such as `["de_AT", "it_IT"]` '): (
        "a fix: the call raised before and now runs"
    ),
    ("0.28.6", "Test tooling only; no engine behavior changes. `scripts/dev/"): (
        "test tooling only: the ratchet reads repo baselines, not a consumer input"
    ),
    ("0.28.6", "The compatibility contract for `run_mask_chunked` now states"): (
        "docs only: the contract states a narrower exception for an existing entry"
    ),
    ("0.28.6", "The core now reads one compatibility result per companion fo"): (
        "unchanged output: no job calls the new entry yet, and the compatibility check runs on the engine's own companion"
    ),
    ("0.28.6", "- A computed draw whose output is not `string` is declined b"): (
        "an addition: computed draws had no chunked, sequential or out-of-core route before; the refusals cover only a config that could not run there"
    ),
    ("0.28.6", "- `lorem_text` is a pool provider. It joins the native faker"): (
        "the Breaking bullet on `provider: lorem_text` drawing from a Faker paragraph pool covers it; `address_full` stays refused as before"
    ),
    ("0.28.6", "- `verify_corpus` returns `ok=False` for a corpus whose cell"): (
        "a corpus whose cells cannot be converted already failed; it now fails with a code"
    ),
    ("0.28.6", "- A statistical column's `source_column` defaults to the col"): (
        "an explicit empty or false `source_column` was always invalid; the loader stopped treating it as absent"
    ),
    ("0.28.5", "- B4: with a float width, an integer source of any pandas dt"): (
        "the Breaking bullet on bucketize with a float width on an int64[pyarrow] column covers it; the call raised before and now labels"
    ),
    ("0.28.5", "The Rust text_redact detector now declines a cell whose byte"): (
        "a decline is not a failure: every released core sends a declined cell to the Python path; at or above 4 GiB the fallback can redact a match the old kernel missed, a correction"
    ),
    ("0.28.5", "Test tooling only; no engine behavior changes. `scripts/dev/"): (
        "test tooling only: the checked diff is a repo change, not a consumer input"
    ),
    ("0.28.5", "`decoy_engine.publication` exports `DeliveryStage`, `StagedM"): (
        "an addition: the stage and its receipts are new exports, and the refusals named are the new stage's own"
    ),
    ("0.28.5", "The engine hands in-memory sources to the isolated child wit"): (
        "the Breaking bullet on Parquet output with a null fixed-size list cell covers it; the isolated run now returns a crashed result where the caller could raise"
    ),
    ("0.28.5", "Each validator now takes rows span by span and keeps an exac"): (
        "the Breaking bullet on ValidatorFinding, ValidationReport and ValidatorStateError covers it; the new skip codes are warnings and the run still passes"
    ),
    ("0.28.5", "The no-FK capacity check now runs at the three points where "): (
        "the Breaking bullet on nonfk_full_frame_capacity_exceeded in three more places covers it"
    ),
    ("0.28.5", "The route narrative in `docs/execution-backends.md` now cove"): (
        "docs and a bench script only; the refusal it names is the one the Breaking bullet on nonfk_full_frame_capacity_exceeded covers"
    ),
    ("0.28.5", "An internal `SafeText` type holds text written as a string l"): (
        "internal type with no public name; the build-time sentry applies to the engine's own source, not to a consumer input"
    ),
    ("0.28.5", "`starter_config` refuses a scan whose table carries `scan_he"): (
        "a new refusal for a scan the profiler already flags scan_header_suspect, from an init scaffold builder that no frozen surface file names; a consumer who gets it fixes the header, so it is not a Breaking entry"
    ),
    ("0.28.5", "`delivery: {mode: best_effort}` now fails validation with th"): (
        "the Breaking bullet on `PipelineConfig` and `compile_plan` refusing `delivery.mode: best_effort` covers it"
    ),
    ("0.28.5", "`split_subset_config` now checks the `subset:` edge directio"): (
        "the Breaking bullet on run_pipeline with subset_request=skip covers it"
    ),
    ("0.28.5", "A `faker` column with `provider: uuid`, `random_int_range` o"): (
        "an addition: these providers were refused at compile and now run; the new refusals cover arguments no earlier config could run"
    ),
    ("0.28.5", "- The new plan reasons `plan/computed_draw_range_invalid`, `"): (
        "an addition: the new reasons refuse only arguments of the computed providers, which no earlier config could run"
    ),
    ("0.28.5", "- `address_full` and `lorem_text` are still refused at compi"): (
        "unchanged behavior: the sentence says these providers stay refused"
    ),
    ("0.28.5", "- Computed providers run the whole frame. The chunked, unifi"): (
        "an addition: computed providers had no route before; a forced out-of-core run refuses only a config that could not run there"
    ),
    ("0.28.4", "A `when:` column can now be written `source.<name>`, which m"): (
        "an addition: `source.<name>` is new accepted syntax; `masked.` is reserved only in the new prefix form"
    ),
    ("0.28.4", "A faker column that leaves out `pool_size` now takes the def"): (
        "the Breaking bullet on a faker column with no pool_size covers it"
    ),
    ("0.28.4", "The publisher now refuses a stage that holds any entry no me"): (
        "a stray entry in a stage was never a valid publish input; the publisher only starts checking it"
    ),
    ("0.28.4", "A reader older than this release that meets a unit with `row"): (
        "the older reader refuses and never overwrites; the new members appear only in units this release writes"
    ),
    ("0.28.4", "A `nested` target is `$` followed by `.name`, `.*`, `['name'"): (
        "the Breaking bullet on the closed nested target subset covers it"
    ),
    ("0.28.4", "`bucket_perturb` no longer detects a date format from the ce"): (
        "the Breaking bullet on bucket_perturb with no date_format covers it"
    ),
    ("0.28.4", "The full-frame, sequential and unified-slice routes now buil"): (
        "the Breaking bullet on untouched columns written as stored covers the change; the two new "
        "ExecutionError codes fire only on an engine invariant no job input can cause"
    ),
    ("0.28.4", "`bucket_perturb` now runs on a column that is already a date"): (
        "an addition: a typed date column now runs; the refusals named are its own and no earlier config ran there"
    ),
    ("0.28.4", "`bucketize` and `top_code` no longer read numbers out of tex"): (
        "the Breaking bullet on bucketize and top_code needing an F06 numeric declaration covers it"
    ),
    ("0.28.4", "A column the strategy cannot compute exactly is refused at c"): (
        "the Breaking bullet on bucketize and top_code (decimal bound) covers it; these columns ran with wrong buckets before"
    ),
    ("0.28.4", "`run_mask_pipeline_chunked` no longer raises `unhashable typ"): (
        "a fix: the call raised before and now runs"
    ),
    ("0.28.3", "A `date_format` that is not text is refused on every column."): (
        "the Breaking bullet on `date_shift` for a number, boolean or decimal column covers it"
    ),
    ("0.28.3", "`decoy validate` (the config-only check) no longer refuses a"): (
        "a relaxation: validate stops refusing a case it could not judge; compile and run still refuse it"
    ),
    ("0.28.3", "`publish_unit` and `publish_tables` now refuse a table named"): (
        "a table named like the stage marker could not publish correctly before; no valid config used the name"
    ),
    ("0.28.3", "Each profile column now carries a `shape` (`text`, `date`, `"): (
        "the Breaking bullet on stored plans and changed profile hashes covers it"
    ),
    ("0.28.3", "`PLAN_VERSION` is now 5 and a plan records `column_shapes` f"): (
        "the Breaking bullet on stored plans from an older engine covers it"
    ),
    ("0.28.3", "Both the pandas transform and the native route (full-frame, "): (
        "the Breaking bullet on `bucket_perturb` covers it"
    ),
    ("0.28.3", "`open_vault(path, prepared, *, vault=None, file_access=None)"): (
        "new API; the vault v3 Breaking bullet covers what an older engine cannot open"
    ),
    ("0.28.3", "The pandas mask paths now refuse a handler that returns a di"): (
        "a guard: no built-in handler changes the row count, so no shipped config meets it"
    ),
    ("0.28.3", "Global row numbers must now be below 2^62 (before: below 2^6"): (
        "a guard for row numbers above 2^62, which no real table reaches"
    ),
    ("0.28.3", "A `windowed_date` window with `min_days` or `max_days` more "): (
        "the same config already failed on the first row; only the code and the stage (parse) change"
    ),
    ("0.28.3", "The post-scan relationship check no longer fails on DuckDB 2"): (
        "a fix: the check failed on DuckDB 2.x before and now runs"
    ),
    ("0.28.2", "A numeric column whose range reaches a subnormal float (for "): (
        "a fix: the profiler charted these columns with an error before, and now returns bins"
    ),
    ("0.28.2", "- Refusals reuse the existing codes: a `via` that is not a `"): (
        "new generate type or option; the refusals named are its own and no existing config meets them"
    ),
    ("0.28.2", "- A `formula` with `references` is filled after every other "): (
        "the new Breaking bullet on a column reading a formula with `references` covers it"
    ),
    ("0.28.2", "- New `runtime/categorical_condition_column_unavailable`: a "): (
        "a guard for a config that skipped the checks; no validated config reaches it"
    ),
    ("0.28.2", "- The lookup column must be a `reference` to another table w"): (
        "new generate type or option; the refusals named are its own and no existing config meets them"
    ),
    ("0.28.2", "- At run time a foreign key with no parent row is refused (`"): (
        "new generate type or option; the refusals named are its own and no existing config meets them"
    ),
    ("0.28.2", "- A generated `windowed_date` column whose `anchor` is missi"): (
        "the same config was already refused; only the code and the stage (plan compile) change"
    ),
    ("0.28.2", "- An `anchor_via` column runs in memory on the whole-table r"): (
        "new generate type or option; the refusals named are its own and no existing config meets them"
    ),
    ("0.28.2", "- `via` must be a `reference` to this table whose key is an "): (
        "new generate type or option; the refusals named are its own and no existing config meets them"
    ),
    ("0.28.2", "- The child column must hold numbers as numeric typing types"): (
        "new generate type or option; the refusals named are its own and no existing config meets them"
    ),
    ("0.28.2", "- Any column input, child `anchor` or `reference` that names"): (
        "new generate type or option; the refusals named are its own and no existing config meets them"
    ),
    ("0.28.2", "- A per-parent aggregate runs in memory on the whole-table r"): (
        "new generate type or option; the refusals named are its own and no existing config meets them"
    ),
    ("0.28.2", "- A generated `derived_aggregate` whose `column` is missing "): (
        "the same config was already refused; only the code and the stage (plan compile) change"
    ),
    ("0.28.2", "- The key must be an earlier `sequence` column of the same t"): (
        "new generate type or option; the refusals named are its own and no existing config meets them"
    ),
    ("0.28.2", "- Only the self-edge is exempt from the reference-cycle chec"): (
        "new generate type or option; the refusals named are its own and no existing config meets them"
    ),
    ("0.28.2", "- A self-reference runs in memory on the whole-table route. "): (
        "new generate type or option; the refusals named are its own and no existing config meets them"
    ),
    ("0.28.2", "- Pinned execute now refuses a recorded `reference_policies`"): (
        "the same plan was already refused; only the reason code changes, and decoding still gives pinned_plan_malformed"
    ),
    ("0.28.2", "A source with a list, struct or map column no longer raises "): (
        "a fix: the profile call raised before and now returns a document"
    ),
    ("0.28.2", "The `TableConfig` validator that refused repeated generate c"): (
        "the Breaking bullet on a repeated column name covers it"
    ),
    ("0.28.2", "A generate column can now use `type: provider` with `provide"): (
        "new generate type; the refusals named are its own new codes and no existing config meets them"
    ),
    ("0.28.2", "Each synthetic identifier now reads one locale constant for "): (
        "the Breaking bullet on CUSIP `generate_random` locales covers it"
    ),
    ("0.28.2", "`per_detector_strategy: {ssn: date_shift}` (and `email: date"): (
        "the Breaking bullet on text_mask detector and strategy pairs covers it"
    ),
    ("0.28.2", "`decoy_engine.fileaccess.reclaim_stages(directory, apply=Fal"): (
        "new function; the refusals named are its own and nothing calls it yet"
    ),
    ("0.28.2", "A plain numeric histogram no longer holds a bin of 1 to 9 ro"): (
        "the Breaking bullet on the plain `decoy fit` histogram bins covers it"
    ),
    ("0.28.2", "A numeric histogram that numpy refuses for the range (narrow"): (
        "a fix that removes a raise; no run that passed before is refused"
    ),
    ("0.28.2", "Every `publication` stage, on both POSIX policies, now holds"): (
        "additive lock and marker; no run that passed before is refused"
    ),
    ("0.28.2", "A generated `reference` column now gets the parent and child"): (
        "the Breaking bullet on per-parent bounds covers it"
    ),
    ("0.28.2", "- `min_per_parent` and `max_per_parent` are exact. The repai"): (
        "the Breaking bullet on per-parent bounds covers it"
    ),
    ("0.28.2", "- An empty parent with child rows follows the `orphan_policy"): (
        "the Breaking bullet on per-parent bounds covers it"
    ),
    ("0.28.2", "- `distribution: weighted` with a weights list that does not"): (
        "the Breaking bullet on per-parent bounds covers it"
    ),
    ("0.28.1", "`decoy_engine.validation.finding_review` adds `finding_edits"): (
        "new experimental names; the refusals named are their own and no 1.0 command calls them"
    ),
    ("0.28.1", "A table in `scan-set/v1` now has `basis` (`whole` or `sample"): (
        "the Breaking bullet on `scan_sources` and `basis` covers it"
    ),
    ("0.28.1", "Every open flag the engine uses now comes from one module, `"): (
        "Windows-only; the engine did not import there before, and POSIX behavior is unchanged"
    ),
    ("0.28.1", "The 0.28.0 release certified the CLI runtime profile from th"): (
        "describes the 0.28.0 bug this release fixes; no run that passed before is refused"
    ),
    ("0.28.1", "Release prep now refuses a CLI pin file that leaves out any "): (
        "release tooling only; no engine consumer sees it"
    ),
    ("0.28.0", "New base dependencies `joserfc` and `rfc8785`. Artifact file"): (
        "new verifier; the refusals named are its own and nothing calls it yet"
    ),
    ("0.28.0", "The `out_of_core_caller_managed_residency` warning carried a"): (
        "the Breaking bullet on `QualityWarning` detail shapes covers it"
    ),
    ("0.28.0", "`EvidencePayload` refuses an empty `provider` and any non-sc"): (
        "the Breaking bullet on `QualityWarning` detail shapes covers it"
    ),
    ("0.28.0", "`subset_inputs_from_config(config, *, local_copies=None)` ta"): (
        "new optional argument; without it the existing refusal stands"
    ),
    ("0.28.0", "Three codes are registered ahead of the callers that raise t"): (
        "new codes ahead of their callers; nothing raises them yet"
    ),
    ("0.28.0", "`scan_baseline.sha256` pins the baseline file's bytes. `deco"): (
        "the Breaking bullet on `on_drift: fail` without a digest covers the refusal; the rest is new surface"
    ),
    ("0.28.0", "When a Postgres source host dropped the connection attempt w"): (
        "a different reason code for a host that never answered; the run failed before too"
    ),
    ("0.28.0", "`tolerance_pct` must be a number above 0 and at most 100. `o"): (
        "new config block; the refusals named are its own"
    ),
    ("0.28.0", "A run that asks for the check is refused before any route re"): (
        "new opt-in check; the refusals named are its own"
    ),
    ("0.28.0", "The `nested` strategy no longer rewrites a number it does no"): (
        "the Breaking bullet on the `nested` strategy covers it"
    ),
    ("0.28.0", "`estimate_job` now returns three more fields on `JobEstimate"): (
        "new fields; the estimate is advisory and never raises, gates or changes a route"
    ),
    ("0.28.0", "`expand_policy` now checks the `policy.prohibit` list on eve"): (
        "new package not read by any config yet; the refusals named are its own"
    ),
    ("0.28.0", "`expansion_to_dict` writes the `policy-expansion/v1` explana"): (
        "new writer not called yet; the refusal is its own"
    ),
    ("0.28.0", "`PublicationRequest(vault=VaultBinding(writer, out))` is acc"): (
        "new opt-in binding; the refusals named are its own"
    ),
    ("0.28.0", "A missing NER model is now refused with one message for ever"): (
        "same refusal with one message across surfaces; no run that passed before is refused"
    ),
    ("0.28.0", "`build_fingerprint` now adds one engine-owned `decoy-ner:<su"): (
        "the Breaking bullet on `build_fingerprint` covers it"
    ),
    ("0.28.0", "New package `decoy_engine.config.policy` with the models of "): (
        "new package; the refusals named are its own"
    ),
    ("0.28.0", "`decoy_engine.support` adds `run_probe()`, `probe_status()` "): (
        "new function; the refusals named are its own"
    ),
    ("0.28.0", "`lock/v1` gains an optional `probe` field. `build_runtime_lo"): (
        "new optional field; a lock written without it still reads, and the refusal is for a null value no engine wrote"
    ),
    ("0.28.0", "The Postgres snapshot primitive now shares its session helpe"): (
        "new shape guard on a new snapshot primitive; the refusal is its own"
    ),
    ("0.28.0", "`decoy_engine.profiling` gains `scan-diff/v1`, the drift rul"): (
        "new document; the refusals named are its own"
    ),
    ("0.28.0", "A statistical snapshot with a negative or non-finite weight "): (
        "the Breaking bullet on a negative or non-finite weight or count covers it"
    ),
    ("0.28.0", "`DeclarationRequest.for_validate(config)` reads the header o"): (
        "new constructor; `decoy run` keeps its existing refusal"
    ),
    ("0.28.0", "`decoy_engine.support` adds `build_runtime_lock()`, `Runtime"): (
        "new function and reader; the refusals named are its own"
    ),
    ("0.28.0", "`decoy_engine.keyprovider.is_key_version_label()` is the one"): (
        "new check of an existing label rule; the new reason is raised only by the new lock"
    ),
    ("0.28.0", "The NER hit threshold is now per model (`NER_MIN_RATES`): en"): (
        "the Breaking bullet on an NER model without a calibrated rate covers it"
    ),
    ("0.28.0", "A distribution snapshot may now store a datetime column as y"): (
        "new opt-in v2 form no writer emits yet; the refusal is for a malformed bucket list"
    ),
    ("0.28.0", "A source-hygiene sentry now fails on any MD5 call or `noqa: "): (
        "test-only sentry; the failure is a CI failure, not a consumer-visible one"
    ),
    ("0.28.0", "A relationship whose parent and child tables are both genera"): (
        "relaxation: a relationship between generated tables now runs; the refusal for a mask-table edge is unchanged"
    ),
    ("0.28.0", "The `cli-local-1` evidence payload takes an optional `scan_b"): (
        "new optional payload member and config key; an older reader refusing them is why the CLI writes them only after it pins this engine"
    ),
    ("0.28.0", "`VaultWriter.publish(out)` writes the vault and returns a `V"): (
        "new method; the refusals named are its own"
    ),
    ("0.27.0", "`run_pipeline_isolated` publishes `output_dir` through `publ"): (
        "the Breaking bullet on `run_pipeline_isolated` covers it"
    ),
    ("0.27.0", "Behaviour changes on the isolated route: a target that alrea"): (
        "the Breaking bullet on `run_pipeline_isolated` covers it"
    ),
    ("0.27.0", "`decoy_engine.delivery.resume` gains the two persisted recor"): (
        "new records; the refusals named are the new strict reader's own"
    ),
    ("0.27.0", "`ParquetTransactionalSink.commit()` now publishes through `p"): (
        "the Breaking bullet on the reference sink covers it"
    ),
    ("0.27.0", "`run_fk_out_of_core(temp_dir=...)` now runs in a fresh priva"): (
        "relaxation: a `temp_dir` holding other files is no longer refused"
    ),
    ("0.27.0", "The out-of-core masked-key stager now writes its narrow copy"): (
        "internal staging path; output bytes unchanged, and a value-free error replaces a driver error on a failure path"
    ),
    ("0.27.0", "`connect_duckdb` now spills into a scratch arena directory: "): (
        "internal scratch handling; an unsafe spill directory is refused where it was chmodded, output bytes unchanged"
    ),
    ("0.27.0", "`ParquetTransactionalSink` now moves every call through one "): (
        "the Breaking bullet on the reference sink covers it"
    ),
    ("0.27.0", "The post-scan runs the classifier and spaCy NER detectors a "): (
        "new opt-in detectors; a model that cannot load refuses only a run that names it"
    ),
    ("0.27.0", "`decoy_engine.publication.publish_unit(out, txn, request, ta"): (
        "new function; the refusals named are its own"
    ),
    ("0.27.0", "New package `decoy_engine.publication` with the `decoy-publi"): (
        "new package; the refusals named are its own"
    ),
    ("0.27.0", "The descriptor bytes and the `result_id` input use `decoy_en"): (
        "new descriptor in this release; the refusal is its own"
    ),
    ("0.27.0", "`fileaccess` gains the `publication` stage label. On Linux a"): (
        "new stage label; the failures named are its own"
    ),
    ("0.27.0", "`decoy_engine.profile.FixedWidthLazySource` reads a fixed-wi"): (
        "new source, not on the run path yet; the refusal is its own"
    ),
    ("0.26.0", "`PipelineConfig` validation refuses (`config/target_shared_d"): (
        "Breaking: a config where two declared tables share one target destination is refused"
    ),
    ("0.25.0", "`profiling.starter_config(scan, *, baseline_path, targets, s"): (
        "new builder; `refuses` names what the new `PipelineConfig` check does with the placeholder, covered by the namespace entry in the Breaking list"
    ),
    ("0.25.0", "`contracts.strategy_requirements` now holds the strategy req"): (
        "moves the requirement table; the refusals named are the new `starter_config` function's own"
    ),
    ("0.25.0", '`config.target_identity` is the one definition of "same dest'): (
        "new helper; the refusals named are the new `starter_config` function's own"
    ),
    ("0.25.0", "`post_scan.integrity: true` with regex detectors no longer k"): (
        "relaxation: integrity runs on more routes and `execution_mode: stream` no longer refuses it"
    ),
    ("0.25.0", "A model detector, or `post_scan.ner_findings: fail`, still n"): (
        "unchanged refusal: model detectors and `ner_findings: fail` still need resident values; the retired reason points at the new one"
    ),
    ("0.25.0", "An explicit integrity check is never run unchecked. With `po"): (
        "Breaking: an explicit `post_scan.integrity: true` with a sink the gate cannot read back is refused before any sink is written"
    ),
    ("0.25.0", "The prefix `decoy-set-namespace-` is reserved for the placeh"): (
        "Breaking: a namespace beginning `decoy-set-namespace-` is refused"
    ),
    ("0.25.0", "A run that streams its tables into a `ParquetTransactionalSi"): (
        "guard inside the new staged gate's own re-read: a lazy source that changed between bind and read"
    ),
    ("0.25.0", "`ParquetTransactionalSink.staged_tables()` returns each stag"): (
        "relaxation: an explicit `sequential` or `out_of_core` request that was refused now runs"
    ),
    ("0.25.0", "`run_pipeline` with a `source_loader` and a `tables:` entry "): (
        "Breaking: a table masked through `source_loader` with no `sources:` entry is refused"
    ),
    ("0.25.0", "A second guard runs after the plan is built. A supplied mask"): (
        "Breaking: the same loader-table refusal, as a second guard after the plan is built"
    ),
    ("0.25.0", "Breaking: every digest, HMAC and signature input is now buil"): (
        "Breaking: every digest, HMAC and signature input is built by one canonical writer and several digests change"
    ),
    ("0.25.0", "A YAML date or timestamp, NaN, Infinity or an unpaired surro"): (
        "Breaking: a YAML date or timestamp, NaN, Infinity or an unpaired surrogate in a config is refused at plan compile"
    ),
    ("0.25.0", "Boolean environment flags go through one parser, `decoy_engi"): (
        "Breaking: environment flags read one accepted set and an unknown value raises `EnvFlagError`"
    ),
    ("0.25.0", "`DECOY_ML_DISABLED` used to disable ML only for `1`; it now "): (
        "Breaking: environment flags read one accepted set and an unknown value raises `EnvFlagError`"
    ),
    ("0.24.0", "- Two sentries hold the result: `tests/sentry/profiling/test"): (
        "describes two internal sentries; `raise` names a source raise site, not a consumer-visible failure"
    ),
    ("0.24.0", "The gate blocks wherever it can read the output back: the re"): (
        "the sentence says no run that succeeded before is refused for the deferred routes; the gate's own withholding is the first paragraph of this entry"
    ),
    ("0.24.0", "A relationship whose parent table is generated treats the or"): (
        "narrows the gate: inherited and quarantined orphans no longer withhold a run; only a new orphan or a key-type mismatch the run introduced does"
    ),
    ("0.24.0", "A `formula` that reads a plain `sequence`, a `pyint` or `pyf"): (
        "Breaking: a generate `formula` reads a plain `sequence`, a numeric faker column and a numeric column with nulls as numbers; text use is refused at compile"
    ),
    ("0.24.0", "On a column that has to be compared as text, equal numbers n"): (
        "post-scan findings only: equal numbers can add a finding, never hide one, and nothing is refused"
    ),
    ("0.24.0", "A `derived` column that reads another column-level `derived`"): (
        "relaxation: a chained `derived` column that used to be refused is accepted; the remaining refusals are unchanged"
    ),
    ("0.24.0", "`compile_plan` and `run_config_only_checks` refuse a column "): (
        "Breaking: a column that leaves out a setting its strategy needs is refused at validation and compile"
    ),
    ("0.24.0", "`run_config_only_checks` (and so `decoy validate`) now also "): (
        "validate now raises the code `compile_plan` already raised for the same config, so the run failed there before"
    ),
    ("0.24.0", "A seeded categorical or non-deterministic faker column under"): (
        "relaxation: a `--chunked` run on `large_string` text columns that was refused now runs"
    ),
    ("0.24.0", "A statistical `snapshot_file` holding a byte that is not val"): (
        "error code and exit code change only; a snapshot with a non-UTF-8 byte already failed validate and run"
    ),
    ("0.24.0", "`derived` and `formula` now treat `Decimal('NaN')`, numpy Na"): (
        "Breaking: `derived` and `formula` treat NaN-like and NaT values as missing and write a null cell"
    ),
    ("0.24.0", "- Breaking, pre-GA, hard cut: `tokenize` derives each token "): (
        "Breaking: a vault writer is refused with a sink or a chunked entry, a `TokenVaultWriter` needs `derivation_scope`, tokenize output changes, and an existing vault file is refused"
    ),
    ("0.24.0", "- Breaking, pre-GA: boundary rule B0. A file-vault `vault_wr"): (
        "Breaking: a vault writer is refused with a sink or a chunked entry, a `TokenVaultWriter` needs `derivation_scope`, tokenize output changes, and an existing vault file is refused"
    ),
    ("0.24.0", "- Breaking, pre-GA: the file vault is published privately, d"): (
        "Breaking: a vault writer is refused with a sink or a chunked entry, a `TokenVaultWriter` needs `derivation_scope`, tokenize output changes, and an existing vault file is refused"
    ),
    ("0.23.0", "`decoy_engine.connectors` exports `S3ObjectStore`, `ObjectSt"): (
        "new classes; the match is `rejected` as a put_if result name, not a refusal"
    ),
    ("0.23.0", "- `VaultWriter`, `load_vault` and the run-entry key-match gu"): (
        "Breaking: a vault opens and writes only under the 32-byte mask root"
    ),
    ("0.23.0", "- `vault_writer_for_config` never keys a vault on `job_seed`"): (
        "Breaking: a vault opens and writes only under the 32-byte mask root"
    ),
    ("0.23.0", "A bound iterator (`bind_iterator`) now runs every step, incl"): (
        "Breaking: a bound iterator runs in a private context copied when it was bound"
    ),
    ("0.23.0", "A generate column can say how its values are printed with `o"): (
        "new opt-in key: the refusals apply only to a column that sets `output_type`"
    ),
    ("0.23.0", "A relationship whose parent table is generated is refused wi"): (
        "Breaking: a generated relationship parent whose key is not provably unique is refused"
    ),
    ("0.23.0", "Four reasons in the `decoy` namespace, all pending release: "): (
        "new reason codes and a new delivery input check; no existing call changes"
    ),
    ("0.23.0", "On Linux and macOS, every directory the engine creates on an"): (
        "retry refusal for a directory left unopenable by a crash under a restrictive umask; no change for a normal run"
    ),
    ("0.23.0", "Plan only, no code change. `docs/plans/2026-10-30-f22-public"): (
        "plan only, no code change; the refusals described are the planned publication guarantee"
    ),
    ("0.23.0", "The `fpe` strategy reported two failures under codes the rea"): (
        "the same two failures now carry registered codes; which inputs fail is unchanged"
    ),
    ("0.23.0", "The declaration gate refuses a column the config declares fo"): (
        "Breaking: a column declared for a mask table but missing from the source is refused"
    ),
    ("0.23.0", "The entries that mask without running the post-scan (`run_se"): (
        "Breaking: the mask entries that run no post-scan refuse a model post-scan config"
    ),
    ("0.23.0", "The file is read once at compile time and its bytes are stor"): (
        "new `lookup` type: the refusal applies only to a plan that carries a lookup column"
    ),
    ("0.23.0", "The local record library's `evidence` payload (`cli-local-1`"): (
        "new optional key pair; the reader refuses only a half pair, which no earlier writer produced"
    ),
    ("0.23.0", "The post-scan report's `fk_preservation` findings now come f"): (
        "Breaking: one orphan the run introduced now fails at any table size"
    ),
    ("0.23.0", "The shared staging writer now raises `out_of_core_temp_disk_"): (
        "Breaking: a full scratch disk during staging raises a code in CAPACITY_EXCLUSIONS"
    ),
    ("0.23.0", "What a caller has to do: build a vault writer from an admitt"): (
        "Breaking: a vault opens and writes only under the 32-byte mask root"
    ),
    ("0.23.0", "`ConnectorError` takes a keyword `kind`, one of `access_deni"): (
        "Breaking: S3 and GCS connector errors carry fixed text and a `kind`"
    ),
    ("0.23.0", "`config.post_scan_gate_applies(config)` is the one decision "): (
        "new gate core; no route calls it yet, so no existing run is refused"
    ),
    ("0.23.0", "`declared_casting` gains the `boolean/text/v1` format (gener"): (
        "new opt-in cast format: a config that does not declare it is unchanged"
    ),
    ("0.23.0", "`decoy_engine.fileaccess` exports `ScratchArena`, an A-4 `St"): (
        "new class; no engine route uses it yet, so no existing run is refused"
    ),
    ("0.23.0", "`decoy_engine.run_result` exports `RunResultCollector`, a pr"): (
        "new class; the match is the sentence saying it never raises"
    ),
    ("0.23.0", "`decoy_engine.subset` gains `sample_request(config, *, rows,"): (
        "new function and optional fields; refusals reach only a caller that asks for a sample"
    ),
    ("0.23.0", "`decoy_engine.subset` gains `select_subset(request, inputs, "): (
        "new function; standalone subsetting refuses what it refused before"
    ),
    ("0.23.0", "`decoy_engine.verification.canary.scan_canary_artifacts` sca"): (
        "new function; its refusals reach only new callers"
    ),
    ("0.23.0", "`decoy_engine.verification.postmask` gains `post_scan_verdic"): (
        "new function; the loader check refuses only a batch wider than its declared type, a new input"
    ),
    ("0.23.0", "`derived` expressions accept `if(condition, value, other)`, "): (
        "new syntax; a missing column in an unchosen branch is refused as it was in other branches"
    ),
    ("0.23.0", "`generate_option_catalog()` lists `derived_aggregate`'s `op`"): (
        "catalog listing only; config parse is unchanged"
    ),
    ("0.23.0", "`plan_delivery` now plans every declared table whose target "): (
        "callers pass an outcome per deliverable table; the change removes a raise (s3 and gcs outcomes) rather than adding one"
    ),
    ("0.23.0", "`profile_source`, `run_pipeline` and `run_pipeline_isolated`"): (
        "Breaking: a source column or table the config does not declare is refused before any row is read"
    ),
    ("0.23.0", "`run_mask_pipeline_chunked`, `run_mask_chunked` and `run_nat"): (
        "Breaking: the three chunked entries refuse an undeclared table or column"
    ),
    ("0.23.0", "`run_pipeline` now applies a `subset:` block: it selects the"): (
        "new capability: a config with a `subset:` block used to be refused and now runs"
    ),
    ("0.23.0", "`runtime/out_of_core_reorder_disk_budget_too_small` is a new"): (
        "Breaking: the reorder disk case raises the new code, in CAPACITY_EXCLUSIONS"
    ),
    ("0.23.0", "`scikit-learn==1.7.2` and `lightgbm==4.6.0` moved from the `"): (
        "Breaking: the `ml` extra is removed; the match says a missing library does not raise"
    ),
    ("0.23.0", "`scripts/release/stamp_release.py` now stamps the registry i"): (
        "release tooling only; it refuses a tag, not a runtime call"
    ),
    ("0.23.0", "`type: lookup` draws each row's value from a list kept in a "): (
        "new `lookup` type: the refusals apply only to the new type"
    ),
    ("0.22.0", "`type: distribution` with `family: uniform` and `low`, `high"): (
        "new feature: the family and key refusals apply only to the new distribution type"
    ),
    ("0.22.0", "`run_config_only_checks` and `compile_plan` now call one che"): (
        "Breaking: a generate column that fails the per-type checks now fails at validate and run"
    ),
    ("0.22.0", "A `formula` that uses syntax the runtime evaluator cannot ru"): (
        "Breaking: a formula with an unknown name now fails at validate; the unevaluable-syntax "
        "case used to generate a column of nulls"
    ),
    ("0.21.0", "Generation now raises `warning.generation_condition_parent_u"): (
        "new warning record; generated bytes do not change"
    ),
    ("0.21.0", "The generation fidelity gate now hands a structured `Quality"): (
        "new warning channel and a stricter warn trigger; nothing is refused"
    ),
    ("0.21.0", "`decoy_engine.generation.generation_order(config)` returns e"): (
        "new function; output order only, per-table bytes unchanged, and the bad "
        "reference_table error keeps its ValueError type"
    ),
    ("0.21.0", "`contingency_top_k` on `compute_distribution_snapshot` and `"): (
        "Breaking: contingency_top_k outside 1..1000 or a bool is refused"
    ),
    ("0.21.0", "A cap above the default is refused in a plain snapshot (`inc"): (
        "Breaking: an over-default cap on a non-categorical joint is refused in a plain snapshot"
    ),
    ("0.20.0", "A `reference` column with `distribution: fitted` now has its"): (
        "new feature: the refusals apply only to a fitted reference column, new in this release"
    ),
    ("0.20.0", "`decoy_engine.detect_usable_cpus(*, fs_root=None, affinity=N"): (
        "new function; it raises only for new callers"
    ),
    ("0.20.0", '`run_pipeline(execution_mode="stream")` means "must stream".'): (
        "new opt-in mode: only `stream` refuses; `auto` routing is unchanged"
    ),
    ("0.20.0", "A `type: statistical` column whose snapshot carries a `cell_"): (
        "new snapshot block: a snapshot without it generates byte-identical output"
    ),
    ("0.20.0", "Registry 1.17.0 adds four identities for GEN-UNIQUE: `config"): (
        "new reason identities; nothing raises them in this entry"
    ),
    ("0.20.0", "Registry 1.16.0 adds one `plan` identity, `statistical_cell_"): (
        "new reason identity; nothing raises it in this entry"
    ),
    ("0.20.0", "A generate column now accepts only the option keys its `type"): (
        "Breaking: unknown or malformed generate options are refused"
    ),
    ("0.20.0", "Pre-GA hard change: a config that carried an unknown or malf"): (
        "Breaking: unknown or malformed generate options are refused"
    ),
    ("0.20.0", "A pipeline with `global_settings.dp` now refuses a `type: re"): (
        "Breaking: DP refuses a fitted reference column"
    ),
    ("0.20.0", "`PipelineConfig` accepts an optional top-level `name:`. It i"): (
        "new optional key: a config without `name:` dumps and hashes as before"
    ),
    ("0.20.0", "`run_pipeline(..., quarantine_path=None)` takes the path the"): (
        "new keyword with a default; only a bad value is refused"
    ),
    ("0.20.0", "`decoy_engine.profile.profile_relationships_from_config(rela"): (
        "new function; its refusals reach only new callers"
    ),
    ("0.20.0", "A generate run that keeps its output in memory is now refuse"): (
        "Breaking: an in-memory generate run over capacity is refused"
    ),
    ("0.20.0", "Generation reads that marker. A `type: statistical` column t"): (
        "only snapshots fit with the new redaction marker; an older one loads as before"
    ),
    ("0.20.0", "`decoy_engine.quality.check_dp_fit_request(column_schema, *,"): (
        "new function; it raises only for new callers"
    ),
    ("0.20.0", "The out-of-core spill root and its subdirectories, the isola"): (
        "Breaking: a caller-named scratch dir that is unsafe is refused (scratch_unsafe)"
    ),
    ("0.20.0", "`scan_sources(sources, *, tables=None, sample_rows=10_000, s"): (
        "new function; its refusals reach only new callers"
    ),
    ("0.20.0", "- `decoy_engine.parse_pipeline_config(raw)` is the one route"): (
        "error type and text only; the same configs are refused"
    ),
    ("0.20.0", "- Validator text is shown only for the new `ConfigRuleError`"): (
        "error text only; the same configs are refused"
    ),
    ("0.20.0", "- A per-row `derived` failure no longer echoes the cell valu"): (
        "error text only; the same rows fail"
    ),
    ("0.20.0", "- A source table with duplicate field names (caller Arrow ta"): (
        "Breaking: duplicate source field names are refused"
    ),
    ("0.20.0", "- `run_discovery_sql`: `DiscoverySqlError` no longer include"): (
        "error text and class only; the same queries fail"
    ),
    ("0.20.0", "`pre_scan.detectors` and `post_scan.detectors` choose betwee"): (
        "new optional config keys; a config without them dumps and hashes as before"
    ),
    ("0.20.0", "Behavior change: the local protected quarantine arena goes t"): (
        "Breaking: the quarantine arena goes through the allocator"
    ),
    ("0.19.0", "A column can now declare `logical_type`, `parse_format`, `se"): (
        "new opt-in feature: a route refuses only a job that declares casting, "
        "a config that does not is unchanged (PLAN_VERSION is in the Breaking list)"
    ),
    ("0.19.0", "`decoy_engine.read_csv_source(path, dialect, *, table, dtype"): (
        "Breaking: a column_names that is not a list or tuple of strings is refused"
    ),
    ("0.18.0", "- Output: versus 3.10 output, at least one threshold moves i"): (
        "Breaking: weighted categorical masking moves masked output"
    ),
    ("0.18.0", "- Weights must be `int`, a numpy integer, `float` or numpy `"): (
        "Breaking: weighted categorical masking (refused weight types)"
    ),
    ("0.18.0", "- Error text: a refused FK key, and a failed FK chunk cast, "): (
        "error text only; the refusal itself is the Breaking FK key bullet"
    ),
    ("0.18.0", "- A `file:` mask secret is read through the installed file-a"): (
        "Breaking: a `file:` mask secret must be owner-only"
    ),
    ("0.18.0", "- Under an installed policy, an explicit `file_access=` (and"): (
        "Breaking: the 42 file-access entry points bullet"
    ),
    ("0.18.0", "- `secret_providers.parse_ref` refuses with no cause or cont"): (
        "exception chaining only; the same inputs are refused as in 0.17.0"
    ),
    ("0.18.0", '- `build_profile_source` names "the value at <position>" ins'): (
        "error text only; the same inputs are refused as in 0.17.0"
    ),
    ("0.18.0", "`write_fixed_width`, `estimate_job`, `compile_pinned_plan`, "): (
        "refusals apply only under an installed file-access policy, new in 0.18.0; "
        "Breaking: the 42 file-access entry points bullet"
    ),
    ("0.18.0", "With no policy argument the engine behaves as before: paths,"): (
        "states that nothing changes without a policy"
    ),
    ("0.18.0", "- A bare `joint_mask.reference` name must be one of the ship"): (
        "Breaking: a bare `joint_mask.reference` name must be a shipped table"
    ),
    ("0.18.0", "Smaller changes under the same program: the three unused hel"): (
        "internal/ helpers are not public; write_jsonl_staged is a Breaking bullet; the "
        "FileAccessUnavailable refusals apply only under a policy, new in 0.18.0"
    ),
    ("0.18.0", "- A shipped corpus name resolves only if it is a registry ke"): (
        "Breaking: a shipped code-set corpus name must be a registered corpus"
    ),
    ("0.18.0", "- Under a policy other than the ambient one, no engine error"): (
        "error text under a policy only, new in 0.18.0"
    ),
    ("0.18.0", "- Under such a policy every handler that translates, stores "): (
        "exception class under a policy only, new in 0.18.0"
    ),
    ("0.17.0", "`pyproject.toml` `[project].version` is the single source of"): (
        "release tooling (cut-release.sh refusals), not a consumer surface"
    ),
    ("0.17.0", "The reason registry ships at `registry_version` 1.1.0 (891 i"): (
        "a repository test that fails, not a consumer surface"
    ),
    ("0.17.0", "`type` is added to the frozen `RESERVED_NAMES` of the `when`"): (
        "Breaking: `when:` grammar, `type` is a reserved name"
    ),
    ("0.17.0", "- Pipeline config `version: 2` is required (`version: 1` is "): (
        "Breaking: pipeline config `version: 2` is required"
    ),
}


def _entries_outside_breaking(section: str) -> list[str] | None:
    """Normalized entries (bullets and paragraphs) outside the Breaking list, or None when the
    release has no Breaking list."""
    subs = list(_SUBSECTION.finditer(section))
    if not any(s.group(1).startswith(_BREAKING) for s in subs):
        return None
    out: list[str] = []
    for i, sub in enumerate(subs):
        if sub.group(1).startswith(_BREAKING):
            continue
        body = section[sub.end() : subs[i + 1].start() if i + 1 < len(subs) else len(section)]
        for entry in re.split(r"\n(?=- )|\n\s*\n", body):
            normalized = " ".join(entry.split())
            if normalized:
                out.append(normalized)
    return out


def _untriaged_and_stale(text: str) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    seen: set[tuple[str, str]] = set()
    untriaged: list[tuple[str, str]] = []
    for version, section in _releases(text):
        entries = _entries_outside_breaking(section)
        for entry in entries or []:
            if not _BREAK_WORDS.search(entry):
                continue
            key = (version, entry[:_KEY_CHARS])
            seen.add(key)
            if key not in TRIAGED:
                untriaged.append(key)
    return untriaged, sorted(set(TRIAGED) - seen)


def test_every_break_phrase_outside_the_breaking_list_is_triaged() -> None:
    untriaged, _stale = _untriaged_and_stale(CHANGELOG.read_text(encoding="utf-8"))
    assert not untriaged, (
        "entries that say something now fails, is refused or raises sit outside their release's "
        "Breaking list: add the break to that list, then key the entry in TRIAGED with the reason "
        f"it is covered: {untriaged}"
    )


def test_no_triage_key_is_stale() -> None:
    _untriaged, stale = _untriaged_and_stale(CHANGELOG.read_text(encoding="utf-8"))
    assert not stale, f"TRIAGED keys that match no entry any more; remove them: {stale}"


def test_released_sections_match_their_pins() -> None:
    releases = _releases(CHANGELOG.read_text(encoding="utf-8"))
    actual = {version: _digest(section) for version, section in releases[1:]}
    pinned = json.loads(PINS.read_text(encoding="utf-8"))
    missing = sorted(set(actual) - set(pinned))
    changed = sorted(v for v in actual if v in pinned and pinned[v] != actual[v])
    gone = sorted(set(pinned) - set(actual))
    assert not (missing or changed or gone), (
        "a released CHANGELOG section changed or lost its pin. A change made after a release "
        "belongs in the newest section; a correction to an old entry updates "
        f"{PINS.relative_to(ROOT)} in the same diff. missing={missing} changed={changed} "
        f"gone={gone}"
    )


def test_the_ratchet_catches_a_break_filed_outside_the_list() -> None:
    text = CHANGELOG.read_text(encoding="utf-8")
    # A patch release may carry no Breaking list; the ratchet only reads releases that do.
    newest = next(v for v, sec in _releases(text) if _entries_outside_breaking(sec) is not None)
    marker = f"## [{newest}]"
    head, tail = text.split(marker, 1)
    planted = "\n### Changed (planted)\n\n- A planted option now fails with `planted_code`.\n"
    first_sub = tail.index("\n### ")
    mutated = head + marker + tail[:first_sub] + planted + tail[first_sub:]
    untriaged, _ = _untriaged_and_stale(mutated)
    assert (newest, "- A planted option now fails with `planted_code`.") in untriaged


def test_the_pins_catch_an_entry_filed_under_an_old_release() -> None:
    text = CHANGELOG.read_text(encoding="utf-8")
    old_version, old_section = _releases(text)[-1]
    mutated = text.replace(old_section, old_section + "\n- filed late\n", 1)
    actual = {v: _digest(s) for v, s in _releases(mutated)[1:]}
    pinned = json.loads(PINS.read_text(encoding="utf-8"))
    assert actual[old_version] != pinned[old_version]


def test_editing_the_link_footer_moves_no_pin() -> None:
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    edited = text.rstrip("\n") + "\n[0.0.1]: https://example.invalid/moved\n"
    before = {v: _digest(s) for v, s in _releases(text)}
    after = {v: _digest(s) for v, s in _releases(edited)}
    assert before == after


def test_a_reference_inside_the_oldest_section_stays_in_its_digest() -> None:
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    oldest = _releases(text)[-1][0]
    head, sep, tail = text.partition(f"## [{oldest}]")
    assert sep
    body_end = tail.index("\n\n") + 2
    inner = tail[:body_end] + "[ref]: https://example.invalid/x\n\nmore text\n\n" + tail[body_end:]
    edited = head + sep + inner
    section = dict(_releases(edited))[oldest]
    assert "more text" in section
    assert "[ref]: https://example.invalid/x" in section
