Status: planned

# DATE-FORMAT-RULES: what a `date_format` writes for `date_shift` and `bucket_perturb`

Date: 2026-12-26. Base: engine `origin/main` `83d44ff54` with slice A (day bounds) of OPTION-VALUE-RULES landed on it (section 10).

Roadmap row: DATE-FORMAT-RULES, for release 0.1.0 (engine only). The pre-GA rule applies: a new refusal needs no migration and replaced behavior is deleted.

Rules consulted: engine repository rules (validation never mutates, land the assertion test first, library code does not know its callers, module size, pre-GA hard delete, use established methodology), dev-rules `development-loop.md`, `risk-and-exceptions.md`, `proportionality.md`, `reuse-first.md`, `cross-cutting-concerns.md`, `testing.md`, `api-and-compatibility.md`, `documentation.md`.

Anchors: a path with no prefix is under the engine `src/decoy_engine/`. `CLI:` is the CLI repo. Line numbers are at the base commit; the lines named in sections 4 and 5 are the same with and without slice A.

Risk: R2 (new refusals, refusal text, every reader of the option on the run path). One slice.

Design in one paragraph: `date_shift` and `bucket_perturb` read each value with `date_format` and write the moved date back with the same format. One function, `date_format_problem` in `transforms/dates/_format_rule.py`, judges a format for both strategies, and plan compile and the handlers ask it. It refuses (1) a week form the parser refuses, for both strategies; (2) for `date_shift`, a format that does not write a full date; (3) for `bucket_perturb`, a format too coarse for its bucket.

## 1. Goal and the rules

Goal: every public entry refuses, before a source is read, a `date_shift` or `bucket_perturb` `date_format` outside the rules below. A compile-stage refusal carries a registered reason code and a position that names the table, the column and `date_format`, never a value. A handler reached without compile refuses the same formats with its existing runtime code.

The rules judge the format text. They apply to a column and to a `nested` child, and to every column type.

### 1.1 Words

A format is read as its strftime directives; `%%` is a literal percent and literal text is ignored.

| Word | Directives |
|---|---|
| year | `%Y`, `%y`; `%G` in the ISO form |
| month | `%m`, `%b`, `%B` |
| day of month | `%d` |
| day of year | `%j` |
| weekday | `%a`, `%A`, `%w`, `%u` |
| week number | `%U`, `%W` |
| ISO form | `%G` with `%V` and a weekday |
| whole date | `%x`, `%c` |
| a day | `%d`, `%j`, a weekday or a whole date |

`%y` is a year for these rules.

### 1.2 Rule R: week forms

Both strategies refuse a week form that the parser (`pandas.to_datetime(format=...)`) refuses:

1. `%U` or `%W` without a year (`%Y` or `%y`) and one of the weekdays `%a`, `%A`, `%w`. Refused: `%Y-W%W`, `%U %w %a`, `%Y %U %u` (the parser does not pair a week number with `%u`). Accepted: `%Y-W%W-%w`, `%Y-W%U-%a`.
2. In a format without `%U` and `%W`: `%G` or `%V` outside the ISO form, or the ISO form beside `%Y` or `%j`. Refused: `%G-%m-%d`, `%G-W%V`, `%Y-W%V-%u`, `%G-%j`. Accepted: `%G-W%V-%u`, `%G-W%V-%a`.

A format that satisfies clause 1 is accepted with `%G` or `%V` beside its week number (`%Y %G %U %a`, `%Y %U %V %a`): the parser accepts it, and clause 2 does not judge it.

A weekday beside a calendar date (`%a %d %b %Y`) is accepted.

Rule R judges week forms only. Section 2 names the parser refusals it leaves out.

### 1.3 Rule 1: `date_shift` writes a full date

`date_shift` moves a date by days. Its `date_format` writes a year and a day of that year:

