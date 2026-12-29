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
