Status: plan, revision 3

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

## Revision 3 review against engine `550791eff`

- V1 (HIGH-1). The separator split at `records/_export_rules.py:23` exposes the last segment of a JSON-escaped reference. U49 and M17 cover both encodings.
- V1 (MEDIUM-1). Evidence names in `records/_payloads.py:95` and `:137` and label names in `records/_envelope.py:55` can refer to different tables. X14 and X15 check identity across the record.
- V1 (LOW 2 to 6). Sections 3.1 to 3.4 cover Unicode path boundaries, decoder failure, envelope-only id changes, caller ref names and stable record bytes.
- V2-LOG (LOW 1, 7, 8). S1b specifies the scheme grammar, section 9 includes pipeline labels, and Q1 remains open. All host-form material applies **only if Q1 = A**.

## 1. Problem

`decoy_engine.records.export_lines` without `keep_paths` promises "a record carries no raw path or
locator". On `550791eff` it breaks that promise in six ways:

1. `_export_rules.py:23` `file_name` keeps the last segment, split on `/` and `\`. Nothing asks
   first whether the value is remote, so `https://h/hook/<T>` and `https:\\h\hook\<T>` export as
   `<T>`, and `//id.example/callback?access_token=<T>` exports as `callback?access_token=<T>`.
   The same function reduces `labels.pipeline` (`_export.py:212` to `:215`).
2. Only path pointers are touched. Dict keys (`input_fingerprints`, `output_fingerprints`,
   `row_counts`) and other kept strings (`strategies[].table`, `timings[].column`, `key_label`)
   leave unchanged.
3. `_kinds.py:52` to `:54` keeps a structured warning's `column`; it only empties `detail`.
4. `RecordEnvelopeRead` ignores unknown keys at every level, and `_export.py:194` copies the raw
   envelope, so an extra label key or envelope key leaves as it was stored.
5. Display in config refusals: `_config_text/_refusal.py:155` `_is_url` sees only `://` and a
   leading `//`, so `Member("https:/h/hook/<T>").shown()` gives `<T>`. `Name.shown` uses
   `reasons.approve_name`, which refuses `://` but not an encoded form, so
   `Name("https%3A%2F%2Fh%2Fhook%2F<T>").shown()` returns the whole text.

6. Header construction at `_export.py:231` rewrites ref targets and copies caller names verbatim.

### 1.1 Reuse inventory

Reused: `KindSpec.path_fields` and `pointer_rule` (which fields are paths), `_evidence_scrub`
(warning detail and layout), `_strip` and `export_lines` (digest, id and link rewriting, the
`unstripped` and `withheld_records` header fields), `urllib.parse.unquote`, and the CLI plan's
start rules S1 and S2, widened for backslashes.

Searched and not reused: `fileaccess.position_key` (joins a config position); `_config_text.passthrough`
(classifies memory and disk failures); `reasons.approve_name` (a type rule for names; widening it
changes which stored records decode, so it is a follow-up); `S3Source._endpoint_is_a_host`
(`config/_sources.py:295`, a config validator that refuses `@ ? #` and their encodings; a
follow-up); the `urlsplit` uses in `config/_targets.py` and `secret_providers/_types.py` (parse
config input, display nothing).

## 2. Guarantee and non-goals

Under Q1 option B, in the bytes of a default export (no `keep_paths`), no string value and no dict key of
any exported envelope, outside `id` and `payload_digest`, holds a remote value: a URL or a `//`
reference in plain, collapsed (`https:/`), backslash (`https:\\`, `https:\/`), mixed-case,
JSON-escaped or percent-encoded form. Under B, remote paths become `(remote location)` (P).
Remote names receive P or a numbered variant. Every retained map entry keeps its association. Every exported record decodes as a known record and its id
and payload digest verify. With `keep_paths` the output is unchanged from today.
`Member.shown()` and `Name.shown()` show a remote value as `<file>` and `<name>`.

Non-goals:

- A kept string that holds a recognized URL after other text receives one allocated name. No span
  scan of free text.