| The format holds | Verdict |
|---|---|
| `%x` or `%c` | accepted |
| a year and `%j` | accepted |
| a year, a month and `%d` | accepted |
| a year, a week number and a weekday (`%a`, `%A`, `%w`) | accepted |
| the ISO form | accepted |
| a year and a month, no day (`%Y-%m`, `%B %Y`, `%m/%Y`, `%b %y`) | refused |
| a year only (`%Y`, `%y`) | refused |
| no year (`%m-%d`, `%d`, `%j`, `%a`) | refused |
| a year and `%d`, no month (`%Y %d`) | refused |
| a year and a weekday, no week (`%Y %a`) | refused |

Time, fraction and zone directives beside a full date are accepted (`%Y-%m-%d %H:%M`, `%Y-%m-%dT%H:%M:%S%z`).

### 1.4 Rule 2: `bucket_perturb` needs a format fine enough for its bucket

`bucket_perturb` draws a date inside the bucket of the source date: an ISO week (Monday to Sunday), a calendar month or a calendar quarter. A `week` or `month` bucket needs a format that writes a day. A `quarter` bucket needs a format that writes a month or a day. A format that writes only a year is refused with every bucket.

| The format writes | `week` | `month` | `quarter` |
|---|---|---|---|
| a day: `%d`, `%j`, a weekday, `%x` or `%c` | accepted | accepted | accepted |
| a month and no day (`%Y-%m`, `%B %Y`, `%m/%Y`, `%m`) | refused | refused | accepted |
| a year only (`%Y`, `%y`) | refused | refused | refused |

- A week number without a weekday (`%G-W%V`, `%Y-W%W`) is refused with every bucket by Rule R.
- A format without a year is judged by the same table (`%m-%d` and `%d` are accepted with every bucket; `%m` is accepted with `quarter` only).
- A missing `bucket` is read as `month`, as the handlers read it.
- A `bucket` outside the three names keeps its own refusal (`runtime.bucket_perturb_invalid_config`). The format beside it is judged by Rule R and by the year-only line.

### 1.5 What this row promises

1. `run_config_only_checks`, `compile_plan`, `run_pipeline` (every execution mode) and `run_mask_chunked` refuse a `date_shift` format outside Rule R or Rule 1 with `plan.date_shift_date_format_unsupported`, and a `bucket_perturb` format outside Rule R or Rule 2 with `plan.bucket_perturb_date_format_unsupported`, for a column and for a `nested` child. The two chunked entries refuse a `nested` column as not chunk safe.
2. The `date_shift` handler refuses the same formats on a text column when called without compile (`runtime.date_shift_requires_date_format`). The `bucket_perturb` handlers (in-memory, out-of-core) refuse them with `runtime.bucket_perturb_invalid_config`, and native admission declines them with `route.date_shift_requires_date_format` and `route.bucket_perturb_date_format_unsupported`.
3. A config the rules accept gets the output bytes it gets at the base commit. The pins are the existing suites, which pass apart from the rows of section 9: `tests/vectors/date_shift_kat.json`, `tests/parity/date_range/`, `tests/native/test_chunked_date_shift_parity.py`, `tests/parity/test_phase_d_d1b1_bucket_baseline.py`.
4. The rules agree with the parser on every set of one to four date directives, in the three statements of test D4.
5. A refusal text names the rule. It holds no cell, and no part of the config beyond a single unsupported directive letter (existing) and the bucket name `week` or `month` in the Rule 2 month text.
6. The rule has one owner. No caller holds a second list of directives for it.

## 2. Non-goals

- The two-digit year. `%y` counts as a year. The size of a window is the subject of slice A of OPTION-VALUE-RULES.
- A format that names one field twice (`%Y-%m-%d %Y`, `%H %H`, `%Y %c`, `%x %d`) or holds `%z` beside `%Z`. This row adds no compile rule for it, and promise 4 does not cover it.
- A rule for a text value that does not parse, or for February 29 under a format without a year. Both stay row errors.
- A format for `windowed_date`, `text_mask` or a declared parse `format:` (section 4.2).
- A compile-stage check of the `bucket` name.
- A route decline for `date_shift` (section 4.1).
- Reading a typed column's shape to skip the rule. The format text is judged wherever it is written, as `mixed` and `%H:%M` are today.
- A locale other than C for `%x` and `%c`.
- Any CLI behaviour change.
- A year written twice through different letters is outside this row.

