Status: plan, revision 4

# ENGINE-EXPORT-REMOTE-PATH: no remote locator in a default library export

Row ENGINE-EXPORT-REMOTE-PATH, slice E1. Risk R2 (a credential and token leak in a written
artifact). Base: engine `origin/main` `550791eff`. Author: Architect, 2026-11-28.
Source of the acceptance criteria: CLI plan `docs/plans/2026-11-28-d6-manifest-display-boundary.md`
(worktree `wt-prop-shims-d6m`), section 8, with its rows 6, 36, 37, 51, 52 and 57 to 60.

Rules consulted: README (routing table), 00-universal, risk-and-exceptions, development-loop
(PLAN phase), profiles/local-operations, cross-cutting-concerns, security,
catalogs/recurring-defects (all 11 classes); engine CLAUDE.md (established methodology, 600/700
module rule, library does not know its callers), CODEMAP.md ("Where things go" and line 86 for
`reasons/`), `changelog.d/README.md`, `docs/methodology-registry.yaml`.

## Revision 4: owner decisions

- Q1 = B. A value that is not provably local shows as `(remote location)` (P). No host is shown.
  All option A material is deleted.
- The URL detector (start rules, decode loop, JSON unescape) is replaced by an allowlist,
  `local_form`. Each review round found a new URL spelling. An allowlist does not depend on
  knowing the spellings: anything outside one exact shape becomes P.
- CLI plan rows 57 to 60 now expect `(remote location)` in place of the host (section 10).
- Kept from revision 3: the `_strip` choke point, the envelope walk, `remote_changed`, the
  per-record name allocator, G1, G2, the changelog fragment and the mutation list (trimmed).

## 1. Problem

`decoy_engine.records.export_lines` without `keep_paths` promises "a record carries no raw path or
locator". On `550791eff` it breaks that promise in six ways:

1. `_export_rules.py:23` `file_name` keeps the last segment, split on `/` and `\`. Nothing asks
   first whether the value is local, so `https://h/hook/<T>` and `https:\\h\hook\<T>` export as
   `<T>`, and `//id.example/callback?access_token=<T>` exports as `callback?access_token=<T>`.
   The same function reduces `labels.pipeline` (`_export.py:212` to `:215`).
2. Only path pointers are touched. Dict keys (`input_fingerprints`, `output_fingerprints`,
   `row_counts`) and other kept strings (`strategies[].table`, `timings[].column`, `key_label`)
   leave unchanged.
3. `_kinds.py:52` to `:54` keeps a structured warning's `column`; it only empties `detail`.
4. `RecordEnvelopeRead` ignores unknown keys at every level, and `_export.py:194` copies the raw
   envelope, so an extra label key or envelope key leaves as it was stored.
5. Config refusals: `_config_text/_refusal.py:155` `_is_url` sees only `://` and a leading `//`,
   so `Member("https:/h/hook/<T>").shown()` gives `<T>`. `Name.shown` uses `approve_name`, which
   refuses `://` but not an encoded form, so `Name("https%3A%2F%2Fh%2Fhook%2F<T>").shown()`
   returns the whole text.
6. Header construction at `_export.py:231` copies caller ref names verbatim.

### 1.1 Reuse inventory

Reused: `KindSpec.path_fields` and `pointer_rule` (which fields are paths), `_evidence_scrub`
(warning detail and layout), `_strip` and `export_lines` (digest, id and link rewriting, the
`unstripped` and `withheld_records` header fields), today's `file_name` (as `_file_name`, for
values that pass the allowlist), and the record id format `sha256:[0-9a-f]{64}`
(`records/_grammar.py:28`).

Searched and not reused: `fileaccess.position_key` (joins a config position);
`_config_text.passthrough` (classifies memory and disk failures); `reasons.approve_name` and
`approve_ref` (`reasons/_record.py:38`, `:84`; type rules for stored names, so changing them
changes which records decode; follow-up); `S3Source._endpoint_is_a_host` (`config/_sources.py:295`,
a config validator; follow-up); the `urlsplit` uses in `config/_targets.py` and
`secret_providers/_types.py` (parse config input, display nothing).

## 2. Guarantee and non-goals

In the bytes of a default export (no `keep_paths`), every string value and every dict key of
every exported envelope, outside `id` and `payload_digest`, is accepted by `local_form`. Any
other value is replaced: a path field by P, a name by P or a numbered variant from the record's
allocator. Every retained map entry keeps its association. Every exported record decodes as a
known record and its id and payload digest verify. With `keep_paths` the output is unchanged
from today. `Member.shown()` and `Name.shown()` show a value that `local_form` refuses as
`<file>` and `<name>`.

