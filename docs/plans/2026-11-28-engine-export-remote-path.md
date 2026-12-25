Status: record, revision 5

# ENGINE-EXPORT-REMOTE-PATH: no remote locator in a default library export

Row ENGINE-EXPORT-REMOTE-PATH, slice E1. Risk R2 (a credential and token leak in a written
artifact). Base: engine `origin/main` `ecb01f046` (revision 4 used `550791eff`; between the two
only `_config_text/_refusal.py` moved, by line numbers, and `Name` and `Member` are unchanged).
Author: Architect, 2026-11-28. Source of the acceptance criteria: CLI plan
`docs/plans/2026-11-28-d6-manifest-display-boundary.md` (worktree `wt-prop-shims-d6m`),
section 8, with its rows 6, 36, 37, 51, 52 and 57 to 60.

Rules consulted: README (routing table), 00-universal, risk-and-exceptions, development-loop
(PLAN phase), profiles/local-operations, cross-cutting-concerns, security,
catalogs/recurring-defects (all 11 classes); orchestrator-loop "Review scope and round cap";
engine contributor rules (established methodology, 600/700 module rule, library does not know its
callers), CODEMAP.md ("Where things go" and line 86 for `reasons/`), `changelog.d/README.md`,
`docs/methodology-registry.yaml`.

## Revision 5: what changed and why

Round 4 found three V1 failures with one cause: revision 4 ran the location grammar over
every string and key, so it judged values that are not locations. A `Bearer <token>` extra
passed it, a TSV delimiter (`\t`) failed it, and a version `0.4.0.dev3+g1a2b3c` failed it. The
fix is by construction, not by more forms:

- Two declared classes replace "every string and key" (section 3.2). **Locations** are the
  kind's `path_fields` plus `labels.pipeline`, judged by `local_form`. **Names** are a new
  `KindSpec.name_fields` pointer list, judged by the existing `approve_name`. Every other field
  keeps its typed validator and is not touched.
- Deleted: the token forms T1 to T4, `retained`, the all-leaf `has_remote` walk, the token row
  A6 and the old mutation M11. With them goes the third spelling of the digest grammar that
  was named as a design finding.
- `Name.shown` stays on `approve_name`. `Member.shown` checks `local_form` first.
- L1 allows a single `/` or `\` between segments, so the corpus value `data\out\ledger.txt`
  still exports as `ledger.txt` and X17 no longer conflicts with `test_export.py`.
- The envelope is projected to its known keys. Unknown envelope, label, link and producer keys
  are dropped, and the record is listed in `unstripped`.
- A new sentry (G3) proves that every loose name or path type in a writable kind's write model
  sits at a declared position. It found one gap on main: run-result `sample.scratch`.
- Maintainer decisions from revision 4 stay: Q1 = B (a value that is not provably local shows as
  `(remote location)`, no host), and the allowlist replaces the URL detector.

## 1. Problem

`decoy_engine.records.export_lines` without `keep_paths` promises "a record carries no raw path or
locator". On `ecb01f046` it breaks that promise in six ways:

1. `_export_rules.py:23` `file_name` keeps the last segment, split on `/` and `\`. Nothing asks
   first whether the value is local, so `https://h/hook/<T>` and `https:\\h\hook\<T>` export as
   `<T>`, and `//id.example/callback?access_token=<T>` exports as `callback?access_token=<T>`.
   The same function reduces `labels.pipeline` (`_export.py:212` to `:215`).
2. Only path pointers are touched. Evidence names (`input_fingerprints`, `output_fingerprints`
   and `row_counts` keys, `strategies[].table`, `timings[].column`, `key_label`) are the bare
   `Name` type (`records/_payloads.py:40`, any non-empty `StrictStr`), so a URL with userinfo
   builds, decodes and leaves unchanged.
3. `_kinds.py:53` to `:55` keeps a structured warning's `column`; it only empties `detail`.
4. `RecordEnvelopeRead` ignores unknown keys at every level, and `_export.py:194` copies the raw
   envelope, so an extra label, link, producer or top-level key leaves as it was stored.
5. `_config_text/_refusal.py:157` `_is_url` sees only `://` and a leading `//`, so
   `Member("https:/h/hook/<T>").shown()` gives `<T>`.
6. Run-result `sample.scratch` (`run_result/_model.py:378`) is a `RelPath` that is not in
   `_RUN_RESULT_PATHS` (`_kinds.py:34`), so it leaves unreduced. Its `RelPath` accepts
   `https:/h/hook/<T>` (each part passes `approve_name`, `run_result/_model.py:69`).

### 1.1 Reuse inventory

Reused: `KindSpec.path_fields`, `locator_fields` and `pointer_rule` (which fields are paths and
locators), `reasons.approve_name` (`reasons/_record.py:84`, the name rule, unchanged),
`_evidence_scrub` (warning detail and layout), `_strip` and `export_lines` (digest, id and link
rewriting, the `unstripped` and `withheld_records` header fields), today's `file_name` (as
`_file_name`, for values that pass the allowlist), and the envelope models' own field sets
(`records/_envelope.py:45` to `:86`) as the list of known envelope keys.

Searched and not reused: `fileaccess.position_key` (joins a config position);
`_config_text.passthrough` (classifies memory and disk failures); `reasons.approve_ref`
(`reasons/_record.py:73`, a stricter identifier shape that refuses spaces and Unicode, so it
would rename real column names); `S3Source._endpoint_is_a_host` (`config/_sources.py:295`, a
config validator; follow-up); the `urlsplit` uses in `config/_targets.py` and
`secret_providers/_types.py` (parse config input, display nothing).