## 3. Established solutions

- Python `datetime`, "strftime() and strptime() Behavior" (docs.python.org/3/library/datetime.html). Note 7: "When used with the `strptime()` method, `%U` and `%W` are only used in calculations when the day of the week and the calendar year (`%Y`) are specified." Note 8: "Similar to `%U` and `%W`, `%V` is only used in calculations when the day of the week and the ISO year (`%G`) are specified in a `strptime()` format string. Also note that `%G` and `%Y` are not interchangeable." The two clauses of Rule R are these notes.
- The same page, Note 10: "When parsing a month and day using `strptime()`, always include a year in the format." and "Changed in version 3.15: Using `%d` without a year now raises `ValueError`." Rule 1 asks for the year for the same reason: a date moved by days needs one.
- pandas 2.3.3 `to_datetime(format=...)`, the parser both strategies call. Its messages for the forms of Rule R: "Cannot use '%W' or '%U' without day and year", "ISO year directive '%G' must be used with the ISO week directive '%V' and a weekday directive", "ISO week directive '%V' is incompatible with the year directive '%Y'", "Day of the year directive '%j' is not compatible with ISO year directive '%G'".
- `transforms/bucket_perturb.py` already names its method: temporal generalization, where dates in one bucket are not told apart at the bucket's level (its docstring cites Sweeney 2002). Rule 2 asks for a format finer than the bucket, so the generalization is the bucket's and not the format's.
- In-repo precedents: `transforms/dates/_format_rule.py` (one rule, asked by compile and the handlers), `plan/_checks_bucket_perturb.py` (compile plus handler backstop), `_config_text.config_refusal` (refusal text without values).

## 4. Where the work sits

### 4.1 Callers of `date_format_problem`

| Caller | Line | Asks for | Stage |
|---|---|---|---|
| `plan/_checks_date_shift.py` `check_date_shift_window` | 311 | `date_shift`, column and nested child | compile, both entry points |
| `plan/_checks_bucket_perturb.py` `_reject_if_unwritable` | 39 | `bucket_perturb`, column and nested child | compile, both entry points |
| `execution/_strategies/_date_shift.py` `_required_format` | 117 | `date_shift` text column | handler (in-memory, chunked, nested) |
| `transforms/bucket_perturb.py` `validate_bucket_perturb_config` | 323 | `bucket_perturb` | handler: `execution/_strategies/_bucket_perturb.py:61`, `execution/out_of_core/_mask_group_c.py:454`, `:531` |
| `execution/native/_operator_config_rejections.py` `bucket_perturb_config_rejection` | 128 | `bucket_perturb` | native admission: `execution/native/_plan.py:356`, `execution/native/_requirements.py:515`, `execution/out_of_core/_bucket_native.py:68`, `execution/_chunked_bucket_perturb.py:252` |

The four entries of promise 1 compile before native admission. This row adds no route decline (section 2).

### 4.2 Other readers of a date format

| Reader | Rule applies | Why |
|---|---|---|
| `transforms/date_preserve.py` (`preserve_values`) | through its strategy | it reads the `date_format` of the same `date_shift` or `bucket_perturb` column, which the strategy's check has judged; it keeps its own refusal of `%f` and `%Z` |
| `transforms/windowed_date.py` | no | it reads no `date_format`; a mask column writes ISO dates |
| `transforms/text_mask.py` | no | it has no `date_format` option; each span's format is detected from the span |
| declared parse `format:` (`config/_declared_casting.py`) | no | it parses a column into a typed date and writes no text with it; `plan/_checks_declared_casting.py` owns its grammar |
| generate side (`generation/kinds/_output_type.py`) | no | it reads the declared `format:` for the output type |
| relationship date checks (`child_format`, `window_start_format`) | no | they parse for comparison and write nothing |
| starter and recommendations (`profiling/_starter_config.py`, `detection/detectors.py:246`) | accepted by construction | the twelve detector formats are full dates (test D9) |