Non-goals:

- Free text is not scanned for spans. A kept string that fails the shape is replaced whole.
- `manifest_hash` inside an exported evidence payload is not recomputed (today's behavior).
- The CLI display boundary (#416), `approve_name` and the S3 endpoint validator (section 9).
- Hostile input (V1 threat model: accidental leaks only). Look-alike letters, such as a
  Unicode letter shaped like `/`, are word characters and pass (section 9).

## 3. Behavior

### 3.1 The one rule: `local_form(value) -> str | None`

New module `src/decoy_engine/reasons/_location.py`, beside `approve_name` in `_record.py`.
`local_form(value)` returns `value` when `value` is a `str` that `re.fullmatch`es one of the
forms below, else `None`. It never raises and never decodes. All patterns use `fullmatch`, so
`$` before a trailing newline cannot accept a value (recurring defect 1).

`SEG = [\w.\-]+(?: [\w.\-]+)*`. `\w` is Python's Unicode word class (letters, digits and `_`).
A segment holds word characters, `.` and `-`, with single inner spaces (Q1).

| Form | Pattern | Examples |
|---|---|---|
| L1 plain | `/?SEG(?:/SEG)*` | `claims`, `pipelines/claims.yaml`, `/work/x.csv` |
| L2 drive, `/` | `[A-Za-z]:/SEG(?:/SEG)*` | `C:/Users/a/x.csv`, `a:/b` |
| L3 drive, `\` | `[A-Za-z]:\\SEG(?:\\SEG)*` (Q1) | `C:\Users\a\x.csv` |
| T1 digest | `sha256:[0-9a-f]{64}` | fingerprints, record ids |
| T2 timestamp | `\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,9})?(?:Z\|[+-]\d\d:\d\d)` | `run_timestamp`, `created_at` |
| T3 placeholder | `\(remote location\)(?: \([1-9]\d*\))?` | P, `(remote location) (2)` |
| T4 one character | any single character other than a control character | layout `pad` (`" "`) |

What the forms exclude: `//` anywhere, `\` outside L3, `:` outside L2, L3, T1 and T2, and
`% @ ? # ; = ( ) +`, control characters, empty segments, and leading or trailing spaces.

Why T1 to T4: they are closed, fixed formats that the engine writes in fields that a default
export must keep. Without them every evidence record would lose `run_timestamp` and every
fingerprint, and the write model would refuse the record. None of them can hold a `//`, a host
or a query.

`REMOTE_LOCATION = "(remote location)"`. `is_remote(v)` is `local_form(v) is None`. It is
defined once, in `_location.py`, so no caller keeps its own copy of the test.

### 3.2 Uses of the rule