## 2. Guarantee and non-goals

In the bytes of a default export (no `keep_paths`):

- every value at a **location** position (a kind's `path_fields`, and `labels.pipeline`) is
  accepted by `local_form` and then reduced to its file name, or it is P;
- every value at a **name** position (a kind's `name_fields`, and the header `refs` keys) is
  accepted by `approve_name`, or it is P or a numbered variant from the record's allocator;
- every other field holds a value its typed validator accepted at build and decode, unchanged;
- the envelope holds only the keys its models declare.

Every retained map entry keeps its association. Every exported record decodes as a known record
and its id and payload digest verify. With `keep_paths` the output is unchanged from today.
`Member.shown()` shows a value that `local_form` refuses as `<file>`. `Name.shown()` is
unchanged.

Non-goals:

- Free text is not scanned for spans. A refused value is replaced whole.
- Credential text inside a declared field (F31 class, section 9). A rule on locations and names
  cannot tell a token from a word.
- `manifest_hash` inside an exported evidence payload is not recomputed (today's behavior).
- The CLI display boundary (#416), `approve_name` itself and the S3 endpoint validator.
- Hostile input (V1 threat model: accidental leaks only). Look-alike letters, such as a
  Unicode letter shaped like `/`, are word characters and pass (section 9).

## 3. Behavior

### 3.1 The location rule: `local_form(value) -> str | None`

New module `src/decoy_engine/reasons/_location.py`, beside `approve_name` in `_record.py`.
`local_form(value)` returns `value` when `value` is a `str` that `re.fullmatch`es one of the
forms below, else `None`. It never raises and never decodes. All patterns use `fullmatch`, so
`$` before a trailing newline cannot accept a value (recurring defect 1).

`SEG = [\w.\-]+(?: [\w.\-]+)*`. `\w` is Python's Unicode word class (letters, digits and `_`).
A segment holds word characters, `.` and `-`, with single inner spaces (Q1). `SEP = [/\\]`, one
character.

| Form | Pattern | Examples |
|---|---|---|
| L1 plain | `SEP?` `SEG` `(?:SEP SEG)*`, written without spaces | `claims`, `pipelines/claims.yaml`, `/work/x.csv`, `data\out\ledger.txt` |
| L2 drive, `/` | `[A-Za-z]:/SEG(?:/SEG)*` | `C:/Users/a/x.csv`, `a:/b` |
| L3 drive, `\` | `[A-Za-z]:\\SEG(?:\\SEG)*` (Q1) | `C:\Users\a\x.csv` |

What the forms exclude: two separators in a row (`//`, `\\`, `/\`, `\/`) anywhere, `:` outside
the drive prefix of L2 and L3, `% @ ? # ; = ( ) +`, control characters, empty segments, and
leading or trailing spaces. So `https:\\h`, `https:\/\/h` and `https:/h` fail on `:`, and
`\\server\share` fails on the doubled separator.

`REMOTE_LOCATION = "(remote location)"` (P). `is_remote(v)` is `local_form(v) is None`. Both are
defined once, in `_location.py`, so no caller keeps its own copy of the test. P itself is not
in the shape (it holds parentheses); `export_name(P)` is P, so the rule is a fixed point.

### 3.2 The two declared classes

**Locations.** The positions are `KindSpec.path_fields` (the lists on main plus one addition
below) and `labels.pipeline`. `export_name(v)` is `_file_name(v)` (today's basename) when
`local_form(v)` is not `None`, else P. `file_name` becomes `_file_name`, and `export_name` is
its only caller. Every location type accepts P: evidence `RelPath` and sample-run `PathText`
(`_payloads.py:41`, `:43`), run-result `RelPath` (one part that passes `approve_name`), and the
scan-set descriptor path fields.

Added to `_RUN_RESULT_PATHS`: `/payload/sample/scratch` (problem 6). A local scratch folder now
exports as its file name, like the other run-result paths. This is a named change of a clean
record (3.5, changelog).

**Names.** New field `KindSpec.name_fields: tuple[str, ...] = ()`, JSON-pointer patterns like
`path_fields`. A final segment `~keys` selects the keys of the map it reaches (`~k` is not a
JSON Pointer escape, so the segment cannot clash with a real key). `__post_init__` checks that
each pointer starts with `/payload/`, that `~keys` appears only last, and that a reserved kind
declares none. Evidence declares every `Name` position of `EvidencePayload`
(`_payloads.py:81` to `:139`), because G3 requires it:

```
/payload/run_id                      /payload/warnings/*            (bare form; the scrub drops it)
/payload/run_timestamp               /payload/warnings/*/code
/payload/cli_version                 /payload/warnings/*/provider
/payload/engine_version              /payload/warnings/*/column
/payload/key_label                   /payload/timings/*/strategy_type
/payload/input_fingerprints/~keys    /payload/timings/*/column
/payload/output_fingerprints/~keys   /payload/strategies/*/table
/payload/row_counts/~keys            /payload/strategies/*/column
                                     /payload/strategies/*/strategy
```

Every corpus value at these positions passes `approve_name` (`0.9.0`, a UUID run id,
`2026-11-08T12:00:00.123456+00:00`, `faker.name`, `prod-key`, `médecins`), and so does
`0.4.0.dev3+g1a2b3c`, so clean evidence keeps its bytes (X17). Run-result, sample-run and
scan-set declare no name fields: their names are `SafeName` (already `approve_name` at build) or
plain `str` (scan-set, section 9).

**The allocator** (one per record). Every value at a name position that `approve_name` accepts
is kept and reserved, and so is every `labels.tables` entry (a `SafeName`, so a payload name
never takes a name a label already uses). Literal P forms are accepted by `approve_name`, so
they are kept and reserved too. Sort the distinct refused raw strings by Unicode code point.
Give each one P if free, else the first free `(remote location) (n)` from 2. Reserve each
assignment. The map is keyed by exact raw text and applied at every name position of the
record, so a `row_counts` key and the `strategies[].table` that names it get the same name.
Both placeholder forms fit `Name` and `SafeName`.

**Everything else** keeps its typed validator: digests, timestamps, versions, enums, counts,
the scan-set `delimiter`, layout `pad`, the envelope's `producer`, `created_at`,
`invocation_id`, `kind`, `payload_schema`, links and the other labels. The export does not read
or change them.

**Config refusals.** `Member.shown()` returns `<file>` when the value is not a `str` or
`is_remote(value)`, else today's basename and `approve_name` display. `_is_url` is deleted.
`Name.shown()` is unchanged (`approve_name`).

**Logging.** None. The codec writes no log lines and this change adds none.

### 3.3 Order in the default export, and `remote_changed`

1. Validate and project the payload (today). Call the result `projected`.
2. `remote_changed` is true when, in `projected`, a location position holds a `str` `v` with
   `is_remote(v)` and `v != P`, or a name position holds a `str` that `approve_name` refuses. It
   reads only declared positions and is computed before the rule, so it does not depend on what
   the rule did. A record exported twice is not listed again (P stays P).
3. Run the kind's `export_rule` (scrub, path fields through `export_name`, locator drop).
4. The declared pass, in `_strip`, for every writable kind: each `str` at a `path_fields`
   pointer goes through `export_name` (a no-op after `pointer_rule`, and the guard for a future
   kind with a custom rule); then the record allocator (3.2) is built and applied to each
   `name_fields` position.
5. Validate the result against the write model. Withhold on refusal (the existing withhold,
   listed in `withheld_records`). Write the pass output itself, not a model dump, so unset
   fields are not inserted.
6. Return the output, `changed` (output differs from the original payload) and the loss flag
   (`locator_removed or remote_changed`).

### 3.4 Envelope and labels

In a default export, `export_lines` builds each record from the known envelope keys only:
the top-level fields of `RecordEnvelope`, the fields of `Producer` inside `producer`, of
`Labels` inside `labels`, and of `Link` inside each `links` entry. The key sets come from the
models' `model_fields`, not a second list. Values of known keys are copied unchanged.

- `envelope_dropped` is true when any key was left out.
- `labels.pipeline` goes through `export_name`. `pipeline_remote` is true when it was refused
  and was not already P. P fits the label's `RelPath`.
- Any drop or label edit sets `changed` and `stripped_any`. Recompute the record id before
  filling `id_map`, `source_id` and `unstripped`.
- The record goes under `unstripped` when `locator_removed or remote_changed or
  envelope_dropped or pipeline_remote`, and sets `paths_stripped`. A basename-only label change
  sets `changed` and `paths_stripped` as today, without `unstripped`.
- Header `refs` (`_export.py:231`): the caller's ref names are names. The allocator rule with
  `approve_name` runs over them in a separate header scope. Each target keeps its id rewrite. A
  renamed ref sets `paths_stripped`; a ref alone adds no record to `unstripped`.
- `keep_paths`: no projection, as today (X11).

### 3.5 Today versus after

| Value (where) | Today | After | Row |
|---|---|---|---|
| `https://h/hook/T`, `https:\\h\hook\T`, `https%3A%2F%2Fh%2Fhook%2FT` (location) | `T` or the text | P | R1, R2, R3 |
| `https://u:T@h/x` (fingerprint or `row_counts` key, warning column) | copied as is | P | X3, X4 |
| `s3://bucket/prefix/f.parquet`, `https://intranet.corp/x/f.csv` (location) | `f.parquet`, `f.csv` | P; no host | R6, R7 |
| `labels.pipeline = https:/h/hook/T` | `T` | P | X8 |
| run-result `sample.scratch = https:/h/hook/T` | copied as is | P | X12 |
| unknown envelope, label, link or producer key | copied as is | absent | X13 |
| a record holding any refused value or a dropped key | not in `unstripped` unless a locator was dropped | in `unstripped` | X9 |
| `Member("https:/h/hook/T").shown()` | `T` | `<file>` | M1 |
| local names and paths in the shape, including `data\out\ledger.txt` | file name or unchanged | the same | A1 to A8 |
| TSV `delimiter = "\t"`, version `0.4.0.dev3+g1a2b3c`, layout `pad = " "` | unchanged | unchanged | X17, G1 |
| **Newly reduced:** run-result `sample.scratch = .decoy/sample/abc` | copied as is | `abc` | X12 |
| **New over-redaction:** local paths with `@ ? # %` (`payroll?year=2026.csv`, `payroll#2026.csv`, `/tmp/x/payroll@2026.csv`, `C:/Users/a@b/x.csv`, `report%2F2026.csv`) | the file name | P (and `<file>` in `Member.shown`) | O1 |
| **New over-redaction:** doubled or leading-double separators (`/var/run//x/output.csv`, `///x`, `//tmp/x.csv`, `\\server\share\f.csv`) | the file name | P | O2 |
| **New over-redaction:** a colon outside a drive (`customer:/data/t.parquet`, `file:/run/secrets/x`) | the file name | P | O3 |

Names do not change class: a name `approve_name` accepts today (`Amount ($)`, `a  b`, NFD
`médecins`) is kept. The CLI A6 fixture (`//tmp/...` paths) runs `verify`, which reads raw
stored values, not a default export, so A6 is unaffected.

## 4. Failure modes

1. The basename is taken before the local check (`_export_rules.py:23`).
2. A name position is not declared, or the pass skips it.
3. The location shape is too wide: a doubled separator, `:`, `%`, `@`, `?` or `#` slips in.
4. A partial match (`match`, `search` or a `$` anchor) accepts a value with a refused tail.
5. Unknown envelope, label, link or producer keys leave.
6. Two names collide and one entry is lost.
7. A placeholder does not fit its field type, and real records are withheld.
8. A changed payload or envelope is not rehashed, or a link is not rewritten.
9. `keep_paths` output, the claim rule or withholding changes.
10. A new kind, or a new loose field in a kind's model, is outside every declared list.
11. A second check (`_is_url`, a second location test) drifts from the rule.
12. `remote_changed` is computed from the output, so a record is left out of `unstripped`.
13. A second export changes the first export's output.
14. The rule judges a value that is not a location or a name (the round 4 class).

## 5. Acceptance tests

Red before green: R1 to R8, X1 to X14, X16, X17, M1 and G3 fail on `ecb01f046` (X17 and the R
and A rows at least because `export_name` and the golden comparison do not exist yet). N1 and G1
part 1 are regression guards and pass on main. Builders may add tests; none of these may be
weakened. The sentinel is the lowercase word `marker` (written `T` below). Each refusal row
asserts the sentinel is absent and checks the expected output.

### 5.1 Unit table (`tests/unit/reasons/test_location.py`)

"Path" is `export_name(v)`. "Name" is the result at the evidence `row_counts` key position in a
record with no other refused names, so it tests the pass and the allocator, not `approve_name`
alone. Path accept rows also assert `local_form(v) == v`; path refuse rows assert `None`.

| # | Class | Input | Path | Name |
|---|---|---|---|---|
| A1 | plain paths | `/work/pipelines/claims.yaml`, `pipelines/claims.yaml` | `claims.yaml` | refused (`/`): P |
| A2 | drive, `/` | `C:/Users/a/x.csv`, `a:/b` | `x.csv`, `b` | refused: P |
| A3 | drive, `\` | `C:\Users\a\x.csv` | `x.csv` | refused: P |
| A4 | Unicode | `/data/médecins/out.csv` (NFC), `médecins` | `out.csv`, `médecins` | `médecins` unchanged |
| A5 | inner space (Q1) | `First Name`, `/data/q3 report/x.csv` | `First Name`, `x.csv` | `First Name` unchanged |
| A7 | values that must not move | `0.9.0`, `faker.name`, `cli-local-1`; for names also `0.4.0.dev3+g1a2b3c`, P and `(remote location) (2)` | unchanged | unchanged |
| A8 | single backslash, relative | `data\out\ledger.txt`, `data/out\x.csv` | `ledger.txt`, `x.csv` | refused: P |
| R1 | backslash URL | `https:\\h\hook\T` | P | P |
| R2 | JSON-escaped | `https:\/\/h\/hook\/T` | P | P |
| R3 | percent-encoded | `https%3A%2F%2Fh%2Fhook%2FT` | P | kept (section 9, V2) |
| R4 | userinfo | `https://u:T@h/x` | P | P |
| R5 | query or fragment | `//id.example/callback?access_token=T` | P | P |
| R6 | `//` | `//server/share/T.csv` | P | P |
| R7 | colon | `https:/h/hook/T` | P | P |
| R8 | control character | `a/b.csv\nT`, `T\x00`, `"marker\n"` | P | P |
| O1 | over-redaction, `@ ? # %` | the O1 values of 3.5 | P | not a name case |
| O2 | over-redaction, separators | the O2 values of 3.5 | P | not a name case |
| O3 | over-redaction, colon | the O3 values of 3.5 | P | not a name case |

Row A6 (token forms) is deleted with T1 to T4.

Properties (Hypothesis) in the same file:

- **H1 output alphabet.** For any text `v`, `export_name(v)` is P or accepted by `local_form`,
  and `local_form(v)` is `None` or `v`.
- **H2 secret never appears.** Locations: text = prefix + carrier + suffix, where the carrier
  holds `S` (a generated word) next to one of `//`, `\\`, `/\`, `\/`, `%`, `@`, `?`, `#`, `:`
  (not as a drive prefix) or a control character. These are outside every accepted form; a
  single `/` or `\` is not a carrier. `S` is absent from `export_name` and from each location
  position of each kind's export. Names: the carrier holds `S` next to a character
  `approve_name` refuses (`/`, `\`, `;`, `=`, `@`, a control character); `S` is absent from each
  evidence name position.
- **H3 accepted values keep today's output.** Values generated from L1, L2 and L3 are accepted,
  and `export_name(v) == file_name_on_base(v)` (a copy of today's function in the test).
- **H4 fixed point.** `export_name(export_name(v)) == export_name(v)`, and exporting an
  exported record leaves it unchanged (failure mode 13).
- **H5 no raise.** `local_form`, `export_name` and the declared pass return for any text,
  including lone surrogates.

Display rows (`tests/unit/config_text/test_config_refusal.py`, extended):

- **M1.** `Member(v).shown()` is `<file>` for R1 to R7, for `dir/%2F%2Fh%2FT` and for
  `payroll#2026.csv`. It is `claims.yaml` for `pipelines/claims.yaml`. `_is_url` no longer
  exists.
- **N1 (guard).** `Name(v).shown()` is `<name>` for R1, R2, R4, R5 and R7, and stays `email` and
  `First Name`. The percent row moved to section 9.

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
| X9 | each of X1 to X8, X12 and X13 | `unstripped` lists `{id: <new>, source_id: <raw id>}`, `paths_stripped` true, `withheld_records == ()`; a record with local values only is not in `unstripped` |
| X10 | X1 to X8 in one export, with a sample-run record linked to the evidence record | zero `marker` bytes; every line decodes as known; ids and digests verify; the link points at the new evidence id |
| X11 | X10 and X13 with `keep_paths=True` | each planted field and extra key holds its exact original value; canonical bytes equal the input; `unstripped == ()` |
| X12 | run-result `links.log.path = https:/h/hook/T` and `sample.scratch = https:/h/hook/T`; sample-run `scratch_dir = https://u:T@h/x`; a second run-result with `sample.scratch = .decoy/sample/abc` | the three planted values are P and both planted records are in `unstripped`; the local scratch is `abc` and that record is not in `unstripped`; all decode as known |
| X13 | re-sealed envelope with an extra label entry `"https://h/hook/T": "local"`, an unknown top-level key `note: "Bearer T"`, an unknown key in a link entry and one in `producer` | all four keys absent; known keys unchanged; the record is in `unstripped`; it decodes and its new id verifies |
| X14 | `row_counts` key `https://a:T@h/x` with count 7 and `strategies[0].table = https://b:T@h/y`; labels `tables: ["(remote location)"]` | count 7 at `(remote location) (2)` (P is reserved by the label); strategy table `(remote location) (3)` |
| X16 | header refs with two names `approve_name` refuses and literal P, targeting distinct records | correct rewritten targets, three distinct names, no sentinel; with `keep_paths` the caller names stay |
| X17 | clean records, one per writable kind: the evidence corpus as stored (it holds `data\out\ledger.txt`) with a fixed-width layout (`pad: " "`); a TSV scan-set (`delimiter: "\t"`, as in `test_scan_sample_parity.py:43`); a run-result with producer `cli_version` and envelope `producer.version` `0.4.0.dev3+g1a2b3c` and no sample marker; a sample-run | each wrapper line (record and `source_id`, which is the raw id where main reduces a path) is byte for byte equal to golden lines captured from the base engine at the same timestamp; the header's `unstripped` and `withheld_records` are empty. A second export of those lines yields the same record bytes with `source_id` null and an empty `unstripped` |

Row X15 (percent-encoded `labels.tables`) moved to section 9: `labels.tables` is `SafeName`,
and `approve_name` accepts `%`.

These existing tests stay green and unchanged: `test_export.py` (file names, ids, links, logs,
SEC-1 to SEC-3; its `ledger.txt` assertion holds because L1 accepts a single `\`),
`test_evidence_export.py`, `test_scan_set_export.py` (claim rule and locator drop) and
`test_corpus.py`.

### 5.3 Guard tests (`tests/sentry/test_record_export_rules.py`, extended)

- **G1 every kind.** A test-local builder per writable kind: the evidence corpus,
  `sample_payload`, the TSV scan-set and a run-result with the dev version. The builder map must
  equal the non-reserved kinds in `registered_kinds()`, so a new kind without a builder is red.
  Part 1: each clean record exports, is not withheld, keeps every value outside the declared
  positions, and `read_export` decodes the finished line as known. Part 2: an opaque
  reserved-kind record is withheld.
- **G2 one rule, one caller.** AST walk of `src/decoy_engine/records/`,
  `src/decoy_engine/_config_text/` and `src/decoy_engine/reasons/`: `_is_url` does not exist;
  `_file_name` is referenced only inside `export_name`; `_strip` calls the declared pass;
  `Member.shown` calls `is_remote`; no module imports `urllib` (the rule needs no decoding). A
  seeded self-test feeds `import urllib.parse` and `from urllib.parse import unquote` and
  expects red.
- **G3 declared positions.** For each writable kind, walk its write model's fields recursively
  (through `Optional`, unions, tuples, lists, dict keys and values, and nested models) and
  collect the pointer of every position typed `records._payloads.Name`,
  `records._payloads.RelPath` (`PathText` is the same object) or `run_result.RelPath`. Each
  pointer, with `~keys` for a dict key, must be in that kind's `path_fields`, `name_fields` or
  `locator_fields`. A seeded self-test adds a model with an undeclared `Name` field and an
  undeclared `dict[Name, int]` key and expects red. On `ecb01f046` G3 is red for evidence (no
  `name_fields`) and for run-result (`/payload/sample/scratch`).

G3 replaces revision 4's G1 part 2 (a carrier planted in every leaf), which tested the all-leaf
walk that revision 5 deletes.

### 5.4 Seeded mutations (complete list)

Each runs on the final head, the head is recorded (recurring defect 9), and each must turn the
named tests red. The witness named first is deterministic.

| # | Mutation | Red | Class (section 11) |
|---|---|---|---|
| M1 | delete the name half of the declared pass in `_strip` | X3, X4, X6, H2 | 1 |
| M2 | `_reduce` calls `_file_name` in place of `export_name` | X1, X2, G2 | 1 |
| M3 | widen the segment class with `%` and `:` | R3, R7, O1, O3, H2 | 1 |
| M4 | `fullmatch` replaced by `match` with a `$` anchor | R8 (`"marker\n"`), H2 | 1 |
| M5 | separators may repeat between segments (`SEP+` in L1) | O2 (`/var/run//x/output.csv`), H2 | 1 |
| M6 | skip the envelope projection | X13, X9 | 1 |
| M7 | `remote_changed`, `envelope_dropped` and `pipeline_remote` always False | X9 | 8 |
| M8 | allocator built per dict | X7 | 5 |
| M9 | allocate only dict keys; map refused name leaves to plain P | X6, X14 | 5 |
| M10 | `Member.shown` back on `_is_url` | M1 (`https:/h/hook/T`), G2 | 1 |
| M11 | remove `/payload/sample/scratch` from `_RUN_RESULT_PATHS` | X12, G3 | 4 |
| M12 | `export_name` returns P for every value | A1 to A5, A8, H3, X17 | 9 |
| M13 | remove `/payload/warnings/*/column` from evidence `name_fields` | X4, G3 | 4 |

M4's witness is the R8 value `"marker\n"`: an otherwise valid value with a lone trailing
newline. M5's witness is O2's internal doubled separator. X2 is not a witness: it still holds
`?` and `=`, so widening the separator alone does not let it pass.

### 5.5 Test depth

T0 per edit, T1 per commit. The slice head runs the full suite, diffed against the saved main
baseline, because the change touches serialization (export record bytes) and sentry tests.

### 5.6 Recurring defect classes

1 (anchored): `fullmatch` only; R8 (`"marker\n"`) and M4. 2 and 4: the export validates with the
strict write model and decodes with the derived read model. 3: no exception path exists;
nothing is caught. 5: G2 normalizes import spellings. 6: `records` and `_config_text` import
from the `decoy_engine.reasons` package, not `_location`. 7: no CI change. 8: local values that
keep their output are A1 to A8 and X17; values that change are O1 to O3 and the scratch
reduction, named in 3.5. 9: section 5.4. 10: no allowlisted helper is added. 11: no cap or
ratchet moves.

## 6. Established solutions

- **Allowlist over denylist.** OWASP Input Validation Cheat Sheet ("allow list validation") and
  CWE-184 (Incomplete List of Disallowed Inputs). Revisions 1 to 3 were a denylist, and each
  review found a missed spelling (backslash, JSON escape, percent layers), which is the CWE-184
  pattern.
- **Validate each field against its own type.** The same OWASP cheat sheet asks for validation
  per field against its expected format. Revision 4 ran one format over every field, which is
  the round 4 class. Revision 5 gives each field one owner: its typed validator, or the location
  rule or name rule at a declared position.
- **Withhold, do not reduce.** The engine already removes a bucket, region and endpoint from a
  default export as locators (`config/_sources.py:271` to `:280`, `_kinds.py:85` to `:90`). A
  value that is not provably local follows the same pattern. sentry-python `sanitize_url` and
  pip `redact_auth_from_url` keep the host and path; an incoming-webhook URL carries its secret
  in the path, so that is not safe here.
- **Query tokens.** RFC 6750 section 2.3 and RFC 6749 section 4.2.2 carry `access_token` in the
  query and the fragment. `?` and `#` are outside the shape, so no parameter list is needed.

Custom code that remains: the shape table in 3.1 and collision-free names.

## 7. Design notes

- **One rule per class, one place each.** `local_form` and `is_remote` are the engine's one
  location check; `approve_name` stays the one name check. `_is_url` is deleted.
- **Placement in `reasons`.** `reasons` is tier 6 and a leaf that imports no engine code (CODEMAP
  line 86). `_config_text` (tier 5), `config` (tier 4) and `records` (tier 1) can import it, and
  `approve_name` already sits there.
- **Choke point by construction.** `_strip` runs the declared pass after any kind's rule, the
  envelope is projected for every record, and G3 fails when a loose name or path type appears
  at an undeclared position. A new kind or field cannot skip the rule without turning G3 red.
- **Structure is not judged.** Typed fields keep their validators, so a version, delimiter,
  digest or timestamp cannot be turned into P and withheld. G1 part 1 proves it for each kind.
- **No new abstraction.** `local_form`, `is_remote`, `REMOTE_LOCATION`, `export_name`, the
  declared pass and `KindSpec.name_fields`. No flag arguments.

## 8. Files, placement and size

| File | Change | Lines now | Lines after |
|---|---|---|---|
| `src/decoy_engine/reasons/_location.py` | new: `local_form`, `is_remote`, `REMOTE_LOCATION`; docstring with the `Pattern:` line | 0 | ~40 |
| `src/decoy_engine/reasons/__init__.py` | export the three names | 141 | ~145 |
| `src/decoy_engine/_config_text/_refusal.py` | `Member.shown` uses `is_remote`; delete `_is_url` | 305 | ~302 |
| `src/decoy_engine/records/_registry.py` | `KindSpec.name_fields` and its `__post_init__` checks | 101 | ~112 |
| `src/decoy_engine/records/_kinds.py` | evidence `name_fields`; `/payload/sample/scratch` in `_RUN_RESULT_PATHS` | 147 | ~170 |
| `src/decoy_engine/records/_export_rules.py` | `_file_name`, `export_name`, the declared pass (pointer walk with `~keys`, allocator); `_reduce` uses `export_name` | 91 | ~160 |
| `src/decoy_engine/records/_export.py` | `_strip` steps 2 to 6, envelope projection, label rule, `unstripped`, ref names | 325 | ~370 |
| `tests/unit/reasons/test_location.py` | new: A, R, O rows and H1 to H5 | 0 | ~170 |
| `tests/unit/config_text/test_config_refusal.py` | M1, N1 | - | +20 |
| `tests/unit/records/test_export_remote.py` | new: X1 to X14, X16, X17 | 0 | ~320 |
| `tests/unit/records/data/export_parity/` | new: golden lines for X17, captured on the base commit by a script named in the test docstring | 0 | 4 files |
| `tests/sentry/test_record_export_rules.py` | G1, G2, G3 and their self-tests | 57 | ~200 |
| `changelog.d/engine-export-remote-path.md` | new fragment: `### Security (Default export drops non-local locations, ENGINE-EXPORT-REMOTE-PATH E1, 2026-11-28)`, checked by `scripts/dev/check_fragment.py`; it names O1 to O3, the scratch reduction and the dropped unknown envelope keys | 0 | ~12 |
| `docs/methodology-registry.yaml` | entry for `reasons/_location.py`, pattern "Allowlist validation (OWASP Input Validation Cheat Sheet; CWE-184)" | - | +6 |
| `CODEMAP.md` | line 86: `reasons/` gains `_location.py` (the one local-location rule) | - | 1 line |

New files: `_location.py` beside `reasons/_record.py`; `test_location.py` in `tests/unit/reasons/`;
`test_export_remote.py` beside `tests/unit/records/test_evidence_export.py`; the golden lines
under `tests/unit/records/data/`; the fragment in `changelog.d/`. Every module stays under 600
lines. No new top-level package, so the import-layer contract does not change. No new baseline,
census, allow-list or ratchet row. The registry entry is required by
`test_methodology_citations.py` and is not a ratchet.

## 9. Named limits and follow-ups

Over-redacted on purpose: the O1 to O3 rows of 3.5. These are local paths that worked today and
now show P. They are listed in the changelog fragment.

Known limits (V2-LOG):

- **Credential text inside a declared field** (F31 class). A `Bearer <token>` value in a name
  field passes `approve_name`, and in `Member.shown` it passes `local_form`. An origin-relative
  webhook path (`/services/team/channel/<token>`) in a location field fits L1, and its file name
  (the token) is kept. Neither is a remote location, and main behaves the same. A value-level
  secret check belongs to F31, not to this row. Envelope extras with such text are dropped
  (X13).
- **Percent-encoded names.** `approve_name` accepts `%`, so
  `Name("https%3A%2F%2Fh%2Fhook%2FT").shown()` returns the text (the old N1 percent row), a
  percent-encoded `labels.tables` entry or `SafeName` map key leaves unchanged (the old X15 and
  the old X12 key part), and an evidence name position keeps it (R3, Name column). The fix is
  the `approve_name` follow-up below. A percent-encoded location is P (R3, X8).
- **Scan-set names are plain `str`** (`profiling/_scan_core.py:83`, `:149`, `:166`). They are
  kept as on main. Declaring them needs referential integrity across relationship facts, key
  candidates and quasi-identifier groups; it is a 1.x row with its own plan.
- A host path with no scheme, no `//` and no `?` (`id.example/callback/T`) fits L1 and its file
  name is kept. A local path has the same shape, so no shape rule can tell them apart.
- Look-alike Unicode letters for `/` or `:` are word characters and pass. Out of scope under the
  V1 threat model (accidental leaks only).
- **G3 checks membership across the field lists, not the class** (noted on revision 5). A
  `Name` position listed in `path_fields`, or a path listed in `name_fields`, passes G3 but goes
  through the wrong rule. A later G3 can map each loose type to the one list it belongs in.

Named follow-ups (1.x rows, not E1):

- `reasons.approve_name` and `approve_ref` could refuse `%` or call `local_form` on parts. That
  changes which stored `SafeName` values build and decode, so it needs its own plan with a
  stored-record check.
- `S3Source._endpoint_is_a_host` (`config/_sources.py:295`) keeps its own check. It is a config
  validator; moving it changes config acceptance.

## 10. Slices

One engine slice, **E1**, R2: the rule, the declared classes, the envelope projection, the
`Member` change, all tests, the golden lines, the changelog fragment, the registry entry and the
CODEMAP line. The parts carry the same risk and the same tests.

Plan: an independent re-check of the revision 5 delta only. Round 5 is past the two-round cap; this is
the one extra pass the cap allows for V1 findings, after the advisor's redesign. Code:
risky-tier review. Gate: T1 plus the full suite on the exact head, and the mutations of 5.4 on
that head.

The row closes after E1 merges, with the engine release and the CLI repin under the
engine-repin checklist (CLI plan section 8).

**CLI plan note.** CLI plan rows 57 to 60 expect `(remote location)` for the engine export:
rows 57 and 58 are location fields (`pipeline_path`, a fingerprint `path`), rows 59 and 60 are
name fields (a fingerprint or `row_counts` key, a warning `column`). The CLI plan file still
shows the old example values (the host) for those rows. It must be edited to match before the
repin.

## 11. Defect classes (plan contract catalog)

| # | Class | Closing structure | Proof (test) | Mutation |
|---|---|---|---|---|
| 1 | Value-bearing output (paths, tokens, userinfo in export bytes and refusal text) | `local_form` at location positions, `approve_name` at name positions, envelope projection, all in `_strip` and `export_lines` for every kind | R1 to R8, X1 to X14, X16, M1, H2 | M1, M2, M3, M4, M5, M6, M10 |
| 2 | Cleanup on an exit path | N/A: the codec is pure, holds no resource and writes no file | none needed | none |
| 3 | State machine and concurrency | N/A: no shared state; `export_lines` builds local lists per call | none needed | none |
| 4 | Route parity and silent fallback | every writable kind passes the same pass; every loose name or path type is at a declared position; a type refusal ends in the existing withhold, listed in the header | G1, G3, X12 | M11, M13 |
| 5 | Referential integrity | one allocator per record for refused names, with label reservations | X3, X6, X7, X14 | M8, M9 |
| 6 | Untrusted producer | `local_form` never raises and never decodes; anything outside the shape is refused | H2, H5, R8 | M3, M4 |
| 7 | Check then use on a path (TOCTOU) | N/A: no file system access; the codec only reads strings | none needed | none |
| 8 | Weak tests and overclaimed evidence | red-first list in section 5; every refusal row asserts the sentinel absent and a positive value | rows run red on `ecb01f046` first | M7 (drop the loss flags) |
| 9 | Behavior-preserving refactor drift | accepted values and typed fields keep today's output; changed values are named (O1 to O3, scratch) | A1 to A8, H3, X17, G1, existing export tests | M12 |
| 10 | Frozen contract drift | header and envelope schemas unchanged; values only, plus unknown keys dropped (section 13) | `test_corpus.py` export sample reads whole; frozen schema snapshots unchanged | add a header field: snapshot red |

## 12. Enumerations

### 12.1 Exit paths

- A record that validates after the pass: exported (`_export.py:204` to `:221`).
- A record whose passed payload fails its write model: withheld (G1 part 1 proves no clean
  record of a current kind does).
- A record with no rule or a payload that does not fit: withheld (`_export.py:183` to `:186`).
- `keep_paths`: no rule and no projection run; claim rule only (`_export.py:188` to `:193`).

### 12.2 Routes

- Default export through `_strip` and the kind's `export_rule` (`_export.py:127`).
- `keep_paths` export (`_export.py:188`).
- Refusal display through `Member.shown` (`_config_text/_refusal.py:169`); `Name.shown`
  (`:139`) is unchanged.

### 12.3 FK shapes

N/A: the change touches record export and refusal text only; no table data or keys are joined.

### 12.4 Fields

- Locations: evidence path fields (`records/_kinds.py:27` to `:33`), run-result and sample-run
  path fields (`:34` to `:35`, plus `/payload/sample/scratch`), scan-set descriptor paths
  (`:89`), `labels.pipeline` (`records/_envelope.py:54`).
- Locators: scan-set descriptor locators (`records/_kinds.py:90`).
- Names: the evidence `name_fields` of 3.2 (every `Name` position of `_payloads.py:81` to
  `:139`), header `refs` keys (`_export.py:83`).
- Reserved names: `labels.tables` (`records/_envelope.py:55`).
- Envelope keys: the fields of `RecordEnvelope`, `Producer`, `Labels` and `Link`
  (`records/_envelope.py:45` to `:86`); any other key is dropped.
- Typed fields: everything else, unchanged.

### 12.5 Output surfaces

- The record lines of a default export (canonical JSON bytes).
- The header line (`unstripped`, `withheld_records`, `refs`; caller names mapped to ids).
- Config refusal text and its `path` (`Member.shown`; `Name.shown` unchanged).
- Job-log lines: never written without `keep_paths` (`_export.py:242` to `:245`).

## 13. Frozen contracts

- `decoy-library-export/v1` and `decoy-record/v1` are frozen tags
  (`docs/compatibility-contract.md`, section 3). Both schemas and every declared field stay.
  Only the values a default export writes change, and keys the envelope models do not declare
  are left out of a default export. A reader of either version reads both outputs, because the
  read models already ignore unknown keys.
- `ExportHeader` keeps its fields. `unstripped` gains entries for records that held a refused
  value or an undeclared key, which its meaning (a lossy strip the reader should know about)
  already covers.
- `keep_paths` output is byte for byte unchanged (X11). Clean records are unchanged (X17), except
  a run-result `sample.scratch`, which is now reduced like the other run-result paths.
- `cli-local-1` and the other payload schemas do not change.

## 14. Pre-mortem

1. A local-looking value with a secret fits the shape (`id.example/callback/T`, a bearer token
   in a name): named limits in section 9.
2. The shape is widened later for a new local name and lets a marker through: M3, H2.
3. A typed value is judged by the location rule and real records are withheld (the round 4
   class): G1 part 1, X17; the pass reads declared positions only.
4. A key is renamed in one map but not another: X3, X7, M8.
5. An unknown envelope key keeps a URL: X13, M6.
6. A record is left out of `unstripped`: X9, M7.
7. A new loose field is added to a model without a declaration: G3, M11, M13.

## 15. Maintainer questions

**Q1. Two additions to the owner's shape.** Taken on the recommended answer A under standing
approval (revision 4); revision 5 widens L1 by one character.
- A (taken): single inner spaces in a segment, and `\` as a separator: after a drive (L3) and,
  from revision 5, as a single separator in L1. `First Name`, `C:\Users\a\x.csv` and
  `data\out\ledger.txt` keep today's output. Neither can form `//`, a scheme or a query, because
  `:` and doubled separators stay refused.
- B: the owner's list as written. `First Name` and every backslash path become P.

**Q2. One rule across both repos.** Should the CLI's `display_location` later use the engine's
`local_form`? Today the CLI scans spans inside free text and shows `scheme://host[:port]`; the
engine judges whole values with an allowlist and shows no host.
- A (recommended): record a 1.x follow-up after #416 and this row are merged.
- B: align them in this row's CLI repin.