### 4.3 Reused

`PlanCompileError` and the two existing plan codes; `config_refusal` for the `date_shift` text; `StrategyError` with the two existing runtime codes; the route decline `bucket_perturb_date_format_unsupported`. No new reason identity.

## 5. Design

### 5.1 `transforms/dates/_format_rule.py`

`date_format_problem(date_format, *, bucket) -> str | None`. `bucket` is required and has no default: `None` for `date_shift`, the bucket name for `bucket_perturb`. A caller cannot ask the rule without saying which strategy it asks for.

1. Scan (existing): not a string, a dangling `%`, an unknown directive, no date directive.
2. `_week_form_problem`: Rule R, on the set of directives.
3. `_resolution_problem`: Rule 1 when `bucket is None`, else Rule 2. A format that passed step 2 and holds a week number has its year and weekday, so a week number counts as a day of the year.

The module stays free of pandas: the rule is a table of directives, and test D4 holds it to the parser.

### 5.2 Call sites

| Site | Passes |
|---|---|
| `plan/_checks_date_shift.py:311`, `execution/_strategies/_date_shift.py:117` | `bucket=None` |
| `plan/_checks_bucket_perturb.py:39` | `bucket=str(provider_config.get("bucket", "month"))`, the handlers' reading |
| `transforms/bucket_perturb.py:323` | `bucket=bucket`, already validated above it |
| `execution/native/_operator_config_rejections.py:128` | `bucket=bucket`, already resolved above it |

### 5.3 Refusal text

| Problem | Text (followed by "Use a concrete pattern such as %Y-%m-%d.") |
|---|---|
| `%U`, `%W` | "date_format uses the week number %U or %W, which the parser accepts only with a year (%Y or %y) and a weekday (%a, %A or %w)." |
| `%G`, `%V` | "date_format uses the ISO year %G or ISO week %V in a form the parser refuses: they need each other and a weekday (%a, %A, %w or %u), without %Y or %j." |
| Rule 1 | "date_format must write a full date: a year, and a day of that year (%j, a month with %d, or a week number with a weekday)." |
| Rule 2, no month and no day, every bucket | "date_format writes neither a month nor a day; bucket_perturb needs a format that writes a day (%d, %j or a weekday), or at least a month for a quarter bucket." |
| Rule 2, a month and no day, `week` or `month` | "date_format writes a month and no day; a week bucket needs a format that writes a day (%d, %j or a weekday)." with the bucket's own name, `week` or `month` |

Each text is true for every bucket it is raised with: the year-only text names both needs, and the month text names the bucket of the config.

The `bucket_perturb` compile refusal carries the problem text. The `date_shift` compile refusal is built by `config_refusal` with one hint for every `date_shift` problem; the hint becomes "date_format must be a strftime pattern the parser accepts that writes a full date, such as %Y-%m-%d.", which names both the scan and Rule R ("the parser accepts") and Rule 1 ("writes a full date"). The two handler texts are fixed and stay as they are.

### 5.4 Reason codes

| Code | New | Stage | Raised when |
|---|---|---|---|
| `plan.date_shift_date_format_unsupported` | no | compile | a `date_shift` format breaks the scan, Rule R or Rule 1 |
| `plan.bucket_perturb_date_format_unsupported` | no | compile | a `bucket_perturb` format breaks the scan, Rule R or Rule 2 |
| `runtime.date_shift_requires_date_format` | no | handler | the same `date_shift` formats, without compile |
| `runtime.bucket_perturb_invalid_config` | no | handler | the same `bucket_perturb` formats, without compile |
| `route.date_shift_requires_date_format` | no | native admission | the same `date_shift` formats |
| `route.bucket_perturb_date_format_unsupported` | no | native admission | the same `bucket_perturb` formats |