- **Path positions** (the kind's `path_fields` pointers and `labels.pipeline`):
  `export_name(v)` is `_file_name(v)` (today's basename) when `local_form(v)` is not `None`,
  else P. A basename of an accepted value is accepted too, so no second check is needed.
  `file_name` becomes `_file_name`, and `export_name` is its only caller.
- **Name positions**: every dict key at any depth and every other string leaf of the kind-rule
  output, plus the envelope portion in 3.4 (labels, extras, `labels.tables` entries).
- **The allocator** (one per record): every name that `local_form` accepts is kept and
  reserved, including literal P forms (T3). Sort the distinct refused raw strings by Unicode
  code point. Give each one P if free, else the first free `(remote location) (n)` from 2.
  Reserve each assignment. The map is keyed by exact raw text and applied at every name
  position of the record, so a `row_counts` key and the `strategies[].table` that names it get
  the same name.
- **Config refusals.** `Member.shown()` returns `<file>` when `is_remote(value)`, else today's
  basename display. `_is_url` is deleted. `Name.shown()` returns `<name>` when
  `is_remote(value)`, before `approve_name`.
- **Logging.** None. The codec writes no log lines and this change adds none.

### 3.3 Order in the default export, and `remote_changed`

1. Validate and project the payload (today). Call the result `projected`.
2. `remote_changed = has_remote(projected)`: true when `is_remote` holds for any dict key or
   string leaf of `projected` at any depth. It is computed before the rule runs, so it does not
   depend on what the rule or the walk did.
3. Run the kind's `export_rule` (scrub, path fields through `export_name`, locator drop).
4. Build the record allocator (3.2) from the kind-rule output and the envelope portion in 3.4.
   Run `retained` on the kind-rule output. This is the choke point: it runs for every kind,
   including a future kind with a custom `export_rule`.
5. Validate the walked payload against the write model. Withhold on refusal (the existing
   withhold, listed in `withheld_records`). Write the walk output itself, not a model dump, so
   unset fields are not inserted.
6. Return the output, `changed` (output differs from the original payload) and the loss flag
   (`locator_removed or remote_changed`).

### 3.4 Envelope and labels

With the record allocator, `export_lines` walks the rest of the copied envelope: every string
leaf and dict key outside `payload`, `id` and `payload_digest`, known or unknown. This covers
`labels` (with unknown label keys), unknown top-level keys and unknown keys inside `links`
and `producer`. Known structural values (`record_schema`, `kind`, `payload_schema`,
`created_at`, `invocation_id`, link `id` and `rel`) pass the shape, so the walk leaves them as
they are.

- `labels.pipeline` goes through `export_name`.
- Validate changed known label fields against their `Labels` field type. P fits both `RelPath`
  and `SafeName`. Preserve walked unknown fields.
- `envelope_changed = has_remote(envelope outside payload, id, payload_digest)`, computed on the
  raw copy before the walk.
- Any edit by the envelope walk sets `changed` and `stripped_any`. Recompute the record id
  before filling `id_map`, `source_id` and `unstripped`.
- Header `refs` (`_export.py:83`): the same allocator rule over the caller's ref names in a
  separate header scope. Each target keeps its id rewrite. A renamed ref sets `paths_stripped`;
  a ref alone adds no record to `unstripped`.
- The record goes under `unstripped` when `locator_removed or remote_changed or
  envelope_changed`, and sets `paths_stripped`.

### 3.5 Today versus after

| Value (where) | Today | After | Row |
|---|---|---|---|
| `https://h/hook/T`, `https:\\h\hook\T`, `https%3A%2F%2Fh%2Fhook%2FT` (path) | `T` or the text | P | R1, R2, R3 |
| `https://u:T@h/x` (table key, warning column) | copied as is | P | X3, X4 |
| `s3://bucket/prefix/f.parquet`, `https://intranet.corp/x/f.csv` (path) | `f.parquet`, `f.csv` | P; no host | R6, R7 |
| `labels.pipeline = https:/h/hook/T` | `T` | P | X8 |
| unknown label or envelope key holding a URL | copied as is | P | X13 |
| a record holding any refused value | not in `unstripped` unless a locator was dropped | in `unstripped` | X9 |
| `Member("https:/h/hook/T").shown()` | `T` | `<file>` | M1 |
| `Name("https%3A%2F%2Fh%2Fhook%2FT").shown()` | the text | `<name>` | N1 |
| local names and paths in the shape | file name or unchanged | the same | A1 to A7 |
| **New over-redaction:** local names with `@ ? # %` (`payroll?year=2026.csv`, `payroll#2026.csv`, `/tmp/x/payroll@2026.csv`, `C:/Users/a@b/x.csv`, `report%2F2026.csv`) | the file name | P | O1 |
| **New over-redaction:** doubled or leading-double separators (`/var/run//x/output.csv`, `///x`, `//tmp/x.csv`, `\\server\share\f.csv`) | the file name | P | O2 |
| **New over-redaction:** a colon or backslash outside a drive (`customer:/data/t.parquet`, `file:/run/secrets/x`, relative `data\x.csv`) | the file name | P | O3 |
| **New over-redaction:** names with other punctuation or spacing (`Amount ($)`, `a  b`, trailing space, `médecins` in NFD form) | unchanged | P (and `<name>` in refusals) | O4 |
| **New over-redaction:** a structural value outside T1 to T4 (a version with `+`, an identity with `:`) | unchanged | P, so the write model refuses it and the record is withheld | G1 |

The CLI A6 fixture (`//tmp/...` paths) runs `verify`, which reads raw stored values, not a
default export, so A6 is unaffected.

## 4. Failure modes

1. The basename is taken before the local check (`_export_rules.py:23`).
2. Dict keys and kept names skip the rule.
3. The shape is too wide: a separator, `:`, `%`, `@`, `?`, `#` or `\` slips into an allowed form.
4. A partial match (`match`, `search` or a `$` anchor) accepts a value with a refused tail.
5. Envelope extras or unknown label keys skip the rule.
6. Two keys collide and one entry is lost.
7. A placeholder does not fit its field type, or a structural value loses its form, and real
   records are withheld.
8. A changed payload, label or extra is not rehashed, or a link is not rewritten.
9. `keep_paths` output, the claim rule or withholding changes.
10. A new kind with its own `export_rule` skips the walk.
11. A second check (`_is_url`, a bare `approve_name` call) drifts from the rule.
12. `remote_changed` is computed from the output, so a record is left out of `unstripped`.
13. A second export changes the first export's output.

## 5. Acceptance tests

Red before green: R1 to R8, X1 to X16, M1, N1 and G1 fail on `550791eff`. Builders may add tests;
none of these may be weakened. The sentinel is the lowercase word `marker` (written `T` below).
Each refusal row asserts the sentinel is absent and checks the expected output.

### 5.1 Unit table (`tests/unit/reasons/test_location.py`)

"Path" is `export_name(v)`. "Name" is the result for a name position in a record with no other
refused names. Accept rows also assert `local_form(v) == v`; refuse rows assert `None`.

| # | Class | Input | Path | Name |
|---|---|---|---|---|
| A1 | plain paths | `/work/pipelines/claims.yaml`, `pipelines/claims.yaml` | `claims.yaml` | unchanged |
| A2 | drive, `/` | `C:/Users/a/x.csv`, `a:/b` | `x.csv`, `b` | unchanged |
| A3 | drive, `\` | `C:\Users\a\x.csv` | `x.csv` | unchanged |
| A4 | Unicode | `/data/médecins/out.csv` (NFC), `médecins` | `out.csv`, `médecins` | unchanged |
| A5 | inner space (Q1) | `First Name`, `/data/q3 report/x.csv` | `First Name`, `x.csv` | unchanged |
| A6 | tokens | a `sha256:` tag, `2026-11-08T12:00:00.123456+00:00`, `2026-11-08T12:00:00Z`, `" "` | unchanged | unchanged |
| A7 | names that must not move | `0.9.0`, `faker.name`, `cli-local-1`, `decoy-record/v1`, P, `(remote location) (2)` | `decoy-record/v1` gives `v1`; rest unchanged | unchanged |
| R1 | backslash | `https:\\h\hook\T` | P | P |
| R2 | JSON-escaped | `https:\/\/h\/hook\/T` | P | P |
| R3 | percent-encoded | `https%3A%2F%2Fh%2Fhook%2FT` | P | P |
| R4 | userinfo | `https://u:T@h/x` | P | P |
| R5 | query or fragment | `//id.example/callback?access_token=T` | P | P |
| R6 | `//` | `//server/share/T.csv` | P | P |
| R7 | colon | `https:/h/hook/T` | P | P |
| R8 | control character | `a/b.csv\nT`, `T\x00` | P | P |
| O1 | over-redaction, `@ ? # %` | the O1 values of 3.5 | P | P |
| O2 | over-redaction, separators | the O2 values of 3.5 | P | P |
| O3 | over-redaction, colon or backslash | the O3 values of 3.5 | P | P |
| O4 | over-redaction, punctuation and spacing | the O4 values of 3.5 | not a path case | P |

Properties (Hypothesis) in the same file:

- **H1 output alphabet.** For any text `v`, `export_name(v)` is accepted by `local_form`, and
  `local_form(v)` is `None` or `v`.
- **H2 secret never appears.** Text = prefix + carrier + suffix, where the carrier holds `S`
  (a generated word) next to one of `//`, `\`, `%`, `@`, `?`, `#`, `:` (outside a drive), or a
  control character. `S` is absent from `export_name` and from the walk output for every kind.
- **H3 accepted values keep today's output.** Values generated from L1, L2 and L3 are accepted,
  and `export_name(v) == file_name_on_base(v)` (a copy of today's function in the test).
- **H4 fixed point.** `export_name(export_name(v)) == export_name(v)`, and exporting an
  exported record leaves it unchanged (failure mode 13).
- **H5 no raise.** `local_form`, `export_name` and the walk return for any text, including lone
  surrogates.

Display rows (`tests/unit/config_text/test_config_refusal.py`, extended):

- **M1.** `Member(v).shown()` is `<file>` for R1 to R7 and for `dir/%2F%2Fh%2FT`. It is
  `claims.yaml` for `pipelines/claims.yaml`. `_is_url` no longer exists.
- **N1.** `Name(v).shown()` is `<name>` for R1 to R4, and stays `email` and `First Name`.

### 5.2 Record rows (`tests/unit/records/test_export_remote.py`)

Real decoded records: the corpus `evidence-cli-local-1.json` payload, edited, built with
`records.build` through the existing `make` and `raw_of` helpers, so each record decodes as known
before export. Labels are `{"pipeline": "pipelines/claims.yaml", "tables": ["claims"]}` unless a
row says otherwise. Each row exports with `export_lines` and reads back with `read_export`.

| # | Edit to the record | Expected in the exported record |
|---|---|---|
| X1 | CLI row 57: `pipeline_path = https://h/hook/T` | `pipeline_path == P` |
| X2 | CLI row 58: `input_fingerprints.claims.path = //id.example/callback?access_token=T` | that path is P |
| X3 | CLI row 59: the `claims` entry of both fingerprint maps and `row_counts` re-keyed to `https://u:T@h/x` | each map has key P with the original entry or count; no other key changed |
| X4 | CLI row 60: warning `{code: probe, provider: null, column: https://u:T@h/x, detail: {"note": "T"}}` | column P, detail `{}`, code and provider unchanged |
| X5 | CLI rows 6, 36, 37, 51 and 52, one per record, in `scan_baseline.path`, `output_fingerprints.ledger.path`, `input_fingerprints.médecins.path` and `project_manifest` (with `path_base`) | P in each named field |
| X6 | `strategies[0].table` and a `row_counts` key both `https://u:T@h/x`; `timings[0].column = https:\/\/h\/T`; `key_label = //u:T@h` | the strategy table equals the mapped `row_counts` key; the three raw values get three distinct names |
| X7 | `row_counts` keys `https://a:T@h/x` (1), `https://b:T@h/y` (2), `https://c:T@h/z` (3), `(remote location) (2)` (4); the a and b keys also in `input_fingerprints` | keys `(remote location) (2)` kept for 4, and P, `(remote location) (3)`, `(remote location) (4)` for a, b, c; the a and b keys get the same names in `input_fingerprints` |
| X8 | label `pipeline = https:/h/hook/T`; a second record with `https%3A%2F%2Fh%2Fhook%2FT` | label P in both; both exported; SEC-2 still passes |
| X9 | each of X1 to X8 and X13 | `unstripped` lists `{id: <new>, source_id: <raw id>}`, `paths_stripped` true, `withheld_records == ()`; a record with local values only is not in `unstripped` |
| X10 | X1 to X8 in one export, with a sample-run record linked to the evidence record | zero `marker` bytes; every line decodes as known; ids and digests verify; the link points at the new evidence id |
| X11 | X10 with `keep_paths=True` | each planted field holds its exact original value; canonical bytes equal the input; `unstripped == ()` |
| X12 | run-result `links.log.path = https:/h/hook/T`; sample-run `scratch_dir = https://u:T@h/x` and a `table_rows` key `https%3A%2F%2Fh%2Fhook%2FT` | each is P; both decode as known; both in `unstripped` |
| X13 | re-sealed envelope with an extra label entry `"https://h/hook/T": "local"`, an unknown top-level key `note: https:\\h\T`, and an unknown key in a link entry | equal raw values share one name, distinct ones differ; the record decodes and its new id verifies |
| X14 | `row_counts` key `https://a:T@h/x` with count 7 and `strategies[0].table = https://b:T@h/y` | count 7 at P; strategy table `(remote location) (2)` |
| X15 | `labels.tables` holds `https%3A%2F%2Fa%2FT`, `https%3A%2F%2Fb%2FT`, the first again, and literal P; the first is a `row_counts` key and the second a strategy table | labels `(remote location) (2)`, `(remote location) (3)`, `(remote location) (2)`, P; the count and the strategy match their labels; id and digest verify |
| X16 | header refs with two refused names and literal P, targeting distinct records | correct rewritten targets, three distinct names, no sentinel; with `keep_paths` the caller names stay |
| X17 | clean records: the evidence corpus with a fixed-width layout (`pad: " "`), a run-result and a sample-run | each record line is byte for byte equal to the base codec's output at the same timestamp, with the same id and a null `source_id` |

These existing tests stay green and unchanged: `test_export.py` (file names, ids, links, logs,
SEC-1 to SEC-3), `test_evidence_export.py`, `test_scan_set_export.py` (claim rule and locator
drop) and `test_corpus.py`.

### 5.3 Guard tests (`tests/sentry/test_record_export_rules.py`, extended)

- **G1 every kind.** A test-local builder per writable kind: the evidence corpus,
  `sample_payload`, the scan-set corpus and a run-result from the run-result helpers. The
  builder map must equal the non-reserved kinds in `registered_kinds()`, so a new kind without a
  builder is red. Part 1: each clean record exports, is not withheld, and keeps every structural
  value. Part 2: plant each H2 carrier in every string leaf and dict key, a label and an unknown
  envelope key; a refused plant is skipped and counted, each kind needs one accepted plant;
  assert zero sentinel bytes and that every record decodes. Part 3: an opaque reserved-kind
  record with a carrier is withheld.
- **G2 one rule, one caller.** AST walk of `src/decoy_engine/records/`,
  `src/decoy_engine/_config_text/` and `src/decoy_engine/reasons/`: `_is_url` does not exist;
  `_file_name` is referenced only inside `export_name`; `_strip` calls `retained` and
  `has_remote`; `Member.shown` and `Name.shown` call `is_remote`; no module imports `urllib`
  (the rule needs no decoding). A seeded self-test feeds `import urllib.parse` and
  `from urllib.parse import unquote` and expects red.

### 5.4 Seeded mutations (complete list)

Each runs on the final head, the head is recorded (recurring defect 9), and each must turn the
named tests red.

| # | Mutation | Red | Class (section 11) |
|---|---|---|---|
| M1 | delete the `retained(...)` call in `_strip` | G1, X3, X4, X6 | 1, 4 |
| M2 | `_reduce` calls `_file_name` in place of `export_name` | X1, X2, G1, G2 | 1 |
| M3 | widen the segment class with `%` and `:` | R3, R7, O1, O3, H2 | 1 |
| M4 | `fullmatch` replaced by `match` with a `$` anchor | R8, H2 | 1 |
| M5 | separators may repeat (`/+` in L1) | R6, O2, X2 | 1 |
| M6 | skip the envelope walk | X8, X13, G1 | 1 |
| M7 | `remote_changed = False` and `envelope_changed = False` | X9 | 8 |
| M8 | allocator built per dict | X7 | 5 |
| M9 | allocate only dict keys; map refused name leaves to plain P | X14, X15 | 5 |
| M10 | `Member.shown` back on `_is_url`; `Name.shown` without `is_remote` | M1, N1, G2 | 1 |
| M11 | drop the token forms T1 to T4 | X17, G1 part 1, A6 | 4, 9 |
| M12 | `export_name` returns P for every value | A1 to A7, H3 | 9 |

### 5.5 Test depth

T0 per edit, T1 per commit. The slice head runs the full suite, diffed against the saved main
baseline, because the change touches serialization (export record bytes) and sentry tests.

### 5.6 Recurring defect classes

1 (anchored): `fullmatch` only; R8 and M4. 2 and 4: the export validates with the strict write
model and decodes with the derived read model. 3: no exception path exists; nothing is caught.
5: G2 normalizes import spellings. 6: `records` and `_config_text` import from the
`decoy_engine.reasons` package, not `_location`. 7: no CI change. 8: local values that keep
their output are A1 to A7; values that change are O1 to O4, named in 3.5. 9: section 5.4.
10: no allowlisted helper is added. 11: no cap or ratchet moves.

## 6. Established solutions

- **Allowlist over denylist.** OWASP Input Validation Cheat Sheet ("allow list validation") and
  CWE-184 (Incomplete List of Disallowed Inputs). Revisions 1 to 3 were a denylist, and each
  review found a missed spelling (backslash, JSON escape, percent layers), which is the CWE-184
  pattern.
- **Withhold, do not reduce.** The engine already removes a bucket, region and endpoint from a
  default export as locators (`config/_sources.py:271` to `:280`, `_kinds.py:85` to `:90`). A
  value that is not provably local follows the same pattern. sentry-python `sanitize_url` and
  pip `redact_auth_from_url` keep the host and path; an incoming-webhook URL carries its secret
  in the path, so that is not safe here.
- **Query tokens.** RFC 6750 section 2.3 and RFC 6749 section 4.2.2 carry `access_token` in the
  query and the fragment. `?` and `#` are outside the shape, so no parameter list is needed.

Custom code that remains: the shape table in 3.1 and collision-free names.

## 7. Design notes

- **One rule, one place.** `local_form` and `is_remote` are the engine's one check for display
  and export. `Member.shown`, `Name.shown` and export call it; `_is_url` is deleted.
- **Placement in `reasons`.** `reasons` is tier 6 and a leaf that imports no engine code (CODEMAP
  line 86). `_config_text` (tier 5), `config` (tier 4) and `records` (tier 1) can import it, and
  `approve_name` already sits there.
- **Choke point by construction.** `_strip` runs `retained` after any kind's rule, and
  `export_lines` walks the rest of the envelope, so a new kind or envelope key cannot skip it.
- **Fail closed on structure.** A structural value outside T1 to T4 becomes P, and the write
  model then refuses the record, which is withheld and listed in the header. G1 part 1 proves
  that no current kind reaches that path.
- **No new abstraction.** `local_form`, `is_remote`, `REMOTE_LOCATION`, `export_name`,
  `retained`, `has_remote`. No flag arguments.

## 8. Files, placement and size

| File | Change | Lines now | Lines after |
|---|---|---|---|
| `src/decoy_engine/reasons/_location.py` | new: `local_form`, `is_remote`, `REMOTE_LOCATION`; docstring with the `Pattern:` line | 0 | ~50 |
| `src/decoy_engine/reasons/__init__.py` | export the three names | 141 | ~145 |
| `src/decoy_engine/_config_text/_refusal.py` | `Member.shown` and `Name.shown` use `is_remote`; delete `_is_url` | 275 | ~273 |
| `src/decoy_engine/records/_export_rules.py` | `_file_name`, `export_name`, `retained` (allocator), `has_remote`; `_reduce` uses `export_name` | 91 | ~160 |
| `src/decoy_engine/records/_export.py` | `_strip` steps 2 to 6, envelope walk, label validation, `unstripped`, ref names | 325 | ~360 |
| `tests/unit/reasons/test_location.py` | new: A, R, O rows and H1 to H5 | 0 | ~180 |
| `tests/unit/config_text/test_config_refusal.py` | M1, N1 | - | +20 |
| `tests/unit/records/test_export_remote.py` | new: X1 to X17 | 0 | ~320 |
| `tests/sentry/test_record_export_rules.py` | G1, G2 and the G2 self-test | 57 | ~180 |
| `changelog.d/engine-export-remote-path.md` | new fragment: `### Security (Default export drops non-local locations, ENGINE-EXPORT-REMOTE-PATH E1, 2026-11-28)`, checked by `scripts/dev/check_fragment.py`; it names the O1 to O4 changes | 0 | ~10 |
| `docs/methodology-registry.yaml` | entry for `reasons/_location.py`, pattern "Allowlist validation (OWASP Input Validation Cheat Sheet; CWE-184)" | - | +6 |
| `CODEMAP.md` | line 86: `reasons/` gains `_location.py` (the one local-value rule) | - | 1 line |

New files: `_location.py` beside `reasons/_record.py`; `test_location.py` in `tests/unit/reasons/`;
`test_export_remote.py` beside `tests/unit/records/test_evidence_export.py`; the fragment in
`changelog.d/`. Every module stays under 600 lines. No new top-level package, so the import-layer
contract does not change. No new baseline, census, allow-list or ratchet row. The registry entry
is required by `test_methodology_citations.py` and is not a ratchet.

## 9. Named limits and follow-ups

Over-redacted on purpose: the O1 to O4 rows of 3.5. These are local values that worked today and
now show P. They are listed in the changelog fragment.

Known limits (V2-LOG):

- A host path with no scheme, no `//` and no `?` (`id.example/callback/T`) fits L1 and its file
  name is kept. A local path has the same shape, so no shape rule can tell them apart.
- Look-alike Unicode letters for `/` or `:` are word characters and pass. Out of scope under the
  V1 threat model (accidental leaks only).

Named follow-ups (1.x rows, not E1):

- `reasons.approve_name` and `approve_ref` could call `local_form`. That changes which stored
  `SafeName` values build and decode, so it needs its own plan with a stored-record check.
- `S3Source._endpoint_is_a_host` (`config/_sources.py:295`) keeps its own check. It is a config
  validator; moving it changes config acceptance.

## 10. Slices

One engine slice, **E1**, R2: the rule, the export and envelope changes, the `Member` and `Name`
changes, all tests, the changelog fragment, the registry entry and the CODEMAP line. The parts
carry the same risk and the same tests.

Plan: one Codex check of this revision. Code: risky-tier review. Gate: T1 plus the full suite on
the exact head, and the mutations of 5.4 on that head.

The row closes after E1 merges, with the engine release and the CLI repin under the
engine-repin checklist (CLI plan section 8).

**CLI plan note.** CLI plan rows 57 to 60 now expect `(remote location)` in place of the host,
for the engine export. The CLI plan must be edited to match before the repin.

## 11. Defect classes (plan contract catalog)

| # | Class | Closing structure | Proof (test) | Mutation |
|---|---|---|---|---|
| 1 | Value-bearing output (paths, tokens, userinfo in export bytes and refusal text) | `local_form` allowlist; `retained` in `_strip` and the envelope walk run for every kind | R1 to R8, X1 to X16, M1, N1, H2, G1 part 2 | M1, M2, M3, M4, M5, M6, M10 |
| 2 | Cleanup on an exit path | N/A: the codec is pure, holds no resource and writes no file | none needed | none |
| 3 | State machine and concurrency | N/A: no shared state; `export_lines` builds local lists per call | none needed | none |
| 4 | Route parity and silent fallback | every writable kind passes the same walk; a type refusal ends in the existing withhold, listed in the header | G1 builder map equals the non-reserved kinds; G1 part 1; X12 | M1, M11 |
| 5 | Referential integrity | one allocator per record for refused keys and kept names, including labels | X3, X6, X7, X14, X15 | M8, M9 |
| 6 | Untrusted producer | `local_form` never raises and never decodes; anything outside the shape is refused | H2, H5, R8 | M3, M4 |
| 7 | Check then use on a path (TOCTOU) | N/A: no file system access; the codec only reads strings | none needed | none |
| 8 | Weak tests and overclaimed evidence | red-first list in section 5; every refusal row asserts the sentinel absent and a positive value | rows run red on `550791eff` first | M7 (drop `remote_changed`) |
| 9 | Behavior-preserving refactor drift | accepted values keep today's output; changed values are named (O1 to O4) | A1 to A7, H3, X17, existing export tests | M11, M12 |
| 10 | Frozen contract drift | header and envelope schemas unchanged; values only (section 13) | `test_corpus.py` export sample reads whole; frozen schema snapshots unchanged | add a header field: snapshot red |

## 12. Enumerations

### 12.1 Exit paths

- A record that validates after the walk: exported (`_export.py:204` to `:221`).
- A record whose walked payload or labels fail their types: withheld (G1 part 1 proves no current
  kind does).
- A record with no rule or a payload that does not fit: withheld (`_export.py:183` to `:186`).
- `keep_paths`: no rule runs; claim rule only (`_export.py:188` to `:193`).

### 12.2 Routes

- Default export through `_strip` and the kind's `export_rule` (`_export.py:127`).
- `keep_paths` export (`_export.py:188`).
- Refusal display through `Member.shown` and `Name.shown` (`_config_text/_refusal.py:137`,
  `:167`).

### 12.3 FK shapes

N/A: the change touches record export and refusal text only; no table data or keys are joined.

### 12.4 Fields

- Evidence path fields (`records/_kinds.py:27` to `:33`).
- Run-result and sample-run path fields (`records/_kinds.py:34` to `:35`).
- Scan-set descriptor paths and locators (`records/_kinds.py:85` to `:90`).
- Warning columns after the scrub (`records/_kinds.py:52` to `:54`).
- Every other dict key and string leaf of each payload (the walk).
- `labels.pipeline`, `labels.tables`, unknown label keys and unknown envelope keys
  (`records/_envelope.py:54` to `:55`, `records/_export.py:194`).

### 12.5 Output surfaces

- The record lines of a default export (canonical JSON bytes).
- The header line (`unstripped`, `withheld_records`, `refs`; caller names mapped to ids).
- Config refusal text and its `path` (`Member.shown`, `Name.shown`).
- Job-log lines: never written without `keep_paths` (`_export.py:242` to `:245`).

## 13. Frozen contracts

- `decoy-library-export/v1` and `decoy-record/v1` are frozen tags
  (`docs/compatibility-contract.md`, section 3). Both schemas and every field stay. Only the
  values a default export writes change, and a reader of either version reads both outputs.
- `ExportHeader` keeps its fields. `unstripped` gains entries for records that held a refused
  value, which its meaning (a lossy strip the reader should know about) already covers.
- `keep_paths` output is byte for byte unchanged (X11). Clean records are unchanged (X17).
- `cli-local-1` and the other payload schemas do not change.

## 14. Pre-mortem

1. A local-looking value with a secret fits the shape (`id.example/callback/T`): named limit in
   section 9.
2. The shape is widened later for a new local name and lets a marker through: M3, H2.
3. A structural value outside T1 to T4 turns real records into withheld records: G1 part 1, X17.
4. A key is renamed in one map but not another: X3, X7, M8.
5. An unknown label or envelope key keeps a URL: X13, M6.
6. A record is left out of `unstripped`: X9, M7.

## 15. Owner questions

**Q1. Two additions to the owner's shape.** The owner's list has no space and allows `\` only in
the drive prefix.
- A (recommended): allow single inner spaces in a segment, and `\` as the separator after a
  drive (L3). Column names such as `First Name` and Windows paths such as `C:\Users\a\x.csv`
  then keep today's output. Neither a space nor a single `\` after a drive can form `//`, a
  scheme or a query, because `:` and doubled separators stay refused.
- B: the owner's list as written. `First Name` and every Windows backslash path become P, and
  `Name.shown` shows `<name>` for a spaced column. Delete A3 and A5 and move them to O rows.

**Q2. One rule across both repos.** Should the CLI's `display_location` later use the engine's
`local_form`? Today the CLI scans spans inside free text and shows `scheme://host[:port]`; the
engine judges whole values with an allowlist and shows no host.
- A (recommended): record a 1.x follow-up after #416 and this row are merged.
- B: align them in this row's CLI repin.