- `manifest_hash` inside an exported evidence payload is not recomputed (today's behavior).
- The CLI display boundary (#416), `approve_name` and the S3 endpoint validator (section 9).
- Hostile input (V1 threat model: accidental leaks only).

## 3. Behavior

### 3.1 The one rule: `is_remote(value) -> bool`

New module `src/decoy_engine/reasons/_location.py`, beside `approve_name` in `_record.py`. It
never raises. `RUN` is `[A-Za-z0-9+.-]`.

- S1a: `RUN*://`, with no `RUN` character before the run (`://x` and `12://x` count).
- S1b: `(?<![A-Za-z0-9+.\-])[A-Za-z][A-Za-z0-9+.\-]+:[/\\]`. The first character is an ASCII
  letter (RFC 3986 section 3.1). Requiring one more scheme character preserves one-letter drives.
- S2: match `//` followed by a character other than whitespace or slash. The preceding character
  must be absent or outside `[\w.~\/\\-]` in Python Unicode mode. This class includes Unicode
  alphanumerics, underscore, dot, tilde, slash, backslash and hyphen.
- Test S1a, S1b and S2 on the raw text and after each transformation. Alternate percent decoding
  (`urllib.parse.unquote`) and JSON slash unescaping (replace each literal `\/` with `/`).
  Count at most four transformations total, including no-ops. Return false after both operations
  leave the text unchanged consecutively. At the cap return true unless stability was established.
  Any match or decoder exception returns true immediately. Discard the exception without logging,
  retaining or propagating it. Decode only for detection. Reduce local paths from their raw text.

`REMOTE_LOCATION = "(remote location)"`. Under B, `remote_form(value)` returns this constant
for a match and `None` otherwise.

Only if Q1 = A, the host policy keeps the same detection and adds a host form for a value that
starts with a raw marker: the last-`@` userinfo rule, refusal of whitespace, backslash, `%` or
`/ ? #` in userinfo, `urlsplit` for host and port with its `ValueError` dropped, and bracket hosts
checked with `ipaddress.IPv6Address` (so `https://[T]/x` and `https://[v1.x]/x` give the
placeholder on Python 3.10 too). The shown form would be `scheme://host[:port]` or `//host[:port]`.

### 3.2 Uses of the rule

- **Path fields** (the kind's `path_fields` pointers): check the raw value before taking its
  basename. Under B return plain P for a remote input or a basename that itself tests remote.
  Otherwise keep today's basename. `file_name` becomes `_file_name`, and
  `export_name` is its only caller.
- **Name positions.** Use one allocator per record for all retained dict keys and non-path
  string leaves, including unknown envelope fields and each entry in `labels.tables`. Collect
  names from the kind-rule output and the envelope portion defined in 3.4 before assigning names. Exclude
  path-field values by their registered pointers and `labels.pipeline`. Path-map keys are names.
- Reserve every unchanged name, including literal P and numbered variants in string leaves.
  Sort distinct remote raw strings by Unicode code point. For each, assign P if free, else
  the first free `(remote location) (n)` starting at 2. Reserve each assignment. Key this map
  by exact raw input, including its encoding. Apply the same map at every name position.
  Only if Q1 = A, use the approved host form as the candidate and suffix it on collision.
- **Config refusals.** `Member.shown()` calls `is_remote` in place of `_is_url`, which is
  deleted. Check the extracted basename too, before display. `Name.shown()` returns `<name>` when `is_remote(value)`, before `approve_name`.
- **Logging.** None. The codec writes no log lines and this change adds none.

### 3.3 Order in the default export, and `remote_changed`

1. Validate and project the payload (today). Call the result `projected`.
2. `remote_changed = has_remote(projected)`: true when `is_remote` holds for any dict key or
   string leaf of `projected` at any depth. It is computed before the rule runs, so it does not
   depend on what the rule or the walk did.
3. Run the kind's `export_rule` (scrub, path fields through `export_name`, locator drop).
4. Build the record allocator (3.2) with the envelope supplied by `export_lines`. Run `retained` on the kind-rule result with this allocator. This is the choke point: it runs for every kind, including a
   future kind with a custom `export_rule`.
5. Validate the walked payload against the write model. Withhold on refusal. Write the walk
   output itself. A model dump can insert unset fields and change otherwise stable bytes.
6. Compare that output with the original payload for `changed`. Return the output, this flag,
   and the loss flag. Include a basename detected only after reduction in that flag (also for pipeline labels).

Only if Q1 = A, a payload or label type refusal retries the whole record with B. Start from the
original inputs (including raw paths), rebuild the allocator and revalidate. A second refusal withholds.

### 3.4 Envelope and labels

With the allocator from step 4, `export_lines` walks the rest of the copied envelope: every string
leaf and dict key outside `payload`, `id` and `payload_digest`, known or unknown. This covers
`labels` (with unknown label keys), unknown top-level keys and unknown keys inside `links`
entries. Known structural values (`record_schema`, `kind`, `payload_schema`, `created_at`,
`invocation_id`, `producer`, link `id` and `rel`) are strict types that cannot hold a marker, so
the walk preserves those known values. It still visits extras inside producer and link objects.

- `labels.pipeline` goes through `export_name` (remote gives the placeholder, local gives the file
  name, as today).
- Validate changed known label fields against their `Labels` field type. Preserve walked unknown fields.
  Apply the refusal policy in 3.3. P fits both `RelPath` and `SafeName` (X8, X15).
- `envelope_changed = has_remote(envelope outside payload, id, payload_digest)`, computed on the
  raw copy before the walk.
- Any edit by the envelope walk sets `changed` and `stripped_any`, including a change confined to
  an extra or label. Recompute the record id before filling `id_map`, `source_id` and `unstripped`.
- For default header `refs` (`_export.py:83`), run the same allocator over the caller's keys in
  a separate header scope. Preserve each target's existing id rewrite. A renamed ref sets
  `paths_stripped`. A ref alone adds no record to `unstripped`.
- The record goes under `unstripped` on any locator removal or remote redaction, including `remote_changed` and `envelope_changed`,
  and sets `paths_stripped`. Digest, id and link rewriting use today's code path.

### 3.5 Today versus after

| Value (where) | Today | After (B) | Row |
|---|---|---|---|
| `https://h/hook/T` (path field) | `T` | `(remote location)` | U1 |
| `https:\\h\hook\T`, `https:\/\/h\/hook\/T` (path field) | `T` | `(remote location)` | U5, U6 |
| `https://u:T@h/x` (table key, warning column) | copied as is | `(remote location)` | X3, X4 |
| `s3://bucket/prefix/f.parquet` (path field) | `f.parquet` | `(remote location)` | U30 |
| `https://intranet.corp/x/f.csv` (path field) | `f.csv` | `(remote location)`; no internal host shown | U31 |
| `//server/share/f.csv` (path field) | `f.csv` | `(remote location)` | U32 |
| `//tmp/x.csv` (path field; the CLI A6 fixture shape) | `x.csv` | `(remote location)`; verify in the CLI reads raw values, so A6 is unaffected | U33 |
| `file:/run/secrets/x`, `customer:/data/t.parquet` (path field) | `x`, `t.parquet` | `(remote location)` | U34 |
| `/data/a=//h/x`, `/project/https:/h/in.csv` (path field) | `x`, `in.csv` | `(remote location)` | U27 |
| `labels.pipeline = https:/h/hook/T` | `T` | `(remote location)` | X8 |
| unknown label key or envelope key holding a URL | copied as is | `(remote location)` | X13 |
| a record holding any remote value | not in `unstripped` unless a locator was dropped | in `unstripped` | X9 |
| a record whose changed label fails `Labels` | not possible today | withheld (cannot happen under B) | X8 |
| `Member("https:/h/hook/T").shown()` | `T` | `<file>` | M1 |
| `Member("///x").shown()` | `<file>` | `x` (no marker: `///x` is the local `/x`) | M1 |
| `Name("https%3A%2F%2Fh%2Fhook%2FT").shown()` | the text | `<name>` | N1 |
| local paths and names with no marker | file name or unchanged | the same | U35 to U44 |

## 4. Failure modes

1. The basename is taken before the remote check (`_export_rules.py:23`).
2. Dict keys and kept names skip the rule.
3. A collapsed or backslash scheme (`https:/`, `https:\\`, `https:\/`) is not seen as remote.
4. A percent-encoded marker (`%3A%2F%2F`, `%5C`, double encoding) passes the test.
5. Envelope extras or unknown label keys skip the rule.
6. Two keys collide and one entry is lost.
7. A placeholder does not fit its field type (BadLine on read, or a refused build).
8. A changed payload, label or extra is not rehashed, or a link is not rewritten.
9. `keep_paths` output, the claim rule or withholding changes.
10. A new kind with its own `export_rule` skips the walk.
11. A second detector (`_is_url`, a bare `approve_name` check) drifts from the rule.
12. Over-redaction breaks local names that work today (drives, `?`, `#`, `@`, `//` after a path
    character, Windows shares).
13. The rule raises, and the exception text or its context holds the value (recurring defect 3).
14. `remote_changed` is computed from the output, so a record is left out of `unstripped`.
15. A second export changes the first export's output.

## 5. Acceptance tests

Red before green: U1 to U34, U49, X1 to X16, M1, N1 and G1 fail on `550791eff`. Builders may add
tests; none of these may be weakened. The sentinel is the lowercase word `marker` (written `T`
below); each redaction row asserts its absence and checks the expected output. X11 checks raw opt-in bytes.

### 5.1 Unit table (`tests/unit/reasons/test_location.py`)

`P` is `(remote location)`. "Path" is `export_name(value)`. For an isolated remote name with no reserved names, the result is P. The "A" column is the expected value only
if the owner picks option A in Q1.

| # | Shape | Input | Path (B) | A |
|---|---|---|---|---|
| U1 | webhook segment (CLI row 57) | `https://h/hook/T` | `P` | `https://h` |
| U2 | webhook, deep path | `https://hooks.example/services/T0/B0/T` | `P` | `https://hooks.example` |
| U3 | userinfo; user only; with port | `https://u:T@h/x`, `https://T@h/x`, `https://u:T@h:8443/x` | `P` | `https://h`, `https://h`, `https://h:8443` |
| U4 | collapsed scheme (CLI row 6), upper case | `https:/u:T@h/x`, `HTTPS:/H.Example/Hook/T` | `P` | `https://h`, `https://h.example` |
| U5 | backslash scheme | `https:\\h\hook\T` | `P` | `P` |
| U6 | JSON-escaped slashes | `https:\/\/h\/hook\/T` | `P` | `P` |
| U7 | encoded backslash scheme | `https:%5C%5Ch%5CT` | `P` | `P` |
| U8 | upper-case backslash scheme | `HTTPS:\\H\T` | `P` | `P` |
| U9 | mixed separators | `https:/\h/T` | `P` | `P` |
| U10 | query token, `//` reference (CLI row 58) | `//id.example/callback?access_token=T` | `P` | `//id.example` |
| U11 | query token, scheme | `https://h/cb?access_token=T` | `P` | `https://h` |
| U12 | access_token case variants | `https://h/cb?ACCESS_TOKEN=T`, `https://h/cb?Access_Token=T`, `https://h/cb?x=1&aCCess_tOKen=T`, `https://h/cb#access_token=T`, `//id.example/cb#Access_Token=T` | `P` each | host form |
| U13 | encoded query key; encoded userinfo | `https://h/cb?access%5Ftoken=T`, `https://u%3AT@h/x` | `P` | `https://h`, `P` respectively |
| U14 | fully encoded URL | `https%3A%2F%2Fh%2Fhook%2FT`, `HTTPS%3a%2f%2fh%2fT` | `P` | `P` |
| U15 | encoded `//` reference | `%2F%2Fid.example%2Fcb%3Faccess_token%3DT` | `P` | `P` |
| U16 | double encoded | `https%253A%252F%252Fh%252Fhook%252FT` | `P` | `P` |
| U17 | still changing after 4 decodes | the U14 text encoded six times | `P` | `P` |
| U18 | encoded `@` | `https://T%40h/x`, `https://u:T%40h/x` | `P` | `P` |
| U19 | IPv6 with userinfo | `sftp://u:T@[::1]:22/o.csv` | `P` | `sftp://[::1]:22` |
| U20 | IPv6 upper case | `https://[2001:DB8::1]/hook/T` | `P` | `https://[2001:db8::1]` |
| U21 | broken IPv6, zone id | `http://[::1/x?access_token=T`, `https://[fe80::1%25eth0]/T` | `P` | `P` |
| U22 | bracket host that is not IPv6 (L3) | `https://[T]/x`, `https://[v1.x]/x` | `P` | `P` |
| U23 | ambiguous password (CLI row 36) | `postgresql://admin:2024#Secret word@db.example/prod` | `P` | `P` |
| U24 | ambiguous password, `//` (CLI row 37) | `//u:12/ss@h/x` | `P` | `P` |
| U25 | backslash host (CLI row 51) | `https://hooks.example\incoming\T`, `https://u:T@hooks.example\incoming\T` | `P` | `P` |
| U26 | `//` after text (CLI row 52) | `see //service account:T@files.example/x today` | `P` | `P` |
| U27 | marker later in a path | `/project/https:/u:T@h/in.csv`, `/data/a=//h/hook/T` | `P` | `P` |
| U28 | no scheme, no host, bad port | `://u:T@h/x`, `12://u:T@h/x`, `file:///data/T.csv`, `https://h:bad/T` | `P` | `P` |
| U29 | line break | `https://h/x\nT` | `P` | `P` |
| U30 | object store (Q1) | `s3://bucket/prefix/T.parquet` | `P` | `s3://bucket` |
| U31 | internal host | `https://intranet.corp/x/T.csv` | `P` | `https://intranet.corp` |
| U32 | network share | `//server/share/T.csv` | `P` | `//server` |
| U33 | `//tmp` | `//tmp/T.csv` | `P` | `//tmp` |
| U34 | collapsed local schemes | `file:/run/secrets/T`, `customer:/data/T.parquet` | `P` | `P` (no host) |
| U35 | local path | `/work/pipelines/claims.yaml`, `pipelines/claims.yaml` | `claims.yaml` | same |
| U36 | `//` after a path character | `/var/run//deploy@prod/output.csv` | `output.csv` | same |
| U37 | drive, forward slash | `C:/Users/a@b/x.csv` | `x.csv` | same |
| U38 | drive, backslash | `C:\Users\a\x.csv` | `x.csv` | same |
| U39 | single-letter collapsed | `a:/b` | `b` | same |
| U40 | local names with `? # @` | `payroll?year=2026.csv`, `payroll#2026.csv`, `/tmp/x/payroll@2026.csv` | the file name | same |
| U41 | Windows share | `\\server\share\f.csv` | `f.csv` | same |
| U42 | encoded slash, no marker | `report%2F2026.csv` | unchanged | same |
| U43 | triple slash | `///x` | `x` | same |
| U44 | kept values that must not move | a `sha256:` tag, `2026-11-08T12:00:00.123456+00:00`, `0.9.0`, `médecins`, `faker.name`, `decoy-record/v1`, `P`, `(remote location) (2)` | kept names unchanged; path `decoy-record/v1` gives `v1` | same |
| U49 | JSON-escaped network reference and percent-wrapped form | `\/\/id.example\/cb?access_token=T`, `%5C%2F%5C%2Fh%5C%2FT` | `P` each | `P` each |
| U50 | Unicode path before a double slash | `/data/médecins//out.csv`, `/data/médecinÉ//out.csv` | `out.csv` each | same |

Properties in the same file:

- **U45 fixed point.** Under B, for every path output above, `is_remote(out)` is false, and `export_name(out)
  == out` (failure mode 15).
- **U46 no raise.** `is_remote` and `export_name` return for every hypothesis text, including
  invalid escapes and lone surrogates. Inject a raising decoder on an otherwise local string.
  Assert `is_remote(value) is True` and `export_name(value) == P` with no exception retained.
- **U47 hypothesis carriers.** Text = prefix + carrier + suffix, with the sentinel `S` on both
  sides of each delimiter. Carriers: `https://u:{S}@h/x`, `https://{S}:pw@h/x`, `https://h/hook/{S}`,
  `https://h/x?access_token={S}`, `\/\/h\/{S}`, `\/\/u:{S}@h\/x`, `//h/p#{S}`, `//u:{S}@h/p`, `https:/u:{S}@h/x`,
  `https:/h/hook/{S}`, `https:\\h\hook\{S}`, `https:\/\/h\/{S}`, `HTTPS:\\H\{S}`, `https:/\h/{S}`,
  `https://u:{S}#{S}@h/x`, `//u:{S}/{S}@h/x`, `sftp://u:{S}@[::1]:22/{S}`, `https://h\{S}`, and the
  percent-encoded form of each (encoded once and twice). Use prefixes that preserve the specified marker boundary on the decoded layer. S2 carriers
  get a prefix that ends at the start of text, at whitespace or at a non-path character. Assert
  `is_remote` is true and `S` is absent from `export_name` and from the walk result.
- **U48 no-op bound.** Hypothesis text with no `:/`, no `:\`, no `//`, no `\/` and no `%` is not remote and
  keeps today's `export_name` result. The drive forms `X:/...` and `X:\...` with one letter
  `X` are not remote.

Display rows (`tests/unit/config_text/test_config_refusal.py`, extended):

- **M1.** `Member(v).shown()` is `<file>` for `https:/h/hook/T`, `https:\\h\T`, `https:\/\/h\/T`
  and `https%3A%2F%2Fh%2FT`. Also check `dir/%2F%2Fh%2FT`, whose basename decodes to `//h/T`. It is `claims.yaml` for `pipelines/claims.yaml`, `x` for `///x`, and
  stays `<file>` for `//h/x`. `_is_url` no longer exists.
- **N1.** `Name(v).shown()` is `<name>` for `https%3A%2F%2Fh%2Fhook%2FT` and `https:\\h\T`, and
  stays `email` for `email`.

### 5.2 Record rows (`tests/unit/records/test_export_remote.py`)

Real decoded records: the corpus `evidence-cli-local-1.json` payload, edited, built with
`records.build` through the existing `make` and `raw_of` helpers, so each record decodes as known
before export. Labels are the ordinary valid `{"pipeline": "pipelines/claims.yaml", "tables":
["claims"]}` unless a row says otherwise. Each row exports with `export_lines` and reads back
with `read_export`. Expected values are for option B; under A, X1 to X3 expect the A column of
the matching U row.

| # | Edit to the record | Expected in the exported record |
|---|---|---|
| X1 | CLI row 57: `pipeline_path = https://h/hook/T` | `pipeline_path == P` |
| X2 | CLI row 58: `input_fingerprints.claims.path = //id.example/callback?access_token=T` | that path is `P` |
| X3 | CLI row 59: the `claims` entry of both fingerprint maps and `row_counts` re-keyed to `https://u:T@h/x` | each map has key `P` with the original entry (fingerprint, method, size, format, layout) or count; no other key changed |
| X4 | CLI row 60: warning `{code: probe, provider: null, column: https://u:T@h/x, detail: {"note": "T"}}` | code `probe`, provider null, column `P`, detail `{}`; the bare text warning is gone (today) |
| X5 | In separate records, put each of CLI rows 6, 36, 37, 51 and 52 in each of `scan_baseline.path`, `output_fingerprints.ledger.path`, `input_fingerprints.médecins.path`, `project_manifest` (with `path_base`), and `https:\\h\hook\T` as a second record's `pipeline_path` | `P` in each named field |
| X6 | `strategies[0].table` and the `row_counts` key both `https://u:T@h/x`; `timings[0].column = https:\/\/h\/T`; `key_label = //u:T@h` | strategy table equals the mapped `row_counts` key; timing column, key label and strategy table have three distinct allocated names |
| X7 | `row_counts` keys `https://a:T@h/x` (1), `https://b:T@h/y` (2), `https://c:T@h/z` (3), `(remote location) (2)` (4); the a and b keys also in `input_fingerprints` | keys `(remote location) (2)`, `(remote location)`, `(remote location) (3)`, `(remote location) (4)`; values as a multiset `{1, 2, 3, 4}`; the a and b keys get the same names in `input_fingerprints` |
| X8 | label `pipeline = https:/h/hook/T` (a valid `RelPath` today); second record `https%3A%2F%2Fh%2Fhook%2FT`; third record `https:\\h\T` is refused by `RelPath` at build and so is not a case | label `P` in both; both records exported, not withheld; SEC-2 (`proj/pipelines/claims.yaml` to `claims.yaml`) still passes |
| X9 | each of X1 to X8 and X13 | header `unstripped` lists `{id: <new>, source_id: <raw id>}`, `paths_stripped` true, `withheld_records == ()`; a record with local paths only is not in `unstripped` |
| X10 | all of X1 to X8 in one export, with a sample-run record linked to the evidence record | zero `marker` in the joined default export bytes; every line decodes as known; `record_id(raw) == id`; `payload_digest` matches; the sample-run link points at the new evidence id |
| X11 | X10 with `keep_paths=True` | each planted field holds its exact original carrier; each record's canonical bytes equal its input; `unstripped == ()` |
| X12 | run-result record with `links.log.path = https:/h/hook/T` (strict `RelPath`); sample-run record with `scratch_dir = https://u:T@h/x` and a `table_rows` key `https%3A%2F%2Fh%2Fhook%2FT` | each value or key is `P`; both records decode as known; both in `unstripped` |
| X13 | stored envelope (re-sealed with `seal`) with an extra label entry `"https://h/hook/T": "local"`, an unknown top-level key `note: https:\\h\T`, and an unknown key inside a link entry | equal carriers share one allocated name and distinct carriers differ; the record decodes and its new id verifies |
| X14 | `row_counts` key `https://a:T@h/x` has count 7 and `strategies[0].table = https://b:T@h/y` | count remains 7 at P and strategy table is `(remote location) (2)` (absent from row_counts) |
| X15 | labels.tables contains encoded names `https%3A%2F%2Fa%2FT`, `https%3A%2F%2Fb%2FT`, the first again, and literal P. Use the first as a row_counts key and the second as a strategy table | labels are P (2), P (3), P (2), P in order (suffixes appended to P). Count and strategy match their respective labels. Both record id and digest verify. |
| X16 | header refs with two remote names and literal P, targeting distinct verified records | all three refs retain the correct rewritten targets, all names differ, and default bytes omit the sentinel. With keep_paths the caller names survive. |

For X13 also export an already stripped payload with only an envelope extra changed. Check its
source id and a later link to its new id. Export a clean record with absent optional payload
fields and already reduced paths. Compare its complete canonical record line with the base
codec at the same timestamp, including the unchanged id and null source id.

These existing tests stay green and unchanged: `test_export.py` (file names, ids, links, logs,
SEC-1 to SEC-3), `test_evidence_export.py`, `test_scan_set_export.py` (claim rule and locator
drop) and `test_corpus.py`. No corpus value is remote, so the stored export sample still reads
whole.

### 5.3 Guard tests (`tests/sentry/test_record_export_rules.py`, extended)

- **G1 every kind, planted carriers.** A test-local builder per writable kind: the evidence
  corpus, `sample_payload`, the scan-set corpus, and a run-result from the run-result test
  helpers. The test asserts that the builder map covers every non-reserved kind in
  `registered_kinds()` exactly, so a new kind without a builder is red. For each kind, plant each
  U47 carrier in every string leaf and dict key, and in a label and an unknown envelope key.
  Each plant is validated alone; a refused plant is skipped and counted, and each kind needs at
  least one accepted plant. Export by default; assert zero sentinel bytes and that every record
  decodes as known. Reserved kinds have no write model: G1 builds an opaque reserved-kind record
  with a carrier and asserts it is withheld and its bytes are absent (L1).
- **G2 one detector, one caller.** AST walk of `src/decoy_engine/records/`,
  `src/decoy_engine/_config_text/` and `src/decoy_engine/reasons/`: `urllib` is imported only by
  `reasons/_location.py`; `_file_name` is referenced only inside `export_name`; `_strip` calls
  `retained` and `has_remote`; `_refusal.py` holds no `://` string literal. The import matcher
  normalizes `import urllib`, `import urllib.parse`, `import urllib.parse as x`, `from urllib
  import parse`, `from urllib import parse as x` and `from urllib.parse import unquote`; a seeded
  self-test feeds each spelling and expects red (L4).

### 5.4 Seeded mutations (complete list)

Each runs on the final head, the head is recorded (recurring defect 9), and each must turn the
named tests red.

| # | Mutation | Red | Claim it proves (section 11) |
|---|---|---|---|
| M1 | delete the `retained(...)` call in `_strip` | G1, X3, X4, X6 | class 1, 4 |
| M2 | `_reduce` calls `_file_name` in place of `export_name` | G1, X1, X2, G2 | class 1 |
| M3 | S1b accepts only `/` after the colon | U5, U7, U8, G1, M1 display rows | class 1 |
| M4 | no decoded layers | U7, U14 to U17, U49, N1, G1 | class 1, 6 |
| M5 | the 4-decode cap returns "not remote" | U17 | class 6 |
| M6 | S1b allows a one-letter run | U37 to U39 | class 9 |
| M7 | skip the envelope walk (3.4) | X8, X13, G1 | class 1 |
| M8 | `remote_changed = False` (and `envelope_changed = False`) | X9 | class 8 |
| M9 | name allocator built per dict | X7 | class 5 |
| M10 | decoder exception returns false | U46: injected raising `unquote` must produce P | class 6 |
| M11 | `Member.shown` back on `_is_url`; `Name.shown` without `is_remote` | M1, N1, G2 | class 1 |
| M12 | `from urllib.parse import urlsplit` in `_export_rules.py` | G2 | class 1 |
| M13 | `export_name` returns `P` for every value | U35 to U44 | class 9 |
| M14 (option A only) | drop the step that refuses `/ ? #` in userinfo | U23, U24 | class 1 |
| M15 (option A only) | drop the backslash and whitespace refusal | U25, U26 | class 1 |
| M16 (option A only) | drop the type fallback | X12 | class 4 |
| M17 | drop the JSON slash-unescape step | U49, U47 escaped reference carriers | class 1, 6 |
| M18 | allocate only dict keys and map unmatched remote name leaves to plain P | X14, X15 | class 5 |

### 5.5 Test depth

T0 per edit, T1 per commit. The slice head runs the full suite, diffed against the saved main
baseline, because the change touches serialization (export record bytes) and sentry tests.

### 5.6 Recurring defect classes

1 (anchored): no `$` anchor; matches are positional; U29 covers a trailing line break. 2 and 4:
the export still validates with the strict write model and decodes with the derived read model.
3: `is_remote` returns true on decoder failure and discards the exception (U46). 5: G2 normalizes the
six `urllib` import spellings. 6: `records` and `_config_text` import from the `decoy_engine.reasons`
package, not from `_location`. 7: no CI change. 8: local values that worked before are U35 to
U44. 9: section 5.4. 10: no allowlisted helper is added. 11: no cap or ratchet moves.

## 6. Established solutions

Search run on 2026-11-28: the CLI plan's survey (D6 plan section 4; sources under
`~/scratch/d6m-survey/`: libpq `fe-connect.c`, git `transport.c` and `urlmatch.c`), and CPython
3.11.2 `urllib.parse` probes from the original survey.

- **Withhold, do not reduce.** The engine already treats a bucket, region and endpoint as
  locators that a default export removes (`config/_sources.py:271` to `:280`, `_kinds.py:85` to
  `:90`). The same choice for a remote path is the existing pattern. sentry-python
  `sanitize_url` and pip `redact_auth_from_url` keep the host and path and mask only the
  password or query values; they are for a person reading their own logs, and a path is not safe
  here because an incoming-webhook URL carries its secret in the path.
- **Query tokens.** RFC 6750 section 2.3 puts `access_token` in the URI query and RFC 6749
  section 4.2.2 in the fragment; RFC 3986 section 7.5 warns that URIs carry such data. Replacing
  the whole value needs no list of parameter names, so case variants cannot slip past (U12).
- **Encoded input.** OWASP ESAPI `Encoder.canonicalize` decodes until stable and treats multiple
  encoding as an attack. The rule decodes only to look for a marker and fails closed.
- **Option A only.** WHATWG URL "serialization of an origin" and yarl `URL.origin()` for the
  host form; CPython `netloc.rpartition("@")` for the userinfo split; `ipaddress` for brackets.

Custom code that remains: the start rules (no library finds a URL inside a path value, or reads
`https:/` and `https:\\` as schemes) and collision-free record and ref names.

## 7. Design notes

- **One rule, one place.** `is_remote` is the engine's one remote-value detector for display and
  export. `Member.shown`, `Name.shown` and export call it; `_is_url` is deleted. The remaining
  checks (`approve_name`'s `://`, the S3 endpoint validator) are type and config rules, named as
  follow-ups in section 9.
- **Placement in `reasons`.** `reasons` is tier 6 and a leaf that imports no engine code
  (CODEMAP line 86). `_config_text` (tier 5), `config` (tier 4) and `records` (tier 1) can all
  import it, and `approve_name` already sits there. The policy-direction contract forbids
  `reasons` only from I/O packages; `urllib.parse.unquote` is not one.
- **Choke point by construction.** `_strip` runs `retained` after any kind's rule, and
  `export_lines` walks the rest of the envelope, so a new kind or a new envelope key cannot skip
  it (complete mediation). G1 walks the real registry.
- **No new abstraction.** `is_remote`, `remote_form`, `export_name`, `retained`, `has_remote`.
  No flag arguments.

## 8. Files, placement and size

| File | Change | Lines now | Lines after |
|---|---|---|---|
| `src/decoy_engine/reasons/_location.py` | new: `is_remote`, `remote_form`, `REMOTE_LOCATION`; docstring with the `Pattern:` line | 0 | ~70 |
| `src/decoy_engine/reasons/__init__.py` | export the three names | 141 | ~145 |
| `src/decoy_engine/_config_text/_refusal.py` | `Member.shown` and `Name.shown` use `is_remote`; delete `_is_url` | 275 | ~273 |
| `src/decoy_engine/records/_export_rules.py` | `_file_name`, `export_name`, `retained` (record name allocator), `has_remote`; `_reduce` uses `export_name` | 91 | ~170 |
| `src/decoy_engine/records/_export.py` | `_strip` steps 2 to 6, envelope walk, changed-label validation, `unstripped`, docstrings | 325 | ~360 |
| `src/decoy_engine/records/_kinds.py` | none | 147 | 147 |
| `tests/unit/reasons/test_location.py` | new: U1 to U50 | 0 | ~260 |
| `tests/unit/config_text/test_config_refusal.py` | M1, N1 | - | +25 |
| `tests/unit/records/test_export_remote.py` | new: X1 to X16 | 0 | ~310 |
| `tests/sentry/test_record_export_rules.py` | G1, G2 and the G2 self-test | 57 | ~190 |
| `changelog.d/engine-export-remote-path.md` | new fragment: `### Security (Default export drops remote locations, ENGINE-EXPORT-REMOTE-PATH E1, 2026-11-28)`, checked by `scripts/dev/check_fragment.py` | 0 | ~8 |
| `docs/methodology-registry.yaml` | entry for `src/decoy_engine/reasons/_location.py` with its pattern name (L6) | - | +6 |
| `CODEMAP.md` | line 86: `reasons/` gains `_location.py` (the one remote-value rule) | - | 1 line |

Placement:

| New file | Directory | CODEMAP line | Sits beside |
|---|---|---|---|
| `_location.py` | `src/decoy_engine/reasons/` | 86, `reasons/` (a map change: the row names the module) | `_record.py` (`approve_name`) |
| `test_location.py` | `tests/unit/reasons/` | 174 (`unit/`) | the existing reasons tests |
| `test_export_remote.py` | `tests/unit/records/` | 174 (`unit/records/`) | `test_evidence_export.py` |
| `engine-export-remote-path.md` | `changelog.d/` | `changelog.d/README.md` | other fragments |

Every module stays under 600 lines. No new top-level package, so the import-layer contract and its
snapshot do not change; every new import goes down the tiers. No new baseline, census, allow-list
or ratchet row. The methodology registry entry is required by `test_methodology_citations.py` for
a cited module and is not a ratchet. No public name is added to `decoy_engine.records.__all__`.

## 9. Named limits, over-redaction and follow-ups

Over-redacted on purpose (fail closed):

- Under B, a remote `labels.pipeline` becomes plain P, even when its basename is safe.
- Every remote path, including a public host, an object-store bucket and `//tmp/...`, gives
  `(remote location)` (option B).
- A local name whose decoded form holds a marker (`report%3A%2F2026.csv`) gives the placeholder.
- A directory named like a scheme (`customer:/data/t.parquet`) gives the placeholder.

Known limits (V2-LOG, as in the CLI plan):

- A host path with no scheme and no `//` (`id.example/callback?access_token=T`) reads as local,
  and its file name keeps the token. A local file may hold `?`, so a rule here would break U40.
- A Windows share `\\host\share\T` is local; its last segment is kept (U41).
- `user:pw@host` with no scheme and no `//` is not seen as remote.

Named follow-ups (1.x rows, not E1):

- `reasons.approve_name` refuses `://` but not an encoded or backslash form. Making it call
  `is_remote` changes which `SafeName` values build and decode, so it needs its own plan with a
  stored-record check.
- `S3Source._endpoint_is_a_host` (`config/_sources.py:295`) keeps its own encoded-mark list. It
  is a config validator that refuses; moving it onto `is_remote` changes config acceptance.

## 10. Slices

One engine slice, **E1**, R2: the rule, the export and envelope changes, the `Member` and `Name`
changes, all tests, the changelog fragment, the registry entry and the CODEMAP line. The parts
carry the same risk and the same tests, so splitting them would pay the slice cost twice.

Plan: Dennis round 2 was the final Dennis review. Code: risky-tier review on the implementation. Gate: T1 plus
the full suite on the exact head, and the mutations of 5.4 on that head.

The row closes after E1 merges, with the engine release and the CLI repin under the engine-repin
checklist (CLI plan section 8). Under option B, CLI plan rows 57 to 60 change their expected value
from the host to `(remote location)` before the repin (Q1).

## 11. Defect classes (plan contract catalog)

| # | Class | Closing structure | Proof (test) | Mutation |
|---|---|---|---|---|
| 1 | Value-bearing output (paths, tokens, userinfo in export bytes and refusal text) | `is_remote` is the one detector; `retained` in `_strip` and the envelope walk run for every kind | U1 to U34, U49, X1 to X16, M1, N1, G1 seeded markers per kind | M1, M2, M3, M4, M7, M11, M12, M17 |
| 2 | Cleanup on an exit path | N/A: the codec is pure, holds no resource and writes no file | none needed | none |
| 3 | State machine and concurrency | N/A: no shared state; `export_lines` builds local lists per call | none needed | none |
| 4 | Route parity and silent fallback | every writable kind passes the same walk; a type refusal ends in the existing withhold, listed in the header | G1 builder map equals the non-reserved kinds; reserved kinds withheld; X12 | M1, M16 |
| 5 | Referential integrity | one allocator per record for remote keys and kept names, including labels | X3, X6, X7, X14, X15 | M9, M18 |
| 6 | Untrusted producer | `is_remote` never raises; decode cap fails closed | U17, U46, U47 | M4, M5, M10 |
| 7 | Check then use on a path (TOCTOU) | N/A: no file system access; the codec only reads strings | none needed | none |
| 8 | Weak tests and overclaimed evidence | red-first list in section 5; every row asserts the sentinel absent and a positive value | rows run red on `550791eff` first | M8 (drop `remote_changed`) |
| 9 | Behavior-preserving refactor drift | local behavior pinned by U35 to U44 and the existing export tests | `test_export.py`, `test_evidence_export.py` unchanged and green | M6, M13 |
| 10 | Frozen contract drift | header and envelope schemas unchanged; values only (section 13) | `test_corpus.py` export sample reads whole; frozen schema snapshots unchanged | add a header field: snapshot red |

## 12. Enumerations

### 12.1 Exit paths

- A record that validates after the walk: exported (`_export.py:204` to `:221`).
- A record whose changed values or labels fail their types: withheld (cannot happen under B).
- A record with no rule or a payload that does not fit: withheld (`_export.py:183` to `:186`).
- `keep_paths`: no rule runs; claim rule only (`_export.py:188` to `:193`).

### 12.2 Routes

- Default export through `_strip` and the kind's `export_rule` (`_export.py:127`).
- `keep_paths` export (`_export.py:188`).
- Refusal display through `Member.shown` and `Name.shown` (`_config_text/_refusal.py:137`,
  `:167`).

### 12.3 Fields

- Evidence path fields (`records/_kinds.py:27` to `:33`).
- Run-result and sample-run path fields (`records/_kinds.py:34` to `:35`).
- Scan-set descriptor paths and locators (`records/_kinds.py:85` to `:90`).
- Warning columns after the scrub (`records/_kinds.py:52` to `:54`).
- Every other dict key and string leaf of each payload (the walk).
- `labels.pipeline`, `labels.tables`, unknown label keys and unknown envelope keys
  (`records/_envelope.py:54` to `:55`, `records/_export.py:194`).

### 12.4 Output surfaces

- The record lines of a default export (canonical JSON bytes).
- The header line (`unstripped`, `withheld_records`, `refs`; caller names mapped to ids).
- Config refusal text and its `path` (`Member.shown`, `Name.shown`).
- Job-log lines: never written without `keep_paths` (`_export.py:242` to `:245`).

## 13. Frozen contracts

- `decoy-library-export/v1` and `decoy-record/v1` are frozen tags
  (`docs/compatibility-contract.md`, section 3). Both schemas and every field stay. Only the
  values a default export writes for remote values change, and a reader of either version reads
  both outputs.
- `ExportHeader` keeps its fields. `unstripped` gains entries for records that held a remote
  value, which its meaning (a lossy strip the reader should know about) already covers.
- `keep_paths` output is byte for byte unchanged (X11).
- `cli-local-1` and the other payload schemas do not change.

## 14. Owner questions

**Q1. Remote paths: show the host or not. Recommendation changed in revision 2.**
The conflict: CLI plan rows 57 to 60 expect `https://h`. But the engine already removes a bucket,
region and endpoint from scan-set exports as locators (`config/_sources.py:271`,
`_kinds.py:85` to `:90`), and evidence today exports only `f.parquet` for an object-store path.
Under A, one export would remove a bucket while another shows it, and internal host names would
leave the machine for the first time.
- B (recommended): each remote path becomes P and each remote name gets an allocated name based on P. It matches the locator
  policy, adds no new disclosure, and needs no host parser, userinfo rule or IPv6 check. CLI plan
  rows 57 to 60 change their expected value to `(remote location)`.
- A: show `scheme://host[:port]` or `//host[:port]` as the CLI display does. It adds the host
  parsing steps in 3.1, the A column of 5.1, M14 to M16 and the type fallback.

**Q2. The display changes.**
- A (recommended): fold `Member.shown` and `Name.shown` into E1. They are a few lines each, delete
  the second detector, and close the same leak in config refusals.
- B: track them as their own row.

**Q3. One rule across both repos.** Should the CLI's whole-value `display_location` later call
the engine's rule? The rules differ today:
1. The CLI scans spans inside free text; the engine judges whole values.
2. The engine decodes percent layers and JSON slash escapes; the CLI does not.
3. The engine reads `https:\\`, `https:\/` and `https:/\` as schemes; the CLI start rule needs
   `:/` after the scheme.
4. Under B the engine shows no host; the CLI shows `scheme://host[:port]`.
5. The engine treats an ordinary `//share/x` as remote; the CLI leaves an ordinary share unchanged.
6. Collisions: the engine uses `(remote location) (n)`; the CLI uses `https://h (n)`.

- A (recommended): record a 1.x follow-up after #416 and this row are merged. Differences 2 and 3
  are leak fixes the CLI should take; 1, 4, 5 and 6 are surface choices.
- B: align them in this row's CLI repin.