No identity is added, so no registry version, fixture or `docs/reasons.md` line moves.

Compatibility contract: one dated paragraph in `docs/compatibility-contract.md`, "Pre-GA refusal added (date formats, DATE-FORMAT-RULES, 2026-12-26)", placed before the 2026-11-20 `DATE-SHIFT-FORMAT` paragraph. It states the three rules, the five codes and the configs to re-check. It names what it replaces: of the formats that `docs/plans/2026-10-07-bucket-perturb-format-guard.md` lists under "Compile cleanly", the entries `%Y`, `100%% %Y`, `%%%Y` and `%%Q %Y` are refused and the other entries stay accepted; that plan's line "`%Y` written back is year-only. That is intended behavior." is replaced with them. It states the change class: "A config the rules accept keeps its output (class A, section 4.7); the refusal takes no class of that table." The 2026-10-07 plan is a built record and keeps its text.

### 5.5 Public names

| Name | Module | Kind |
|---|---|---|
| `date_format_problem(date_format, *, bucket)` | `transforms/dates/_format_rule.py` | existing package-internal function; new required keyword |
| `_week_form_problem`, `_resolution_problem` | same | private |

No frozen signature changes. The `Breaking:` fragment line names the four entries whose accepted input narrows.

## 6. Placement

| Rule | Owner | Asked by | Why here |
|---|---|---|---|
| R, 1, 2 | `transforms/dates/_format_rule.py` | the five callers of 4.1 | the existing shared format rule; `CODEMAP.md:177` names it as the one rule the two strategies share |

`CODEMAP.md:177` gains the words "and is fine enough for the strategy". No module is added.

Guard test: one parametrized test drives the four entries of promise 1 with one refused config per rule and expects the same code from each (D5).

## 7. Acceptance tests

Each test is landed red first. The mutation is the smallest source edit that must turn it red.

| # | Test | Mutation that turns it red |
|---|---|---|
| D1 | Rule 1: `date_format_problem(fmt, bucket=None)` is None for each accepted row of 1.3 (with `%Y`, `%y` and the ISO form; with time, fraction and zone directives beside the date) and a problem for each refused row | drop the year test; count `%d` without a month as a day of the year |
| D2 | Rule 2: the nine cells of 1.4 for three formats per row, with and without a year; a bucket outside the three names refuses a year-only format and accepts a month format; each problem text names the bucket it was asked with or both needs (5.3) | accept a month format with `week`; accept a year-only format with `quarter`; write a fixed bucket name into the month text |
| D3 | Rule R: each refused example of 1.2 is refused with `bucket=None` and with each bucket; each accepted example, the two forms with `%G` or `%V` beside a week number included, is accepted | drop one clause; add `%u` to the week-number weekdays; apply clause 2 to a format with `%U` |
| D4 | the rule against the parser, for every set of one to four of the seventeen date directives (3,213 formats) on a fixed list of dates that holds no 29 February. (a) Among the formats that name no field twice (2,471), Rule R refuses a format exactly when the parser refuses it. (b) A format Rule 1 accepts and the parser reads is read back as the date it was written from, and the next day is written differently. (c) For a format and bucket Rule 2 accepts and the parser reads, the bucket of every listed date holds two dates the format writes differently | accept `%G` without `%V`; accept a year-only format with `quarter`; any D1-D3 mutation |
| D5 | the four entries of promise 1 refuse one config per rule (R clause 1, R clause 2; Rule 1; Rule 2 year-only with `quarter`; Rule 2 month with `week` and with `month`) with the code of 5.4 at `tables.<t>.columns.<c>.provider_config.date_format`; a `date_shift` `%m-%d` column, which a week bucket accepts; `run_pipeline` in the `auto`, `stream` and `out_of_core` modes, one config per strategy; column and nested child; a text, a `date32` and a zoned timestamp column for `date_shift`, a text and a `date32` column for `bucket_perturb`; a `bucket_perturb` column with no `bucket` key and `%Y-%m` is refused | pass a constant bucket at the compile site; remove `check_bucket_perturb_config` from one entry; ask with `bucket="week"` at the `date_shift` compile site |
| D6 | with the two plan checks replaced by a no-op: the `date_shift` handler on full-frame, chunked and nested runs, the `bucket_perturb` handler on full-frame, chunked, out-of-core and nested runs, and `bucket_perturb_config_rejection` each refuse every D5 config, and no output table is returned; the chunked `date_shift` leg is pinned to the oracle, so an installed companion cannot admit it natively; `bucket_perturb_config_rejection` accepts `quarter` with `%Y-%m` | drop `bucket=` reading at one handler site; skip the rule in `_required_format`; ask with `bucket="week"` there; ask with `bucket="month"` at native admission |
| D7 | the accepted rows of 1.3 (windows (1, 5), (7, 7), (-30, 30), (365, 365)) and the accepted cells of 1.4 compile on the four entries and run on full-frame and chunked with no refusal and no row error | refuse a week-number date for `date_shift`; refuse a month format with `quarter` |
| D8 | refusal text (promise 5): a format that holds a marker word beside its directives gives a message and a path without the marker, for each row of 5.3 and for the `date_shift` hint | interpolate the format into one message |
| D9 | harvest: every `date_format` of the shipped disguises, the recommendation defaults, the twelve detector formats, the documented examples and `testflight/jobs` is accepted for its strategy and bucket | change a shipped format to `%Y-%m` |
| D10 | identity (existing, `tests/unit/plan/test_checks_date_shift_format.py:87`): the two handler modules hold the function of `_format_rule` | define a second rule in a caller |

## 8. Valid documented configs

Every `date_shift` and `bucket_perturb` entry of the YAML and JSON files and fenced examples of the engine, the CLI and the platform satisfies the rules.

| Source | Value | Under the rules |
|---|---|---|
| engine, CLI and platform configs, fixtures, templates and fenced examples: 38 `date_shift` entries, 8 `bucket_perturb` entries | `%Y-%m-%d` (15), `%m/%d/%Y` (1); the rest set no `date_format` | accepted |
| `detection/detectors.py:248-265`, written by the starter | `%Y-%m-%d`, `%Y%m%d`, five `%Y-%m-%d` forms with a time, `%m/%d/%Y`, `%m/%d/%y`, `%d.%m.%Y`, `%d.%m.%y`, `%d-%m-%Y` | accepted |
| `CLI:src/decoy/templates/*`, `CLI:` docs | `%Y-%m-%d`, `%m/%d/%Y` | accepted |
| platform presets and fixtures | `%Y-%m-%d`, `%m/%d/%Y` | accepted |
| `docs/qa/07-mask-dates-and-numbers.md` DATE-06 | `%H:%M:%S`, a documented refused example | refused, as documented |
| `CLI:src/decoy/lang/_ast.py:79` | the docstring example `as date("%Y")` | a `date_shift` or `bucket_perturb` rule with this shape is refused by the engine; the example becomes `as date("%Y-%m-%d")` in a CLI docs change |

Documentation edits: `docs/strategies.md` states Rule 1 in the `date_shift` section and Rule 2 with its table and Rule R in the `bucket_perturb` section; `docs/qa/07-mask-dates-and-numbers.md` gains one row (a `date_shift` column with `%Y-%m`, and a `bucket_perturb` week column with `%Y-%m`, each refused at compile); `docs/compatibility-contract.md` gains the paragraph of 5.4; `CODEMAP.md:177`.

## 9. Existing tests rewritten

The table is every existing test that the change turns red, among the test files outside `tests/sentry` that call the rule or hold a `date_shift` or `bucket_perturb` format without a day. The ids are the same on `origin/main` and with slice A on it.

| Test | Count | Rewritten to |
|---|---|---|
| `tests/unit/transforms/test_bucket_perturb_date_format_rule.py`: the three calls of `date_format_problem` (`test_unwritable_format_is_rejected_with_a_reason`, 24 ids; `test_writable_or_autodetect_format_is_accepted`, 19 ids; `test_the_reason_asks_for_a_concrete_pattern`) | 44 ids, 3 lines | each call passes `bucket="month"`; the accepted table keeps the full-date and escape cases |
| same file, accepted cases `%Y`, `100%% %Y`, `%%%Y`, `%%Q %Y`, `%A %d %B %G`, `%U %w %a` | 6 | moved to the refused table; the accepted table gains the same escapes on a full date (`100%% %Y-%m-%d`, `%%%Y-%m-%d`, `%%Q %Y-%m-%d`) and `%A %d %B %Y`, `%Y %U %w` |
| `tests/unit/plan/test_checks_bucket_perturb.py::TestAcceptedFormats::test_compile_entrypoint` and `::test_config_only_entrypoint`, cases `'%Y'`, `'100%% %Y'`, `'%%%Y'`, `'%%Q %Y'` | 8 | the four formats move to the refused class; the accepted class gains the escapes on a full date |
| `tests/native/test_bucket_perturb_format_gate.py::test_a_writable_format_is_still_admitted[%Y]`, `[100%% %Y]` | 2 | the two formats move to `test_the_native_reason_is_the_shared_rule_code`; the admitted list gains `100%% %Y-%m-%d` |
| `tests/parity/date_range/test_date_range_formats.py::test_a_far_date_refuses_the_whole_job[%Y-%m-1677-09-chunked]`, `[%Y-%m-1677-09-full_frame]`, `[%Y-%m-9999-01-chunked]`, `[%Y-%m-9999-01-full_frame]` | 4 | the run cases keep the formats Rule 1 accepts; the verdict table (`_parse_text`) keeps its `%Y-%m` rows; one new case expects the compile refusal of `%Y-%m` |
| `tests/unit/plan/checks/test_nested_children_checks.py::test_a_nested_child_is_refused_with_its_own_code_and_path[bucket_perturb-cfg1-bucket_perturb_preserve_values_invalid-strategy_config.preserve_values-rules]` and `[...-single]` | 2 | the fixture format becomes `%Y-%m-%d`, so the `preserve_values` refusal is the one reported |
| `tests/unit/strategies/test_date_shift_typed.py::test_messages_value_free`, `tests/unit/strategies/test_bucket_perturb_shape.py::test_messages_value_free` | 2 | the unused format on the typed column becomes `%d/%m/%Y`, so the warning text is still read |
| `tests/native/test_chunked_date_shift_parity.py`, the year-only test of its section 4 | 1 | see below |

Total 63 ids: 44 by the call form (three lines), 25 that hold a format the rules refuse (6 of them in both groups).

The year-only test of section 4 of `tests/native/test_chunked_date_shift_parity.py` holds a config Rule 1 refuses (`date_shift` with `%Y`). It is replaced by `test_the_post_count_reads_the_written_cell`, the one test of a new last section, "Post checks judge the written cell", of `tests/native/test_chunked_bucket_perturb_parity.py`, the parity file of the strategy its config now uses. New config: `bucket_perturb`, `bucket: quarter`, `date_format: "%Y-%m"`, namespace `ns_d`, the suite's key, values `2018-03`, `2018-05`, `2018-06`, `2018-08`, run full-frame with post validation. The output column is `2018-03`, `2018-06`, `2018-05`, `2018-08`, so a count by position and a count by value differ. Assertions: the output column list, `_positional_counts(...) == (4, 2)`, `leakage` in `failed_checks`, and the `source_value_leak` warning on that column. Added assertion: every date drawn by `_perturb_date` for these values differs from the date parsed from its value. Docstring: "The count is read from the written cell, by position against its source cell." Section 4 of the `date_shift` parity file is deleted with its test.

Sentries: `tests/sentry/test_module_size.py` needs no entry (`_format_rule.py` is 128 lines); no baseline gains a key.

## 10. What moves

| File | Change | Lines |
|---|---|---|
| `transforms/dates/_format_rule.py` | Rule R, Rule 1, Rule 2; required `bucket` keyword | 56 to 128 |
| `plan/_checks_bucket_perturb.py` | the bucket is passed; docstrings | 106 to 109 |
| `plan/_checks_date_shift.py` | `bucket=None`; hint text | 466 to 472 |
| `transforms/bucket_perturb.py` | the bucket is passed; docstring | 328 to 329 |
| `execution/_strategies/_date_shift.py`, `execution/native/_operator_config_rejections.py` | one argument each | 0 |
| docs | `strategies.md`, `compatibility-contract.md`, `qa/07-mask-dates-and-numbers.md`, `CODEMAP.md`, one changelog fragment (`changelog.d/date-format-rules.md`) | |

Size: source +102 / -20 over 6 files; tests about 625 lines in two new files (`tests/unit/transforms/test_date_format_rules.py` for D1-D4 and D8, `tests/unit/plan/test_date_format_entries.py` for D5-D7 and D9) plus the rewrites of section 9.

Landing order (a rule): this row lands after slice A (day bounds) of OPTION-VALUE-RULES. Its commit is written on a main that holds slice A, and it does not land before it. Slices B and C of that row are free of this order.

Files both rows edit:

| File | Slice A edits | This row edits |
|---|---|---|
| `tests/parity/date_range/test_date_range_formats.py` | the two malformed-cell tests (their window) | `test_a_far_date_refuses_the_whole_job`, the `%Y-%m` cases |
| `tests/unit/plan/checks/test_nested_children_checks.py` | one day-bound case (line 75) | the `bucket_perturb-cfg1` case |
| `docs/strategies.md` | the day-bound lines of the `date_shift` section (400 to 404) | the `date_format` item of the same section, from line 407, and the `bucket_perturb` section |
| `docs/compatibility-contract.md` | its own "Pre-GA refusal added" paragraph | one paragraph, placed before the 2026-11-20 paragraph |

The source files of the two rows are disjoint. `CODEMAP.md` is edited by slices B and C of that row at line 124 and by this row at line 177.

## 11. Slices

One slice, one commit.

| Slice | Content | Risk | Size | Stop |
|---|---|---|---|---|
| D | the rule, five call sites, tests D1-D10, the rows of section 9, docs | R2 | S | stop if a shipped or documented format becomes refused, if an output digest of an accepted config moves, if D4 (a) finds a format on which Rule R and the parser differ, or if slice A is not on the base |

## 12. Gates

The full engine suite; the whole `tests/sentry` tree; `python scripts/dev/ratchet_check.py --base origin/main --with-base`; `python scripts/dev/registry_renumber.py --check`; `python scripts/dev/check_fragment.py --base origin/main`; import-linter 2.15 (`lint-imports`); ruff 0.15.22 (`check` and `format --check`); mypy 2.3.0 on the touched packages; the docs hygiene check; the CLI suite against the built engine wheel.

## 13. Decisions

1. A `date_shift` format writes a full date: a year and a day of that year (decided 2026-12-25).
2. A `bucket_perturb` format is fine enough for its bucket: a `week` or `month` bucket needs a format that writes a day, a `quarter` bucket one that writes a month or a day, and a year-only format is refused with every bucket (decided 2026-12-25).
3. A week form the parser refuses is refused at compile by both strategies, by the same owner and the same function. Rule R holds these two clauses and no other parser refusal.
4. The rules judge the format text on every column type.
5. `%y` is a year.
6. A missing `bucket` is `month` for the rule, as for the handlers.
7. No new reason identity: the two plan codes, the two runtime codes and the route decline are the existing codes for a refused `date_format`.
8. `bucket` is a required keyword of `date_format_problem`.
9. A format without a year is accepted for `bucket_perturb` when the table of 1.4 accepts it.
10. This row lands after slice A of OPTION-VALUE-RULES (section 10).
