Status: plan

# IO-ARROW-CSV: one bounded Arrow CSV reader, and the run reads that move to it

Date: 2026-12-24. Base: engine `origin/main` `b1bc92518` (0.28.19). CLI `origin/main` `a95ea293` (pins `decoy-engine==0.28.19`).

Roadmap row: 4 IO-ARROW-CSV in CLI `docs/roadmap/no-guessing.md` (1.x, engine first, then CLI). It unblocks rows 4b, 13 and 14. 1.0.0 is not released and nothing merges before it. This plan is work ahead: S0 and S1 are built and held on their branches until 1.0.0. S2 and later change what a run reads and are not started before 1.0.0.

Rules consulted: dev-rules `README.md` (routing table), `00-universal.md`, `development-loop.md` (PLAN), `risk-and-exceptions.md`, `proportionality.md`, `reuse-first.md`, `architecture.md`, `testing.md` (Test depth), `api-and-compatibility.md`, `performance.md`, `security.md`, `documentation.md`, `cross-cutting-concerns.md`, `catalogs/recurring-defects.md`; engine `CLAUDE.md`, `CODEMAP.md` ("Where Things Go"), `CONTRIBUTING.md`, `docs/index.md`, `docs/compatibility-contract.md` (3.4, 3.7, 4.1, 4.4, 4.7); CLI `docs/roadmap/no-guessing.md`, `post-1.0-plan.md` ("The rule"), `releases-1x.md`.

Anchors: a path with no prefix is under the engine `src/decoy_engine/`. `CLI:` is the CLI repo under `src/decoy/`. Line numbers are at the base commits above.

Probes: every pyarrow and pandas claim below was run, not recalled. Three installs: pyarrow 24.0.0 (the locked version; Python 3.12.3, pandas 2.3.3), pyarrow 26.0.1 (the CLI venv) and pyarrow 14.0.2 (the declared floor; Python 3.11). A prototype of the reader of section 7 gave the same 37-line verdict table on all three. Sentry claims in sections 4.4, 12 and 16 were run on a throwaway copy of the engine tree with adapter functions of the planned shape. End-to-end runs used the CLI venv with `--no-native` (the companion is not installed there).

Risk: R2 (source data meaning, a parser, refusal text, compatibility of valid runs). S0 and S6 are R1. No slice is R3.

Design in one paragraph: the reader does not hand a stream to the library. It reads the decoded bytes itself, cuts them at a record end, and parses each cut piece from memory (section 7). Two library behaviors make this necessary, both observed on pyarrow 14.0.2, 24.0.0 and 26.0.1: a quoted CRLF that a library block boundary splits between the CR and the LF comes back as CR only, and the bytes EF BB BF are dropped at the start of any input, not only at the start of a file. Parsing whole pieces behind one line feed removes both by construction.

## 1. Goal and the pinned guarantee

Goal of the row: a run reads a CSV source through one Arrow reader that takes everything from the declaration (delimiter, header or names, codec from the declared file name, projection), holds a stated amount of memory, and never looks at a cell to pick a type. pandas leaves the CSV run path.

What S1 promises, and nothing more:

1. A new module, `decoy_engine.io.csv_text`, reads a CSV file into Arrow record batches. It calls no pandas function and builds no pandas object (the Arrow adapter module it calls into imports pandas for its other functions, as it does today). Nothing under `src/` imports it in S1 (guarded, AT19), so no call that works today changes: no output byte, default, reason text or refusal.
2. Every column it returns is Arrow `string`. No option makes it infer a type, and the reader checks the schema of every parsed piece and fails if a field is not `string`. Cells are not read to decide anything except whether a cell equals one of the null spellings the caller passed.
3. The dialect is the caller's: a delimiter that is one printable ASCII character or a tab and is not `"`; header row or given names; `"` as the quote with a doubled quote inside (RFC 4180 section 2, rules 5 to 7); UTF-8 with an optional BOM; LF or CRLF record ends; line breaks allowed inside a quoted field.
4. A batch holds exactly the number of rows the caller asked for, except the last one. A file with a header and no data row gives exactly one batch of zero rows. A headerless file with no data row is refused.
5. Projection returns exactly the named columns in the order given. It is resolved by position, so repeated and made names (section 7.5) project correctly.
6. The codec comes from the declared file name through one fixed table. gzip, bzip2, xz, zstd, a one-member zip and a one-member tar are read as streams.
7. Bounded (section 6). With `block_bytes = B` and `C` columns, Arrow memory held by the reader stays under `16 * B + 4 KiB * C` plus two batches of `batch_rows` rows, and the bytes the reader holds in Python stay under `6 * B + 2 MiB` while no record is longer than `B`, and under `10 * B + 2 MiB` otherwise. A file of more than 4,096 columns is refused before any per-column cost. A record of at most `B` bytes is always read. A record of more than `3 * B` is always refused.
8. Each input the reader does not accept is refused with a registered reason code and a text that holds the table name and integers only. The library's own error text is never forwarded and never chained. Bytes that cannot be decoded (not UTF-8, or a damaged or truncated compressed stream) leave the reader as a decoder failure, which the caller's binding turns into the existing decode refusal.
9. On every file in the parity corpus, and on every generated file the old reader and the new reader both accept, the two give equal tables: same column names in the same order, same row count, every cell equal with null equal to null, same list of batch sizes. A file the old reader accepts and the new one refuses belongs to one of the classes listed in section 5.2. A file the old reader refuses and the new one accepts belongs to one of exactly two listed classes (section 5.2, rows 17 and 22).
10. A piece parsed alone equals the same bytes parsed in context. Reading a file with any `block_bytes` under which no record meets the record limit gives the same names, rows and cells as reading it as one piece. Nothing the library does at the start or the end of its input (dropping a BOM, accepting an open quote) can change a record because of where a read happened to end. Only accepted output is independent of `block_bytes`: a file with several defects is refused under every block size, but which defect is named, and so which reason code the refusal carries, may differ with it. It has its own test (AT20).

What S2 to S7 add: the same promises hold for each run read after it moves, plus "a valid run that both readers accept gives the same output bytes" on the route that slice moves. The refusals of section 5.2 reach users in S2. That is a contract change.

## 2. Non-goals

- No new config key. Quote character, escape character, encoding and null spellings stay fixed as they are today. Declaring them is later work with its own row.
- No type other than `string`.
- No change to `read_csv_source`, `read_csv_bytes`, `CsvDialect` or `resolve_csv_dialect`. They are public and keep returning what they return. Profiling, scan, cloud samples, report verbs, `decoy fit` and lookup files keep their reader: rows 12, 13 and 14 own them.
- No change to `iter_csv_chunks`. The record framer gains one keyword, `delimiter`, with today's value as its default (section 7.3); its behavior for existing callers is unchanged.
- No detokenize or tokenize read (row 4b), no fixed-width change, no Parquet change.
- No recovery from a bad row: no skipping, no padding, no quarantine. A file is read whole or refused.
- Rare shapes are refused and documented as limits, not engineered: more than 4,096 columns, a record longer than the limit, a whitespace-only line in a one-column file, a one-shot stream that cannot be opened twice (section 7.1).
- No adaptive block size and no user setting for it.
- No parallel parse.
- No removal of pandas from any module that still has another pandas caller.

## 3. Established solutions

Search run on 2026-12-24: the Arrow "Reading and Writing CSV files" page (fetched), DuckDB "Reading faulty CSV files" (fetched), one web search on Polars `scan_csv` options, RFC 4180. In the codebase: `rg` for `read_csv`, `open_csv`, `pyarrow.csv`, `csv.reader`, `Sniffer`, `read_csv_source`, `iter_csv_chunks`, and the plans `2026-10-24-parity-e2-promote-data-plane.md`, `2026-12-14-memlimit-csv-once.md`, `2026-09-29-unified-input-formats-csv-fixed-width.md`. Local probes checked each library claim.

| Source | What it says or does | Use here |
|---|---|---|
| RFC 4180, section 2 | Fields may be enclosed in double quotes; a field with a line break, a quote or a comma must be; a quote inside a quoted field is doubled. | The fixed quoting rule. It gives the cut rule of section 7.3: in such a file a line feed that follows an even number of quote characters ends a record. |
| `pyarrow.csv.read_csv` and `open_csv` (Arrow docs; probes) | Types are inferred unless `ConvertOptions.column_types` names them. `ReadOptions.column_names` makes the first line data. `block_size` is the bytes processed per step. | Each piece is parsed by one call with every column named in `column_types` as `string`, positional `column_names`, and a block larger than the piece. Nothing is inferred and the library never sees a boundary inside data. |
| pyarrow blocks and input start (probes on 14.0.2, 24.0.0 and 26.0.1) | A record may span two blocks, never three ("straddling object straddles two block boundaries"). A quoted CRLF that a block boundary splits between the CR and the LF came back as CR only: one wrong cell, no error. The bytes EF BB BF at the start of any input are dropped, whether or not they start the file. | The reason the library is not given a stream. The reader frames pieces itself; the library parses whole pieces. |
| pyarrow `ParseOptions` (probe) | `newlines_in_values=True` reads quoted line breaks. `invalid_row_handler` receives the expected count, the actual count, the row number (with `use_threads=False`) and the row text, and may answer `skip` or `error`. Input that ends inside a quoted field is accepted, and the rest becomes one cell. No option pads a short row in 14.0.2, 24.0.0 or 26.0.1. | Wrong-count rows reach the reader through the handler as integers. Whether a piece ended inside a quoted field is decided by the end marker (section 7.3), because the library has no signal for it. |
| pyarrow `ConvertOptions` (probe) | `null_values` with `strings_can_be_null=True` turns listed spellings into nulls for string columns, quoted cells included. `include_columns` projects and sets the output order. | Null spellings are an argument. Projection is `include_columns` over positional names. |
| pyarrow over a Python stream (probes) | A streaming reader over a Python file object that failed at open, or was dropped with input unread, ended the process with an abort at interpreter exit in a share of runs (4 to 11 of 12 by case). The same cases over an in-memory source: 0. | A second reason the library reads from memory only. |
| Spark and Hadoop record readers (cited by `io/csv_framer.py`); `io/bounded_reader.py` `iter_csv_chunks` | Frame records first, then parse the framed bytes. | The same order: cut, then parse from memory. The engine's framer walks every record in Python (4.4 s for the 2M-row probe file). This reader proposes one cut per block with `bytes.count` and `bytes.rfind` and lets the library's tokenizer verify it: a speculative boundary followed by verification, a boundary is guessed cheaply and the parser confirms it. When the proposals fail, the framer finds the cut exactly (section 7.3). It is also a test oracle. |
| DuckDB `read_csv` (docs; probe) | Stops on the first structural error by default: missing columns, too many columns, an unterminated quote, invalid encoding. The default `max_line_size` is 2,000,000 bytes. | Confirms refusal as the default of a strict reader, and a stated line limit as normal practice. |
| Polars `read_csv` (search; probe) | `infer_schema_length=0` reads every column as text. A long row is an error unless `truncate_ragged_lines` is set. A duplicate name becomes `a_duplicated_0`. | Confirms all-text reading as a first-class mode. Each tool names duplicate columns its own way. |
| pandas `read_csv` (docs, `mangle_dupe_cols`; probes) | A blank header name becomes `Unnamed: <position>`; a repeated name becomes `<name>.<n>`. | The header-name convention of section 7.5, cited there. pandas is the parity oracle; its behavior on malformed input is listed in section 5.2, not copied (contract 4.7). |
| Python `gzip`, `bz2`, `lzma`, `zipfile`, `tarfile` | Streaming decoders. | The decoders the reader uses for gzip, bzip2, xz, zip and tar. They are the ones under the reader of today, so trailing bytes, padding and concatenated members read the same (probe, 13 files). zstd goes through `pyarrow.CompressedInputStream`, which needs no optional package. |

Custom code left, each because no library option exists: the byte scan (about 60 lines), the cut and its verification (about 70), the header pass and the name rule (about 60), exact-row batching (about 25), the codec table and the one-member archive openers (about 45).

## 4. Current state

### 4.1 Where a CSV is read today

| Site | Reader and options | Owner |
|---|---|---|
| Plain `decoy run`, every route. `CLI:cli/io/_lazy.py:17` builds a `CsvLazySource` for each mask source; the engine reads it whole (`to_table`, `profile/_lazy_csv.py:231`) for full-frame and sequential, as batches (`open_batches`, line 210) for chunked and native chunked, and with `iter_batches` (line 197) for out-of-core | `read_csv_source(dtype=str, chunksize=)` (`_chunks`, `profile/_lazy_csv.py:140`), then `pa.array(..., type=pa.string(), from_pandas=True)` per column (`_batch`, line 63). pandas streams the codec. | this row, S3 to S5 |
| Routing facts for the same source: header (`preflight`, line 153) and one counting pass for rows and nulls (`_measure`, line 171) | `read_csv_source(nrows=0)` and `read_csv_source(chunksize=65536)` | this row, S2 |
| Declared-column gate: the header of each CSV source (`profile/_declared_columns.py:109`) | `read_csv_source(dtype=str, nrows=0)` | this row, S6 |
| Lifecycle estimate sample (`execution/pipeline/_lifecycle_inputs.py:55`) | `read_csv_source(dtype=str, nrows=10000)`, then `pa.Table.from_pandas` with no schema | this row, S6 |
| Resident read in the CLI (`CLI:cli/_sources.py:507`): `demo` and a load with `lazy=False` | `read_csv_source(dtype=str)`, then `pa.Table.from_pandas` with no schema | this row, S7 |
| Headerless width scan, inside every headerless read (`profile/_csv_reader.py:247`) | stdlib `csv.reader` over the whole file, before pandas reads it again | goes with each site as it moves |
| Profile (`profile/_readers_csv.py:60`), cloud samples (`profile/_cloud_readers.py:149`, `:188`) | pandas with `dtype=None` | row 14 |
| Scan (`profiling/scan_set.py:365`, `:415`), scan integrity (`profiling/_scan_integrity.py:305`) | `read_csv_source` with a projection, chunked | row 14 |
| Report verbs (`CLI:cli/_sources.py:466`), `decoy fit` (`CLI:cli/gen/_fit.py:144`) | pandas with inferred types | rows 13 and 12 |
| Reverse tokenize and tokenize inputs (`CLI:cli/unmask.py:216`, `CLI:cli/tokenize.py:611`) | `read_csv_source(dtype=str)` whole | row 4b |
| Lookup files (`generation/kinds/_lookup.py:159`) | `read_csv_bytes`, exact text, no null conversion | the generation rows |
| `io/bounded_reader.py:386` `iter_csv_chunks` | the framer, then `pyarrow.csv.read_csv` per framed batch. Comma only, header required, no codec, no projection. | section 20 |

No DuckDB statement reads a CSV: `data_discovery.py:69` refuses `read_csv` in discovery SQL. The Rust companion has no CSV code; it receives Arrow batches. Fixed width shares no code with CSV.

### 4.2 What is declared, what is fixed, what is guessed

Declared in config for a CSV source (`config/_sources.py:82`, `config/_csv_dialect.py:113`): `path`, `has_header` (required), `column_names` or `column_names_file` when there is no header, `delimiter` (one printable character or a tab; `config/_csv_dialect.py:50`). Column types are declared on the table's columns and applied after the read.

Fixed, not declarable: UTF-8; `"` quoting with a doubled quote; no escape character; the 19 null spellings of `io/bounded_reader.py:40` (`PANDAS_DEFAULT_NA_VALUES`), applied to quoted and unquoted cells.

Read from the declared file name: the codec (`profile/_csv_decode.py:101`). The no-guessing rule allows this.

Taken from data on the run path today: nothing sets a type, because the run reads with `dtype=str`. Two places build an Arrow table from the pandas frame with no schema, so a column whose cells are all null gets Arrow type `null` instead of `string`: the lifecycle sample and the CLI resident read. Both are counted in the baselines. pandas also decides three things from the rows that the config does not state: what a short row means, what a row with one field too many means, and what the name of a blank or repeated header is (section 5.2).

### 4.3 What exists to reuse

- `io/bounded_reader.py`: `PANDAS_DEFAULT_NA_VALUES`, and the coded conditions `CsvMalformed` (`runtime.csv_malformed`) and `CsvRecordExceedsMaxRowBytes` (`runtime.csv_record_exceeds_max_row_bytes`), whose text is the code and named integers.
- `io/csv_framer.py`: a quote-aware record framer. Reused as the oracle for the end-of-input and cut tests.
- `profile/_csv_reader.py:207` `source_refusal`, the one constructor of `<code>: source <table> <detail>` refusals, and the registered codes `source_file.column_count_mismatch`, `source_file.nul_byte`, `source_file.lone_cr`, `source_file.bad_delimiter`. S0 moves it one layer down.
- `profile/_csv_decode.py`: `is_decoder_failure` (line 46), the decode refusal (line 55), and `decoded` and `translating`, which turn a decoder failure into that refusal at the call and on each step.
- `fileaccess/_errors.py:138` `guarded_with_parser_errors`: under a strict policy an unknown library failure becomes the value-free read error; named parser classes, and failures a `decoder_passthrough` predicate accepts, pass through for the caller to replace.
- `fileaccess/adapters/memory.py:21` `MemoryHandle`: a file handle over bytes the engine holds. It is how a piece reaches the Arrow adapter (the pattern of `profile/_csv_reader.py:574`).
- `profile/_lazy_identity.py`: the file-identity protocol around the facts pass and the batch read. Unchanged.
- No decision record or earlier plan fixes a single Arrow CSV reader.

Roadmap open point "EXACT-READ has no row; confirm its file set before row 4 starts": EXACT-READ E0 is merged. None of its files reads a CSV, and this row touches none of them.

### 4.4 Sentries that bound the design

- File access. Every `pyarrow.csv.*` call, and `gzip.open`, `bz2.open`, `lzma.open`, `zipfile.ZipFile` and `tarfile.open`, is a sink (`tests/sentry/fa/sinks.py`). Outside the adapter modules a sink needs a reviewed registry entry (`tests/sentry/file_access_registry.toml`, 189 entries at the base commit; a branch cut earlier may show 188, and the claim is "S1 adds none", not a number). Inside an adapter module its path argument must come straight from a capability parameter, for example `handle.library_path()` or `handle.open_binary()` (`tests/sentry/fa/rules.py:99`). Run on the planned shape: `tests/sentry/test_file_access_boundary.py` passes with no registry entry.
- Inference (`tests/sentry/layout/test_no_runtime_inference.py`). `open_csv` without `convert_options` is counted, and pyarrow's `read_csv` is always counted, because the scan looks for a `dtype` or `column_types` keyword that pyarrow's call does not have. Run on the planned shape: one new site, `fileaccess/adapters/arrow.py::read_csv_text_piece::read_csv:by-reference`. Baseline at the base: 87 entries. See default 14.
- Parser-error pass-through. `tests/sentry/test_csv_scan_single_copy.py:75` `PASS_THROUGH_CALLERS` is a closed set of modules that may name `guarded_with_parser_errors`, `read_csv_parser_errors`, `read_csv_chunks_parser_errors` or `decoder_passthrough`. Run on the planned shape: red until the two adapter modules are added (section 16).
- Reason helpers. `tests/sentry/test_reason_registry.py:165` and `:917` key `source_refusal` by its file; `tests/unit/profile/test_reason_registry_config_explicit_e2.py:51` does the same; `tests/sentry/baselines/config-refusal-text.json:653` holds the key `profile/_csv_reader.py::source_refusal::c02e36b407`. S0 re-keys them.
- Layers (`.importlinter`): `io` and `fileaccess` share a tier below `profile` and `config`. A module in `io` cannot import `CsvDialect` or `is_decoder_failure`. `io/bounded_reader.py` already imports the Arrow adapter the way `csv_text` will. The layer test itself was not run (section 19).
- Size and fan-out: 600 lines goal, 700 max; 25 modules per package. `io/` has 5 modules, `profile/_csv_reader.py` has 595 lines, `profile/_lazy_csv.py` 240, `fileaccess/adapters/arrow.py` 461, `serial.py` 73.

## 5. Parity

### 5.1 What "equal" means

Old reader: `read_csv_source(path, dialect, dtype=str, chunksize=n, columns=...)`, each frame turned into a batch by the harness's own copy of the six lines of `_batch`. The harness also asserts, on every case of PT1 and a fixed share of PT2, that this oracle equals the unchanged `CsvLazySource.iter_batches`, so the oracle cannot drift from the reader it stands for. New reader: `read_csv_text` with the same dialect, `PANDAS_DEFAULT_NA_VALUES`, the same projection and `batch_rows=n`.

Two results are equal when the column names are equal in order, every column is `string`, the row counts are equal, every cell is equal with null equal to null, and the lists of batch row counts are equal as lists. The comparison normalises nothing: an empty list of batches is not equal to one batch of zero rows. For a moved route (S3 to S5, S7) equal means the published files have the same bytes.

### 5.2 Differences found, and the handling of each

Found by 80 hand-written byte cases, 12 codec cases, and the generated files of section 5.3. "Refused" means a coded refusal from the new reader. The product decisions of section 18 are applied.

| # | Input | pandas reader today | New reader |
|---|---|---|---|
| 1 | A data row with fewer fields than the header | The missing cells are null | Refused, `source_file.column_count_mismatch`, row number and the two counts |
| 2 | Every row of the first chunk has more fields than the header (for example a trailing delimiter on data rows only) | The leading field of each row becomes a row index and is not returned; the other fields move one column left | Refused, same code |
| 3 | A later row has more fields than the header | `ParserError`. In one-row chunks (`chunksize=1`) it reads the file and drops the extra field | Refused, `source_file.column_count_mismatch`, at every batch size. Where the old reader refuses too, the class and text change to the coded refusal |
| 4 | A line of only spaces or tabs, file with two or more columns | Skipped | Refused, same code (the line is a record of one field) |
| 5 | A line of only spaces or tabs (not counting a space or tab that is the delimiter), file with one column: the first line, a middle line, the last line with or without a line break, after a BOM, ending in LF or CRLF | Skipped (a first such line is skipped and the next line is the header) | Refused, `runtime.csv_malformed`. Detected by the byte scan (section 7.2). Limit: the scan works on physical lines, so such a line inside a quoted multi-line cell of a one-column file is refused too (default 15) |
| 8 | Input that ends inside a quoted field | `ParserError` | Refused, `runtime.csv_malformed`. Same verdict |
| 9 | Blank header name | `Unnamed: <position>` | The same name, by the written rule of section 7.5 |
| 10 | Repeated header name | `<name>.<n>`, renumbered when that collides | `<name>.<n>`; a collision is refused, `runtime.csv_malformed` |
| 11 | A delimiter that is `"` or is not one ASCII character | Read by the pandas Python engine, or an error | Refused when the dialect is bound, `source_file.bad_delimiter` |
| 12 | A record longer than `block_bytes` | Read, whatever its size | Read up to `block_bytes`, refused above three times that, `runtime.csv_record_exceeds_max_row_bytes` (section 6). A header record longer than `block_bytes` is refused with the same code |
| 13 | Empty file, or only blank lines | `EmptyDataError` | Refused, `runtime.csv_malformed`. Same verdict; the class and text change |
| 14 | Header only, with or without a final line break | One batch of zero rows from `iter_batches` and `open_batches`; a one-chunk table of zero rows from `to_table` | The same: exactly one zero-row batch with the header's names, all `string` |
| 15 | Bytes that are not UTF-8, in the header, a cell of the first block or a cell of a later block | The coded decode refusal | The same coded decode refusal (section 7.7) |
| 16 | Truncated or damaged compressed stream; text named `.gz`; gzip followed by junk | The coded decode refusal | The same coded decode refusal |
| 17 | A `.zst` file | Needs the optional `zstandard` package; refused without it | Read. A refusal becomes a success (allowed class) |
| 18 | A zip or tar that does not hold exactly one member | `ValueError` | Refused, `runtime.csv_malformed`. Same verdict; the class and text change |
| 19 | A column whose cells are all null, or a file with no data row, at the two sites that call `from_pandas` with no schema | Arrow type `null` | `string`. S6 and S7 keep today's emitted bytes (default 12) |
| 20 | Headerless file with a wrong field count | Refused with a line number | Same codes. The detail says "row" where it said "line"; a row counts records, a line counted physical lines |
| 21 | Headerless file with no data row | Refused, `source_file.column_count_mismatch`, "has no data rows ..." | The same code and sentence, raised by the reader |
| 22 | Headerless one-column file whose records are all blank to `str.strip()` but are cells to a CSV parser: a vertical tab, a form feed, U+001C to U+001F, U+0085, or a quoted empty or blank cell | Refused as "no data rows" | Read: each is a row. A refusal becomes a success (allowed class; 107 of 21,000 generated files) |
| 23 | More than 4,096 columns | Read | Refused, `source_file.column_limit` (new code, S1; section 6) |
| 24 | A quoted CRLF anywhere, including across every read boundary | Read | Read. Equal at every offset (section 5.3) |
| 26 | U+FEFF that is not the first character of the file: a second BOM at the start, or the BOM of a second export appended to a first, including as the first bytes of a read | Data: part of the cell or name it stands in; a quote after it does not open a quoted field | The same, at every offset (section 5.3) |
| 25 | gzip with zero padding; two gzip members; bzip2 or xz with trailing bytes | Read (20,000, 20,001, 20,000 rows) | The same rows: the decoders are the same |
| 27 | Bytes that are not UTF-8 and, later in the same read, a NUL byte or a lone CR | Refused, `source_file.nul_byte` or `source_file.lone_cr` | Refused, the coded decode refusal: each read is decoded before its bytes are checked. Same verdict; the class and code differ |

Same on both, checked: CRLF; BOM, also before a quoted header name; a quoted line break; a doubled quote; a quote inside an unquoted field; text after a closing quote; a backslash before a quote; blank lines; a row of only delimiters; a quoted empty cell; all 19 null spellings, quoted and not, and their near misses (` NA`, `NA `, `Na`); leading and trailing spaces; a line of only a form feed, a vertical tab or a no-break space in a one-column file with a header; tab, pipe, semicolon, space and letter delimiters; headerless with names; a header name that is a number, holds a line break or ends in `.1`; one-member zip and tar; an upper-case suffix; a 4,096-column file.

Refused by both with the same code, with and without a header, plain and gzip: a NUL byte (`source_file.nul_byte`) and a carriage return that is not part of CRLF (`source_file.lone_cr`), in a header cell, a quoted field, between records or as the last byte; a file holding both is `source_file.nul_byte` when one read holds both. Neither reader's rule depends on the header. They differ on a partial read (section 10) and in row 27. The old reader's check is `profile/_csv_guard.py`.

### 5.3 Generated files

The generator builds files from rows, not from loose bytes: it picks a column count, a delimiter (`,`, tab, `;`, `|`, space), header or headerless, a line ending, and cells from a pool: plain text, null spellings and near misses, quoted cells with delimiters, doubled quotes, LF and CRLF, quoted cells with 3 to 40 line breaks, quotes inside unquoted cells (`5" x`, `a"b`, `"x"y`, `z"`), U+FEFF inside cells, before cells and before quoted cells, multi-byte text, and long cells that cross a block. Files start with no BOM, one or two. It then injects at most a few defects and records each one it injects (short row, long row, a record split by a quote that does not open a field, whitespace line, lone CR, NUL, unterminated quote). Block sizes are 64, 96 and 256 bytes so that records cross read boundaries in most files; batch sizes are 1, 2, 3 and 65,536.

The reader of section 7, 21,000 files, three seeds, pyarrow 24.0.0:

| Outcome | Files | Share |
|---|---|---|
| Both accept, equal | 14,793 | 70.4% |
| Both refuse | 3,601 | 17.1% |
| Old accepts, new refuses: wrong field count | 1,215 | 5.8% |
| Old accepts, new refuses: whitespace line, one column | 556 | 2.6% |
| Old accepts, new refuses: a record longer than its 64 to 256-byte block | 524 | 2.5% |
| Old accepts, new refuses: a made header name that collides | 204 | 1.0% |
| Old refuses, new accepts (row 22) | 107 | 0.51% |
| Both accept and differ | 0 | 0 |
| New refuses with no recorded defect that explains it | 0 | 0 |

The oracle was compared with the unchanged `CsvLazySource.iter_batches` on every seventh file: 0 mismatches of 3,000. The cell pool is part of the test and is reviewed with it: a narrower pool (no U+FEFF, at most two line breaks in a cell) does not reach the cases of AT21 and AT22. S1 turns this run into a test (PT2).

Promise 10 has its own run. Files are built from loose bytes (letters, spaces, tabs, delimiters, quotes, doubled quotes, LF, CRLF, U+FEFF, a multi-byte character, a null spelling, long runs) and from rows of cells made of the same bytes. Each file is read once as one piece and again with blocks of 16, 23 and 64 bytes, and the two results must be equal. 4,000 files, 12,000 comparisons on pyarrow 24.0.0: 4,787 equal reads, 5,198 equal refusals, 1,242 where both refuse and a different defect of the same file is reported first, 773 where the small block refuses a record longer than itself (checked with the framer), 0 that differ. The same on 14.0.2 and 26.0.1 (3,000 files each, 0 differ). With the leading line feed removed, 2,701 of the 12,000 differ.

Two concatenated BOM-prefixed exports, the second starting `<BOM>"Smith, J\nSuite 4",x` on a 1 MiB read boundary: 43,698 rows from both readers, and the two rows at the join are equal (`\ufeff"Smith` | ` J` and `Suite 4"` | `x`). A file starting with two BOMs: the first name is `\ufeffa` from both. A BOM-led record (quoted with a line break, quoted, unquoted) placed at every offset from 12 bytes before to 12 after one and two read boundaries, 64-byte and 64 KiB blocks: 300 cases, 0 differ; with the leading line feed removed, 122 differ. Same results on 14.0.2.

Short records that defeat the proposed cuts: rows of `5" x,"<20-line cell>",z` at 64 KiB blocks read 2,000 rows equal to pandas; rows of `id,5" nail,"<14 to 40 lines>"` in a 24 MiB file at 1 MiB blocks (longest record under 1.3 KB), with the quote in every row and in 30 percent of rows, and the same at 64 KiB blocks: 16 files, every one read equal to pandas (34,257 to 34,370 rows and 4,263 to 4,335 rows). With the exact cut switched off the same files are refused with the record-limit code.

Quoted CRLF across a boundary: a file with a quoted `\r\n` cell was read with the cell placed so that every byte offset around a read boundary was hit: 120 offsets at 64-byte blocks, 80 at 64 KiB, and at 256 bytes and 1 MiB. 0 wrong cells, 0 refusals.

End to end, before any code exists: a 60,000-row file with a BOM, mixed LF and CRLF, quoted line breaks, doubled quotes, every null spelling and non-ASCII text, plain and gzip, CSV and Parquet targets. With `CsvLazySource` patched to read through the prototype at 64 KiB blocks, the published file had the same SHA-256 as the unpatched run on `full_frame (python)` and `chunked (python)`, eight runs of eight.

## 6. Bounded

Statement. With `block_bytes = B`, `C` columns and batches of `batch_rows` rows:

- Arrow memory held by the reader at any moment is at most `16 * B + 4 KiB * C`, plus two batches of `batch_rows` rows (one being built, one handed to the caller).
- Bytes the reader holds in Python (the read buffer, the piece being parsed, and the framer's copy when the exact cut runs) are at most `6 * B + 2 MiB` while no record is longer than `B`, and at most `10 * B + 2 MiB` otherwise.
- `C` is at most 4,096. A wider file is refused with `source_file.column_limit` from the first record's field count, which the library's tokenizer returns with one column declared (0.06 s and 10.5 MiB for a 1,000,000-column line in the probe).

At the defaults (`B` = 16 MiB, `C` up to 4,096) that is 272 MiB of Arrow memory plus two batches, and 98 MiB of Python bytes (162 MiB for a file with a record longer than a block). Why 4,096: it is the widest file whose per-column term (16 MiB) stays at or under one default block, so the stated ceiling is a block figure with one block of slack, and no source in the corpus or the product's fixtures is wider than a few hundred columns.

How it is measured: the reader accepts a `pyarrow.MemoryPool`. The test passes `pa.proxy_memory_pool(...)`, keeps the pool object alive for the whole test, drops each batch after reading it, and reads `max_memory()`; Python bytes are read with `tracemalloc`. Probe on the prototype, pyarrow 24.0.0, 14.0.2 and 26.0.1:

| Shape | `B` | Arrow peak less two batches | Python peak |
|---|---|---|---|
| 8 columns, empty cells (worst block shape: four offset bytes per empty cell) | 64 KiB, 1 MiB, 16 MiB | 12.3 `B` at each | 4.0 to 4.1 `B` at 1 and 16 MiB |
| 8 columns, one-character cells | 1 MiB | 7.9 `B` | 4.1 `B` |
| 8 columns, 200-character cells | 1 MiB | 3.1 `B` | 4.0 `B` |
| 4,096 columns, empty or one-character cells | 64 KiB | 9.1 to 9.4 MiB, which is 2.3 KiB per column | 1.1 MiB |
| 4,096 columns | 1 MiB | 4.5 `B` | 4.4 `B` |
| 4,096 columns, empty cells | 16 MiB | 188 MiB, which is 11.8 `B` | 64 MiB, which is 4.0 `B` |
| Records of 0.9 `B` and 0.99 `B` | 1, 4 MiB | under two batches | 4.8 and 5.4 `B`; 4.1 `B` |
| Records of 1.5, 1.9 and 1.99 `B` | 1, 4, 16 MiB | under two batches | 5.5, 6.6 and 6.1 `B` |
| Many short rows, then one record of 1.9 `B` | 1 MiB | 5.3 `B` | 8.1 `B` |
| Records of 2.5 and 3.2 `B` (refused) | 1, 4, 16 MiB | 5.0 `B` and under | 8.0 and 9.0 `B` |
| Short records with a stray quote and a 20-line cell (the exact cut runs) | 64 KiB, 1 MiB | 2.0 and 3.9 `B` | 4.2 and 4.0 `B` |

The worst block factor found was 12.3 against a stated 16; the worst per-column cost was 2.3 KiB against a stated 4 (3.3 on a second measurement with another shape). The worst Python figure was 5.4 `B` with no record over a block and 9.0 `B` with one, against a stated 6 and 10. The statement is a measured ceiling with headroom, not a proof (section 19). Process RSS is reported with the numbers, not asserted.

A record over the bound: the reader holds at most two blocks of unread bytes plus the block it just read before it gives up on finding a record end. So a record of at most `B` bytes is always read, a record of more than `3 * B` is always refused with `runtime.csv_record_exceeds_max_row_bytes` (the text holds the table name and `B`), and between the two the answer depends on where the record starts and is the same every time the same bytes are read with the same `B`. The public limit is `B`, fixed at 16 MiB. Nothing is truncated.

What is not bounded: a whole-file read (`to_table`) holds the table, as it does today. The bound is on the reader, not on what the caller keeps.

## 7. Design

### 7.1 The interface (S1)

`decoy_engine/io/csv_text.py`:

```python
MAX_COLUMNS = 4096
DEFAULT_BLOCK_BYTES = 16 * 1024 * 1024

@dataclass(frozen=True)
class CsvTextRead:
    """What to read. Every field is declared by the caller; nothing is taken from cells."""
    delimiter: str                           # one printable ASCII character or a tab, not '"'
    column_names: tuple[str, ...] | None     # None: the first record is the header
    null_values: tuple[str, ...]             # spellings read as null; () keeps every cell
    columns: tuple[str, ...] | None = None   # projection, in output order
    codec: str | None = None                 # gzip, bz2, xz, zstd, zip, tar, or None
    block_bytes: int = DEFAULT_BLOCK_BYTES

def csv_codec(path: str | os.PathLike[str]) -> str | None: ...

def read_csv_names(
    open_handle: Callable[[], FileHandle], read: CsvTextRead, *, table: str,
    decoder_failure: Callable[[Exception], bool] | None = None,
) -> tuple[str, ...]: ...

def read_csv_text(
    open_handle: Callable[[], FileHandle], read: CsvTextRead, *, table: str, batch_rows: int,
    decoder_failure: Callable[[Exception], bool] | None = None,
    memory_pool: pa.MemoryPool | None = None,
) -> Iterator[pa.RecordBatch]: ...
```

- `open_handle` returns a fresh policy-issued handle on the file. The module opens no path. `read_csv_text` opens the file twice when there is a header: once for the header pass (section 7.4), once for the data pass. A source that can be opened only once is not served by S1 (section 20).
- `read_csv_names` returns every column name of the file in file order after the name rule. With `column_names` given it returns them.
- `read_csv_text` is a generator. It closes its stream when it ends, fails or is closed (AT17).
- `decoder_failure` is the caller's predicate for "this exception is a decoding failure". The reader hands it to the stream guard and never interprets it (section 7.7).
- `CsvTextRead` construction refuses a delimiter outside the domain with `ValueError`; the binding refuses it earlier with the registered code (section 7.8).
- The module takes no `CsvDialect` (layers, section 4.4).

Two adapter functions hold every library call:

- `fileaccess/adapters/serial.py` `decoded_stream(handle, codec, decoder_passthrough)` returns the decoded byte stream of a handle, opening it under the guard with the caller's predicate (a zip or tar is opened eagerly and can fail right there), and `read_piece(handle, stream, size, decoder_passthrough)` is one guarded `stream.read(size)`.
- `fileaccess/adapters/arrow.py` `read_csv_text_piece(handle, *, delimiter, names, null_values, include, on_invalid_row, memory_pool)` parses one piece held in a `MemoryHandle`: `pyarrow.csv.read_csv(handle.library_path(), ...)` with `use_threads=False`, `block_size` one byte larger than the piece, `column_names=names`, `newlines_in_values=True`, `invalid_row_handler=on_invalid_row`, `column_types` naming every column `string`, `strings_can_be_null=True`, `include_columns=include`, under `guarded_with_parser_errors` with `ArrowInvalid` and `ArrowKeyError` as the named classes. The positional names, the type map and the convert options are built once per read and passed in, not rebuilt per piece.

### 7.2 The byte scan

The reader pulls `block_bytes` at a time through `read_piece`, filling each read fully. On every read, before anything is parsed, it:

1. Drops a BOM at the start of the file.
2. Decodes the bytes with an incremental UTF-8 decoder and discards the text. Invalid UTF-8 raises `UnicodeDecodeError` here, in the reader's own code, with a sequence split across two reads handled by the decoder's state.
3. Notes a NUL byte.
4. Notes a carriage return not followed by a line feed, carrying a trailing CR to the next read. A CR that is the last byte of the file is lone.
5. Notes a physical line made only of spaces and tabs (at least one), including the first line, a line split across two reads at any byte (also between the CR and the LF of its ending), and a last line with no line break. A space or tab that is the declared delimiter does not count: such a line holds fields and is a field-count matter. This flag is used only when the file has one column.

The reader refuses on flag 3, on flag 4, and on flag 5 in a one-column file, before it yields any row of the read that set the flag. All five steps are C-level calls on the block (`bytes.find`, a compiled pattern, the codec); none walks records in Python.

`io/csv_bytes.py` (`ByteVet`) owns the NUL and lone-CR rule of steps 3 and 4. The reader feeds it every read and supplies its own two refusals.

### 7.3 Cutting and verifying

The buffer is cut at a line feed and the part before the cut is parsed as a whole. The library never reads past the cut, so it has no block boundary inside data.

Where to cut. Four proposals are tried in a fixed order: the last line feed preceded by an even number of quote characters in the buffer; the last one preceded by an odd number; the ones before those two. In a file quoted as RFC 4180 describes, the first proposal is a record end.

When no proposal verifies, the cut is found exactly. The buffer starts at a record start, so the engine's record framer (`io/csv_framer.py`, same package) can walk it: a quote opens a quoted field only at field start, a doubled quote inside a quoted field is data, and a line feed outside a quoted field ends a record. Those are the library's rules (the framer's docstring states them as such, and the verification below would reject a cut where they differed). The end of the last whole record the framer yields is the cut. The framer is comma-only today (`_COMMA` is a constant used at one place); S1 adds a `delimiter` keyword with the comma as its default. The keyword replaces the constant at its one use, the `at_start` comparison at `io/csv_framer.py:156` (a quote opens a field only after a delimiter or a record end), so framing is right for every declared delimiter; AT22 runs with tab and pipe. Two details: a lone CR never reaches it, because the scan has refused the file; and when the buffer begins with U+FEFF the framer is given one line feed first, because it treats a BOM at the start of its input as a file BOM. The exact cut is still verified like any other.

How a cut is verified. The piece is parsed between two additions. In front: one line feed, so that the library's input never starts with a BOM. The library skips the empty line, and row numbers and field counts in refusals are unchanged (probe: the 37-line verdict table is byte-identical with and without it on the three versions). Behind: an end marker of eight control bytes (U+001E and U+001F alternating), which lie outside the delimiter domain and cannot be typed as a delimiter or a quote. If the piece ended between two records, the marker comes back as a record of its own: in a file of two or more columns as an invalid row of one field, exactly once and as the last record of the piece (the handler sees its text and number); in a one-column file as the last row, which is removed. If the piece ended inside a quoted field, the marker is swallowed into a cell and the test fails. A marker-shaped line anywhere else in the piece is an ordinary record: in a wider file it is a wrong field count, in a one-column file it is a cell and is kept. The library's own tokenizer decides; the proposals and the framer only say where to ask.

Outcomes. A verified cut yields the piece's rows and the rest of the buffer is kept. If neither a proposal nor the exact cut verifies (the buffer holds no whole record) and the buffer holds less than two blocks of unread bytes, one more block is read. If it holds more, the file is refused with the record-limit code, which is then true: a record longer than two blocks is in the buffer. At the end of input the whole remaining buffer must verify, or the file is refused as ending inside a quoted field.

Wrong field counts. The handler stores the row number and the two counts of every invalid row and answers `skip`. After the parse, the first stored row that is not the marker makes the reader refuse with the file-wide row number (rows before the piece plus the number in the piece). The refusal is raised from the reader's own frame, after the library call has returned, so nothing is chained.

In the probe file (181 MB, 2,000,000 rows, one quoted column) every block took one parse: 52 parses, 0 retries, 0 exact cuts. In the files of short records with a stray quote and a many-line cell, 9 to 46 reads per file needed the exact cut.

### 7.4 The header pass and the width check

Before the data pass, the reader reads one prefix of the file: 64 KiB, then 1 MiB, then `block_bytes`, each from a fresh open, stopping at the first size that holds the whole header record. A prefix that is not the whole file is trimmed to a cut of section 7.3 first (a proposal, then the exact cut), so it never ends inside a multi-byte character or a record. It is parsed behind one line feed like every piece, with the file's first BOM already dropped by the scan, so a second BOM at the start of a file is part of the first name, as it is today. A prefix that holds only blank lines so far is not a file without records: the next size is tried.

1. Width. The prefix is parsed with one column declared; the handler's report for record 1 gives the first record's field count. More than `MAX_COLUMNS` is refused here, before any per-column object exists.
2. Names. The prefix is parsed with positional names `"0"` to `"W-1"` and must verify as section 7.3 requires. The first row's cells are the written header names (a null cell is a blank name).
3. No size works: the header record is longer than `block_bytes`, refused with the record-limit code. The file ends inside the header's quoted field: refused. No record at all: refused.

Cost on the probe file: 1.3 ms, against 1.8 ms for today's `preflight`.

With `column_names` given there is no header pass: the width is the number of given names (refused above `MAX_COLUMNS`).

### 7.5 Header names

The library is given positional names only, in the header pass and in the data pass. Written names never reach `column_types` or `include_columns`, so a repeated name cannot make two fields share a type entry and a projection cannot pick the wrong one. In the data pass the header record is the first returned row. It is compared with the names the header pass returned (a null cell matches a name that is a null spelling) and dropped. A mismatch means the file changed between the two opens and is refused, `runtime.csv_malformed` with cause `header_changed`.

The written rule, following the pandas convention for unnamed and repeated header cells:

1. A blank name at position `i`, counted from 0, is `Unnamed: i`.
2. The k-th repeat of a name, k from 1, is `name.k`.
3. If a name made by rule 1 or 2 equals any other column's name, written or made, the file is refused.

Probe: on 38,884 generated headers the rule gave the names pandas gives in 36,846 and refused the other 2,038 under rule 3. A projection is resolved against the ruled names and turned into positions; a projected name that is missing or given twice is a `ValueError` that quotes no name. Probe: on a header `a,a,b` the projection `a.1, b` returns the second and third fields; on a header of three blanks, `Unnamed: 2, Unnamed: 0` returns the third and first.

Batches are built with `pa.concat_arrays` and `pa.RecordBatch.from_arrays(arrays, names=ruled)`. The design uses no `RecordBatch.rename_columns`, `pa.concat_batches` or `RecordBatch.set_column`, none of which exists in pyarrow 14.0.2. The reader uses no API newer than pyarrow 14.0.2. The engine itself does not import below 16.0.0 today (`safe_output/_file_metadata.py` names `pyarrow.types.is_list_view`), so the declared floor needs its own fix. This row does not change the floor (section 21).

### 7.6 Codecs

`csv_codec` is one literal table from a lower-cased suffix to a codec name: `.gz` gzip, `.bz2` bz2, `.zst` zstd, `.xz` xz, `.zip` zip, `.tar`, `.tar.gz`, `.tar.bz2`, `.tar.xz` tar. It equals what pandas infers today for the 20 suffixes probed. A test compares the table with pandas for as long as pandas is a test dependency.

gzip, bzip2 and xz decode through `gzip.GzipFile`, `bz2.BZ2File` and `lzma.LZMAFile`. zip and tar open through `zipfile` and `tarfile` and must hold exactly one member. zstd decodes through `pyarrow.CompressedInputStream`. Every decoder is read with sized reads only.

### 7.7 Refusals and decoder failures

| Condition | Raised as | Text |
|---|---|---|
| Wrong field count | `source_refusal`, `source_file.column_count_mismatch` | `row N has K fields but the header declares E` (headerless: `but column_names declares E`) |
| Headerless, no data row | `source_refusal`, same code | today's sentence |
| NUL byte | `source_refusal`, `source_file.nul_byte` | today's sentence |
| Lone CR | `source_refusal`, `source_file.lone_cr` | today's sentence |
| More than 4,096 columns | `source_refusal`, `source_file.column_limit` (new, S1) | `has K columns; at most 4096 can be read` |
| Ends inside a quoted field; no record; whitespace-only line in a one-column file; archive without exactly one member; a made header name that collides; the header differs between the two opens | `CsvMalformed(table=..., cause=...)`, `runtime.csv_malformed` | the code, the table name and one fixed cause word per row of this list |
| Record over the limit | `CsvRecordExceedsMaxRowBytes(table=..., max_row_bytes=B)` | the code, the table name and `B` |
| A parsed piece whose schema is not all `string` | `AssertionError` | none; it is a defect of the reader, not of the file |

`runtime.csv_malformed` carries these causes (and `parse_error`, default 22) with one outcome class. Telling them apart is the `cause` word, which is part of the text and of the exception's `detail`. Splitting them into codes is not part of this row.

Decoder failures are not refusals of the reader. They are classified at one place, in the caller's layer, as today:

- Invalid UTF-8 is raised by the reader's own decoder as `UnicodeDecodeError` (section 7.2). It never passes through a library call.
- A damaged, truncated or wrongly named compressed stream fails inside `stream.read`, which runs under `read_piece`, or, for a zip or tar, when the archive is opened in `decoded_stream`, which runs under the same guard with the same predicate (`BadZipFile` and `TarError` are in the predicate today). The guard receives the caller's `decoder_failure` predicate as `decoder_passthrough`; a failure it accepts passes through unchanged under a strict policy too, and any other library failure becomes the value-free read error.
- The binding in `profile` wraps the reader in the existing `decoded` and `translating` helpers, which replace a decoder failure with the decode refusal of `profile/_csv_decode.py:55`, raised after the `except` closes.

`is_decoder_failure` stays in `profile`; the reader takes it as an argument, so `io` imports nothing upward. Probe, with the engine's own guard and `translating`, under the ambient and a rooted policy: a Latin-1 cell, a Latin-1 header, a Latin-1 cell in the third block, a truncated gzip and text named `.gz` text named `.zip`, a truncated zip, text named `.tar` and a truncated `.tar.gz` each gave `runtime.chunked_passthrough_value_unrepresentable` with no cause and no context, under both policies. Without the predicate a rooted policy gave the value-free read error, which is why the argument exists.

S1 adds one reason code, `source_file.column_limit`, and changes no existing registry row.

### 7.8 The binding

`CsvLazySource` keeps its fields, its identity protocol and its public methods. Its private `_chunks` (pandas frames) gains a twin `_text_batches(batch_rows, columns)` that:

1. Refuses a delimiter that is `"` or not one ASCII character with `source_refusal(source_file.bad_delimiter)`. Today's dialect check admits any single printable character; this is the one place the run path narrows it.
2. Builds a `CsvTextRead` from the dialect (`delimiter`, `column_names`, `PANDAS_DEFAULT_NA_VALUES`, `columns`, `csv_codec(path)`).
3. Calls `read_csv_text` with an opener that asks the file-access policy for the path, and `decoder_failure=is_decoder_failure`, inside `translating`.

Each of S2 to S5 switches one method from `_chunks` to `_text_batches`. `OpenedCsvBatches` (line 70) takes an iterator of pandas frames today; S4 changes it to take an iterator of record batches and drops its call to `_batch`. When the last method has moved, `_chunks`, `_batch` and the pandas import are deleted.

### 7.9 The order in which run reads move

1. S2: `preflight` and `_measure`.
2. S3: `to_table`. Full-frame and sequential runs. Today's whole read is built from 65,536-row chunks; the new one uses `batch_rows=65536`, so the chunk layout of the table is the same.
3. S4: `open_batches` and `OpenedCsvBatches`. Chunked and native chunked runs.
4. S5: `iter_batches`. Out-of-core runs and the column scans that use it. `_chunks` is deleted.
5. S6: the two engine reads outside the lazy source: the declared-column header and the lifecycle sample.
6. S7: the CLI resident read.

Between S2 and S5 a route may still read batches through pandas. Whether every route asks for facts before its first batch is not assumed: `subset/_inputs.py:90`, `declared_casting/_stream.py:158` and `execution/out_of_core/_null_int_guard.py:55` read without a proven facts-first order. What makes the interval safe is the subset property of promise 9: a file both readers accept reads equal, so a route that has not moved still reads the same rows, and a file only the old reader accepts is refused at the first moved read it meets. S2's route test (section 11) checks, per route, that such a file ends in the coded refusal and publishes nothing; a route where it does not is moved in the same slice or S2 stops. The identity check stays where it is (`open_batches`); no slice adds one.

## 8. Design notes

- Deep module (Ousterhout): two functions and one record hide the scan, the cut, the marker, the header pass, the codecs and the batching. Callers state a dialect and a batch size.
- Dependency direction: the reader is in `io`, below `profile`, and knows nothing of `CsvDialect`, `LazySource`, routes or which exceptions are decoder failures. The binding is in the caller's package.
- One place per fact: null spellings stay in `PANDAS_DEFAULT_NA_VALUES`; the codec table is `csv_codec`; the refusal shape is `source_refusal`; the block size, the column limit and the marker are one constant each; the header rule is one function.
- No flag arguments: headerless is `column_names is not None`; there is no `strict`, `exact` or `mode` switch.
- The library does what it is good at (tokenizing, null spellings, building columns); the reader does what the library has no option for (framing, the end-of-input check, byte-level refusals). Neither repeats the other's work per record.
- The module docstring cites what was read: RFC 4180 section 2 for the quoting rule; the Arrow CSV documentation page for the parse options; the engine's `io/csv_framer.py` for frame-then-parse and for the framing rules. It states the two library behaviors that make self-framing necessary (section 3) as facts with the versions they were observed on.
- No abstraction is added for "a reader": there is one implementation and no second is planned.

## 9. Failure modes

| Failure | What happens |
|---|---|
| A refusal mid-stream, after batches were handed on | The generator raises; the caller's run fails and publishes nothing (atomic publication is the caller's and is unchanged) |
| pyarrow error text holds a cell | Never forwarded. The adapter lets only named classes through, and the reader replaces each with `runtime.csv_malformed`, raised outside the `except` block. AT13 checks a canary cell and a canary header in every refusal |
| An Arrow failure the reader does not expect | Mapped to `runtime.csv_malformed` (named classes) or the value-free read error (anything else, strict policy) |
| A future pyarrow changes the handler or the tokenizer | The verdict tests fail on the upgrade. The reader depends on three library behaviors only: positional `column_names`, the invalid-row handler's counts and row number, and "end of input inside a quote is accepted". Each has a test of its own (AT7, AT8) |
| A file with a stray quote where none of the proposed cuts verifies (for example a quote inside an unquoted cell and a quoted cell with many line breaks in the same row) | Read. The exact cut of section 7.3 finds the record end, and the files read equal to pandas (section 5.3). Without the exact cut such a file would be refused with the record-limit code although its records are short; AT22 and the PT2 cell pool hold the shape. The cost is speed on such files (section 19) |
| A file with several defects | Refused. Which defect is named can depend on `block_bytes`, because the scan sees a whole read before the parser sees its records (1,242 of 12,000 comparisons in the promise-10 run). The verdict does not depend on it |
| A real line equal to the marker | In a one-column file it is a cell and is kept (probe). In a wider file it is a wrong field count, as any one-field line is |
| Decoder memory (a small compressed file that expands hugely) | The decoder is read with sized reads; the bound of section 6 holds on the decoded side |
| The file changes between the header pass and the data pass of one read | The data pass compares its first record with the header names and refuses on a difference; a changed width is a wrong-field-count refusal. A change that keeps the header is not seen by the reader |
| The file changes between the facts pass and the batch read | `open_batches` checks the file identity and refuses with `lazy_source_changed`, as today. `to_table` and `iter_batches` have no identity check today and get none from this row |
| The process exits after a refusal or after a generator was closed early | Clean exit. Probe under CPU load, 30 processes per case: 13 cases (success, early close, field-count refusals in the first and a later piece, a record across a boundary, invalid UTF-8, NUL, an unterminated quote, a truncated gzip, a too-wide file, headerless) with 0 aborts and 0 hangs of 390; and 6 of those cases again with the planned adapter shape, 0 of 180 |
| The lifecycle estimate still prices a pandas frame for CSV ingest (`execution/pipeline/_lifecycle.py:304`) after S3 | The estimate is then high, never low. S3 re-measures and corrects the ingest term in the same slice |

## 10. Slices

| Slice | What | Risk | Contract bucket | Depends on | Docs | Sentry and baseline effects |
|---|---|---|---|---|---|---|
| S0 (engine) | Move `source_refusal` to `io/source_refusals.py`. Same name, same body, same text | R1 | none: a refactor | nothing | `_MAP.md` row for `io/` | Re-keyed, each to the new path and nothing else: `tests/sentry/test_reason_registry.py:165` and `:917` (`HELPER_SINKS`), `tests/unit/profile/test_reason_registry_config_explicit_e2.py:51`, and the baseline key `profile/_csv_reader.py::source_refusal::c02e36b407` in `tests/sentry/baselines/config-refusal-text.json`. `test_reason_registry.py:835` filters call sites in `profile/_csv_reader.py`, which stay; it must pass unchanged. Importers updated: `execution/_strategies/_composite.py:41`, `profile/_declared_columns.py:23`, and `profile/_csv_reader.py` itself |
| S1 (engine) | `io/csv_text.py`, the adapter functions, the reason code `source_file.column_limit`, the acceptance file, the parity harness. No caller. Built and held until 1.0.0 | R2 | additive: one new reason code; nothing else visible | S0 | changelog fragment; `CODEMAP.md` and `_MAP.md` rows for `io/`; one "Where Things Go" row for `io/`; the reasons reference regenerated for the new code | File-access registry unchanged (189 at the base). Inference baseline 87 to 88 (default 14). `PASS_THROUGH_CALLERS` grows as section 16 lists. Reason fixtures and baselines gain the new code. pandas baseline unchanged |
| S2 (engine) | `preflight` and `_measure` read through the new reader. The refusals of section 5.2 become visible | R2 | contract change: new refusals for runs that are valid today, in the release class of the owner decision, 2026-12-24 | S1; 1.0.0 released | contract 3.4 paragraph on CSV sources and its limits; `tests/parity/SEMANTIC_DIFFERENCES.md` rows; release notes | none expected |
| S3 (engine) | `to_table`; the lifecycle CSV ingest term | R2 | 1.x patch: same output bytes | S2 | none | none |
| S4 (engine) | `open_batches`; `OpenedCsvBatches` takes record batches | R2 | 1.x patch: same output bytes | S2 | none | none |
| S5 (engine) | `iter_batches`; delete `_chunks` and `_batch`; guard test that run packages do not name `read_csv_source`. `profile/_csv_guard.py` stays: it serves `read_csv_source` and the column-names file | R2 | 1.x patch: same output bytes | S3, S4 | `_MAP.md` | pandas baseline: `profile/_lazy_csv.py::None::import pandas` removed |
| S6 (engine) | The declared-column header and the lifecycle sample | R1 | 1.x patch | S5 | none | inference: `_lifecycle_inputs.py::_read_csv::Table.from_pandas:no-schema` removed; pandas: `_read_csv::.from_pandas` removed |
| S7 (CLI) | `read_source` reads a CSV through the lazy source's `to_table` | R2 | 1.x patch if the bytes hold; else back to the owner | an engine release with S5; the CLI pin | CLI changelog | CLI baselines: `_sources.py::read_source::Table.from_pandas:no-schema` and `::.from_pandas` removed |

S1 is two commits: the reader, the adapters, the reason code and AT1 to AT19 first; the parity harness (PT1, PT2) second. S3, S4 and S5 are independent of each other after S2 and touch one method each in the same file, so they are built one at a time.

What S2 changes for a user, measured on the CLI today (`--no-native`, exit codes as printed):

| Input | Today | After S2 |
|---|---|---|
| A short row | exit 0, the row is written with nulls | the coded field-count refusal |
| A long row late in the file; an empty file; an unterminated quote | exit 1, "Cannot estimate capacity -- source not parsed" | a coded refusal naming the cause |
| Latin-1 bytes | exit 3, the decode refusal | unchanged |
| Headerless file, wrong field count | exit 1, `source_file.column_count_mismatch`, "line N" | the same code; "row N" |

Two differences S2 must also handle:

- `read_csv_names` reads the header prefix only (64 KiB when the header fits). `read_csv_source(nrows=0)` refuses a NUL byte or a lone CR anywhere in what pandas reads ahead (256 KiB observed, pandas 2.3.3). On `a,b`, 80 KB of rows and then either byte, today's header read refuses and `read_csv_names` returns the names, while `read_csv_text` refuses the file. A caller that takes facts from the names alone has not checked the file. S6 moves such a caller (the declared-column header): the refusal then comes from a later read.
- A truncated `.zst` file. With `zstandard` installed today's reader can return a short table with no error (18,884 of 20,000 rows in a probe with 20 bytes cut off); the new reader gives the decode refusal. A run that succeeds today then fails.

The reader raises two exception families (`PipelineValidationError` through `source_refusal`, and the `BoundedReadError` conditions), which may map to different exit codes. S2's test pins the exit code and the code text per cause, for every cause of section 7.7, on each route. The values, and which of routing or reading reports first, are measured in S2 and written into its release note; they are not asserted here.

Stop marks.

- STOP after S1: nothing further is built before 1.0.0 is released.
- STOP inside S1 if AT20 or PT2 finds a file that both readers accept and that differs, or a file the old reader refuses and the new one accepts outside rows 17 and 22: the slice does not go to review; the bytes go to the owner.
- STOP inside any of S3, S4, S5 or S7 if one output byte differs on the parity corpus.

Tickets. One per slice; the title starts with the repo.

| Ticket | Risk | Playbook | Blocked by |
|---|---|---|---|
| `engine:` S0, move the source refusal constructor to `io` | R1 | refactor | nothing |
| `engine:` S1, Arrow CSV text reader and parity harness (held until 1.0.0) | R2 | feature | S0 |
| `engine:` S2, CSV facts through the Arrow reader | R2 | contract | S1, 1.0.0 released |
| `engine:` S3, whole-table CSV read | R2 | refactor | S2 |
| `engine:` S4, chunked CSV read | R2 | refactor | S2 |
| `engine:` S5, out-of-core CSV read, delete the pandas path | R2 | refactor | S3, S4 |
| `engine:` S6, header and sample reads | R1 | refactor | S5 |
| `cli:` S7, resident CSV read | R2 | refactor | S5 in a released engine |

## 11. Acceptance tests

S0: the four pins of the slice table pass after the move; `rg source_refusal src` shows one definition; the refusal text baseline differs by one re-keyed entry. Mutation: leave a second copy in `profile/_csv_reader.py`; `test_no_ad_hoc_reason_codes` fails, which is what guards the single definition.

S1, written first; each fails before the module exists. A leading blank line followed by a header longer than the first prefix is one more case of AT14 (read, not refused). `tests/unit/io/test_csv_text.py`, which must pass on pyarrow 14.0.2 as well as the locked version:

| Id | Test | Asserts | Mutation that must turn it red |
|---|---|---|---|
| AT1 | `test_every_column_is_text_whatever_the_cells_hold` | integers, decimals, dates, booleans and leading zeros come back as the written text; every field of every batch is `string` | drop `column_types` |
| AT2 | `test_null_spellings_are_the_ones_passed` | the 19 spellings quoted and unquoted are null; near misses are text; `null_values=()` keeps every cell | drop `strings_can_be_null` |
| AT3 | `test_batches_hold_exactly_batch_rows` (1, 2, 3, 65536; 64-byte blocks) | every batch but the last has `batch_rows` rows; the concatenation equals the whole read | yield each piece as it is parsed |
| AT4 | `test_projection_is_by_position` | unique names in a new order; `a.1` on a header `a,a,b`; `Unnamed: 2, Unnamed: 0` on three blank names; a missing or twice-given name is a `ValueError` whose text holds no name | pass the written names to `include_columns` |
| AT5 | `test_the_declared_dialect_is_applied` (tab, pipe, semicolon, space, a letter; headerless names; BOM; CRLF; doubled quote; quoted line break) and `test_a_delimiter_outside_the_domain_is_refused` (`"`, a non-ASCII character, two characters, a line feed) | exact tables; `ValueError` | pass a comma to the library whatever the declared delimiter |
| AT6 | `test_header_names_follow_the_written_rule`, `test_header_rule_agrees_with_pandas_where_it_answers` (generated headers, fixed seed) | the three rules; a collision is refused; where the rule answers, pandas gives the same names | number repeats from 0 |
| AT7 | `test_a_wrong_field_count_is_refused_by_row` (short; long; whitespace-only line in a wide file; a marker-shaped line in a wide file; headerless; in the first block and in the tenth) | code; the file-wide row number; both counts | do not add the rows before the piece to the row number |
| AT8 | `test_input_that_ends_inside_a_quote_is_refused` (in the last block; right after an opening quote; after a doubled quote; one column; a marker-shaped line followed by an unterminated quote; inside the header) and `test_the_framer_agrees` | code and cause; a one-column file whose real last cell equals the marker is read with the cell kept; the framer raises `CsvUnterminatedQuote` on the refused bytes and on no accepted file of the corpus | accept a marker found anywhere in the piece |
| AT9 | `test_nul_and_lone_cr_are_refused` | both codes; a CR that is the last byte of one read followed by a non-LF first byte of the next is refused; a CR that is the last byte of the file is refused; a CR ending one read with an LF starting the next is read; CRLF inside a quoted cell is read | forget the trailing CR between reads. The cases above include one that only this state catches |
| AT10 | `test_a_quoted_crlf_reads_whole_at_every_offset` (64-byte and 64 KiB blocks; the cell placed at every byte offset from two bytes before a read boundary to two after, and across two boundaries) | the cell is `\r\n` exactly, at every offset; no refusal | give the library a `block_size` smaller than the piece. Probe: the mutated read fails or returns `\r` |
| AT11 | `test_the_memory_bound` (the shapes of section 6, at 64 KiB and, for the empty-cell and long-record shapes, at 1 MiB, where the fixed 2 MiB of the Python bound no longer hides held blocks; the long-record shapes there also hold the Arrow peak under 6 and 10 blocks; with the 4,096-column shape, records of 0.99 `B` and of 1.99 `B`, many short rows followed by one record of 1.9 `B`, and a refused record of 3.2 `B`; `block_bytes` 64 KiB; `batch_rows` 256; file of at least 200 blocks where the shape allows; the pool object kept alive; `io.csv_framer` imported before `tracemalloc` starts, because a first import inside the measured read shows as about 70 MiB) | `pool.max_memory() <= 16 * B + 4096 * C + 2 * largest batch`; `tracemalloc` peak `<= 6 * B + 2 MiB` for the shapes with no record over `B` and `<= 10 * B + 2 MiB` for the others | collect every piece before yielding |
| AT12 | `test_the_record_and_column_limits` | a record of exactly `block_bytes` is read at 16 start offsets; a record of `3 * block_bytes + 1` is refused with the record code at each; a header longer than `block_bytes` is refused with the record code; 4,096 columns are read; 4,097 are refused with `source_file.column_limit`, also headerless | raise `MAX_COLUMNS` in the check only |
| AT13 | `test_no_refusal_holds_a_value_or_a_cause` (every refusal; canary cell `123-45-6789`, canary header) | the canaries are absent from `str`, `repr`, `args` and `detail`; `__cause__ is None and __context__ is None` | `raise ... from exc` |
| AT14 | `test_empty_header_only_and_no_data_files` | no bytes and only blank lines are refused; a header with and without a final line break gives `[0]` as the list of batch sizes, the names, all `string`; a one-column header-only file the same; a headerless file with no data row is refused with today's sentence | return no batch for zero rows |
| AT15 | `test_one_column_whitespace_lines` | a line of spaces or tabs, ending in LF and in CRLF, is refused as the first line, a middle line, the last line with and without a line break, and after a BOM; a `\t\r\n` line is refused when it starts at each of the 12 byte offsets around a read boundary, which includes the split between its CR and its LF; a line of the delimiter itself (a tab in a tab-delimited file) is the field-count refusal; a quoted `"  "` cell is read; a form-feed, vertical-tab and no-break-space line is read as a cell; the same line in a two-column file is the field-count refusal | reset the scan's line state at each read |
| AT16 | `test_decoder_failures_become_the_decode_refusal` (Latin-1 cell, Latin-1 header, Latin-1 cell in a later block, a multi-byte character split across two reads (read, not refused), truncated gzip, bzip2 and xz, text named `.gz`, gzip with a junk tail, text named `.zip`, a truncated zip, text named `.tar`, a truncated `.tar.gz`), under the ambient policy and a rooted policy, through `translating` with `is_decoder_failure` | each failure is the decode refusal with no cause and no context under both policies; without the predicate a rooted policy gives the value-free read error | drop the `decoder_passthrough` argument in `read_piece` |
| AT17 | `test_each_codec_reads_to_the_end`, `test_the_codec_table_equals_pandas`, `test_the_stream_is_closed` | gzip, bz2, xz, zstd; gzip with zero padding and with two members, bzip2 and xz with trailing bytes give the rows the old reader gives; zip and tar with one member; two members refused; the stream is closed after exhaustion, after a refusal and after `generator.close()` | map `.gz` to no codec |
| AT18 | `test_refusals_are_the_same_under_a_strict_policy`, `test_the_process_exits_cleanly` (subprocess: a refusal in the first piece, a refusal in a later piece, an early close, a decoder failure; 10 processes each) | same code and text under a rooted policy; an unrelated library failure is the value-free read error; every subprocess exits 0 | pass no parser-error classes to the guard |
| AT20 | `test_a_piece_parsed_alone_equals_the_bytes_in_context` (promise 10: files of loose bytes and of rows of loose-byte cells, U+FEFF in the pool, fixed seeds; each read as one piece and with blocks of 16, 23 and 64 bytes) | equal names, rows and cells; or both refused; or the small block refuses a record that the framer measures as longer than the block. Anything else fails with the bytes | parse a piece without the leading line feed. Probe: 2,701 of 12,000 comparisons fail |
| AT21 | `test_a_bom_that_is_not_the_first_bytes_is_data` | two BOMs at the start: the first name begins with U+FEFF; two BOM-prefixed files concatenated with the second BOM on a read boundary: the rows at the join equal the one-piece read; a BOM-led record, quoted with a line break, quoted, and unquoted, at every offset from 12 bytes before to 12 after one and two read boundaries, 64-byte and 64 KiB blocks: equal to the one-piece read; the header pass with a BOM-led second line; a BOM-led quoted record that starts a buffer which needs the exact cut (rows with a quote inside an unquoted cell and a many-line quoted cell after it, so the proposals fail), read equal to the one-piece read | the same as AT20, and separately: do not give the framer its line feed when the buffer starts with U+FEFF |
| AT22 | `test_short_records_are_never_refused_as_too_long` (rows with a quote inside an unquoted cell and a quoted cell of 14 to 40 lines, in every row and in 30 percent of rows, 64 KiB and 1 MiB blocks, file over two blocks; tab and pipe delimiters too) | every row is read and equals the one-piece read; no record-limit refusal while the longest record is under `block_bytes` | skip the exact cut |
| AT23 | `test_the_data_pass_checks_the_header` (the opener returns a file with another header on its second call; with the same header and other rows) | the first is refused with cause `header_changed`; a header name that is a null spelling does not trip it | drop the comparison |
| AT19 | `test_nothing_in_src_imports_the_reader_yet` (syntax-tree walk of `src/`; deleted by S2) | no module but `io/csv_text.py` names `csv_text` | import it in `profile/_lazy_csv.py` |

`tests/parity/csv_text/test_reader_parity.py` (pandas is a test dependency):

| Id | Test | Asserts | Mutation |
|---|---|---|---|
| PT1 | `test_corpus_verdicts` (every row of section 5.2 and the "same on both" list; batch sizes 1, 2, 3 and 65,536; block sizes 64 bytes and the default; plain and each codec; with and without a projection) | each case has a recorded verdict: `equal` by section 5.1, `refused:<code>` with the old reader's result beside it, or `new_accepts:<class>` for rows 17 and 22. A verdict that changes fails. The oracle equals `CsvLazySource.iter_batches` on every case | remove `NULL` from the null list |
| PT2 | `test_generated_files_never_differ_silently` (the generator of section 5.3 with its full cell pool: U+FEFF, cells of many line breaks, quotes inside unquoted cells; fixed seeds; 64, 96 and 256-byte blocks; `batch_rows` 1, 2, 3 and 65,536) | allowed outcomes: equal; both refuse; new refuses and the generator's own record of injected defects holds a defect of that class; old refuses and the new accepts and the file is headerless, one column, with every record blank to `str.strip()`. Anything else fails with the bytes. The test prints the count of each outcome and fails if "both accept, equal" is under half of the files, so it cannot pass by refusing | make the one-column whitespace check a no-op |

The cases of `_corpus.py` stand in the order of the rows of section 5.2, then the "same on both" list.

The class predicates are independent of the reader: they read the generator's record of what it injected, not the file through any code of `csv_text`. The harness has its own copy of the six lines of `_batch`. PT1 is enumerated; PT2 is a property over generated files and does not prove real-world files. Neither test runs a route: S3 to S5 do.

S2: `tests/unit/profile/test_lazy_csv.py` gains `test_facts_come_from_the_text_reader` (rows and null counts equal the old pass on the corpus) and `test_a_file_the_reader_refuses_is_refused_on_every_route` (each refused class of section 5.2 and each cause of section 7.7 on `auto`, forced chunked, forced out-of-core and the three reads named in section 7.9: the coded refusal, its pinned exit code, no output file). Mutation: leave `_measure` on `_chunks`.

S3, S4, S5: one parametrized integration test each, `tests/integration/source_read/test_csv_route_bytes.py::test_<route>_output_bytes_are_unchanged`, over the corpus, plain and gzip, CSV and Parquet targets. The expected SHA-256 values are recorded on the slice's parent commit and committed with the test. Each of the three also runs with `block_bytes` set to 64 KiB, so that every route crosses many read boundaries. Mutation for each: pass `null_values=()` in the binding. S4 adds `test_opened_batches_take_record_batches`.

S5 guard: `tests/sentry/source_read/test_csv_run_reads.py` (section 12).

S6: `test_header_gate_reads_names_through_the_text_reader`, `test_lifecycle_sample_types_are_text`. S7 (CLI): the CLI's golden runs unchanged, plus `test_read_source_csv_bytes_unchanged` on the demo input and an all-null column.

## 12. Choke point

Rule: run code reads CSV bytes only through `io.csv_text`.

By construction: `pyarrow.csv` calls are file-access sinks. Outside the adapter modules each needs a reviewed registry entry, so a second Arrow CSV call site cannot appear without one. Guard: `tests/sentry/test_file_access_boundary.py`. Mutation: call `pyarrow.csv.read_csv` from `profile/_lazy_csv.py`; expected "not allowed by an adapter, a capability module or the registry".

The pandas side: from S5 a new guard, `tests/sentry/source_read/test_csv_run_reads.py`, walks the syntax tree of `src/` and fails when a module outside a shrink-only list names `read_csv_source`, `read_csv_bytes` or `_read_csv_rows`. The list at S5 is the setup-time and public callers of section 4.1 that rows 12 to 14 own, by exact path. Shapes covered: a call, an attribute access, `from ... import`, an alias. Mutation: import `read_csv_source` in `execution/pipeline/_lifecycle_inputs.py` after S6; the guard names the module.

Promise 1 in S1: AT19.

Type inference: the adapter's one `read_csv` site is a counted baseline entry (default 14). What keeps it honest is not the count but AT1 and the reader's schema assertion: a piece with a non-`string` field fails the read.

## 13. Placement

| New file | Directory | CODEMAP row | Beside |
|---|---|---|---|
| `src/decoy_engine/io/source_refusals.py` (S0) | `src/decoy_engine/io/` (5 modules, limit 25) | package table, "Bounded source readers" | `io/bounded_reader.py` |
| `src/decoy_engine/io/csv_text.py` (S1) | the same | the same. "Where Things Go" has no row for `io/`: S1 adds one, "Bounded source readers (bytes to Arrow batches): `src/decoy_engine/io/`, `<format>_<concern>.py`, tests in `tests/unit/io/`, sentries: the file-access registry". This is a map change | `io/bounded_reader.py` |
| `src/decoy_engine/io/csv_batches.py` (S1) | the same | the same | `io/csv_text.py` |
| `tests/unit/io/test_csv_text.py`, `test_csv_text_{refusals,boundaries,codecs}.py`, `_csv_text_support.py` | `tests/unit/io/` | "Unit tests": mirrors `src/` | `tests/unit/io/test_csv_framer.py` |
| `tests/parity/csv_text/` (`__init__.py`, `_corpus.py`, `_generate.py`, `test_reader_parity.py`) | `tests/parity/` | "Parity notes" and the unit-test row's named exception for `tests/parity/` | `tests/parity/SEMANTIC_DIFFERENCES.md` |
| `tests/sentry/source_read/test_csv_run_reads.py` (S5) | `tests/sentry/source_read/` | "Source readers": sentries | `tests/sentry/source_read/test_boundary.py` |
| `changelog.d/io-arrow-csv-s1.md` | `changelog.d/` | `changelog.d/README.md` | other fragments |

Changed files in S1: `io/csv_framer.py` (one keyword), `fileaccess/adapters/arrow.py` (461 lines, 512 after), `fileaccess/adapters/serial.py` (73, 165), the reasons config part and its generated fixtures and reference (one code), `tests/sentry/test_csv_scan_single_copy.py`, `tests/sentry/baselines/runtime-inference.json` (one entry). No adapter module is added, so `file_access_modules.toml` does not change.

Consumer pairing: `csv_text` has no production caller in S1. S2 is its first. The row does not close before S5.

## 14. Size

| Slice | File | Before | After |
|---|---|---|---|
| S0 | `src/decoy_engine/io/source_refusals.py` | 0 | about 20 |
| S0 | `profile/_csv_reader.py` | 595 | about 592 |
| S0 | three importers, four pins | - | one line each |
| S1 | `src/decoy_engine/io/csv_text.py` | 0 | 568 |
| S1 | `src/decoy_engine/io/csv_batches.py` | 0 | 55 |
| S1 | `io/csv_framer.py` (the `delimiter` keyword) | - | about 6 changed |
| S1 | `fileaccess/adapters/arrow.py` | 461 | 512 |
| S1 | `fileaccess/adapters/serial.py` | 73 | 165 |
| S1 | reasons: one code, fixtures and reference regenerated | - | about 10 hand-written |
| S1 | `tests/unit/io/test_csv_text*.py` and its support file | 0 | about 1,310 |
| S1 | `tests/parity/csv_text/` | 0 | about 690 |
| S1 | sentry list, baseline entries and ratchet tests | - | about 80 |
| S1 | docs and changelog | - | about 20 |

S1 was planned at about 1,950 hand-written lines and built at about 2,900; the excess is tests. The prototype of the reader core is 272 lines without docstrings, refusal texts or the adapter split. Names added: `ExactBatches`, `CsvTextRead`, `read_csv_text`, `read_csv_names`, `csv_codec`, `DEFAULT_BLOCK_BYTES`, `MAX_COLUMNS`, four adapter functions, one reason code. No root export, no `io/__init__.py` export, no size-census entry. A build past about 2,200 lines stops and explains; this one did and was accepted as one slice.

S2 to S6 are about 40 to 120 lines of source each plus their tests. S5 deletes about 60 lines. S7 is about 30 lines in the CLI.

## 15. Performance

Workload: one 181 MB CSV, 2,000,000 rows, 8 text columns, one quoted column, one column with null spellings; the same file gzipped (41 MB). One machine, best of three runs. These are probe numbers for a decision, not a benchmark claim.

| Read | Today | Prototype of section 7 |
|---|---|---|
| Facts pass (rows and nulls), plain | 3.7 s | 1.2 to 1.4 s |
| Whole table, plain | 3.7 to 4.0 s | 1.3 to 1.4 s |
| Facts pass, gzip | 3.9 s | 1.7 s |
| Whole table, gzip | 3.9 to 4.0 s | 1.8 s |
| Header read (`preflight`) | 1.8 ms | 1.3 ms |
| Parses per block; retries | - | 1; 0 of 52 |
| Peak RSS, whole table (process baseline 171 MB, table 225 MB) | 472 MB | 456 to 457 MB |

Where the prototype's time goes (profile, plain file, 1.3 s): the library parse 0.5 s; the byte scan 0.5 s, of which the whitespace-line search is 0.3 s and the UTF-8 check under 0.1 s; finding the cut 0.15 s. The scan and the cut are the reader's own cost over a bare library parse. The whitespace-line search is needed only for one-column files; the build may skip it for wider files once the width is known, and must then show AT15 still fails under its mutation.

Expectations, each measured in the slice that could move it, on this workload with the script committed under `tests/perf/`:

- S2 and S3: the facts pass and the whole read are faster than on the parent commit. Not a gate; a slower result stops the slice.
- S3 to S5: peak RSS of a whole-table run does not rise by more than 15 percent over the parent commit; streamed peak RSS stays within the bound of section 6.
- A headerless file stops being read twice by Python code (the stdlib width scan goes with each site). Not measured yet.
- Correctness guard for every number: the byte tests of section 11 on the same head.

Slow shapes, measured at 1 MiB blocks against 129 MB/s for the same rows without the shape. They are correct and bounded; they are listed so that nobody is surprised:

| Shape | Speed | Why |
|---|---|---|
| Short records with a stray quote and a many-line cell | 7.7 MB/s | four failed proposals, each a full parse, then the framer, on every read |
| Records of 0.4 `B` made of doubled quotes | 3.8 MB/s | the proposal search steps from quote to quote in Python |
| 4,096 columns | 4.3 MB/s at 1 MiB blocks, 14.5 MB/s at the default 16 MiB | a per-column cost inside the library for every piece |

## 16. Recurring-defect classes touched

- Class 3, no exception context: every refusal is raised after the library call has returned or after the `except` block closes. AT13, AT16.
- Class 5, normalized guard scanners: the S5 guard lists its covered spellings (section 12).
- Class 6, no reaching into private modules: `source_refusal` moves to the lower package (S0) instead of being imported upward; `is_decoder_failure` is passed down as an argument.
- Class 8, one input, one trust class: file names and header names are user-chosen. The codec table lower-cases a suffix and nothing else. Header names are never put in a refusal, and never reach a library option.
- Class 9, mutations on the final head: each mutation of section 11 is rerun on the slice's last commit.
- Class 10, allowlisted helpers. This is growth of a closed list and is stated as such. `PASS_THROUGH_CALLERS` in S1: `guarded_with_parser_errors` gains `fileaccess/adapters/arrow.py` and `fileaccess/adapters/serial.py`; `decoder_passthrough` gains `fileaccess/adapters/serial.py` and `io/csv_text.py`. The predicate is keyword-only on both adapter functions, so the scan sees every caller that passes it. Three keys are added so the set stays closed over the new doors: `read_csv_text_piece`, `decoded_stream` and `read_piece`, each allowed in its adapter and in `io/csv_text.py` only. The module that must replace what passes through is `io/csv_text.py` for parser classes (AT13, AT18) and the profile binding for decoder failures (AT16). `HELPER_SINKS` keeps one identity for `source_refusal`; S0 changes its file, not its count.
- Class 11, no raised caps. Two counted lists grow by one reviewed entry each and no cap is raised: the inference baseline (87 to 88, default 14) and the reason registry (one code). The file-access registry does not grow (run). If the review rejects the inference entry, the alternative is recorded in default 14. The ratchet needs an `approved_growth` row in `scripts/dev/sentry_registry.toml` for a re-homed or new baseline key.
- Classes 1, 2, 4 and 7 do not apply: no value validated by pattern, no persisted model, no versioned format, no CI change.

## 17. Defaults taken

Technical choices; each can be reversed in code review.

1. The reader core is in `io/`; the dialect binding is in `profile/_lazy_csv.py`.
2. `use_threads=False`: the row number in a refusal needs it, and a piece is parsed in one step anyway.
3. UTF-8 only, BOM dropped, `"` quoting, no escape character: today's fixed dialect.
4. Null spellings stay the 19 of `PANDAS_DEFAULT_NA_VALUES`, for quoted and unquoted cells, on every column of a run read.
5. The codec set and suffix table are today's. gzip, bzip2, xz, zip and tar use the standard-library decoders that are under today's reader. zstd no longer needs an optional package.
6. Batches are exact in size, so chunk boundaries and the row groups written from them do not move.
7. The moved reads keep the facts pass before the batch read where a route has one.
8. A whole-table read returns the table as 65,536-row batches, as today.
9. Every refusal but one reuses a registered code. Arrow text is never shown.
10. `read_csv_source` and the pandas reader stay for their remaining callers and for the public API.
11. Exact-text ("lexeme") columns are not in the reader yet. Row 14 adds them when profile moves.
12. At the two `from_pandas` sites (S6, S7) the Arrow type of an all-null column changes from `null` to `string` only if no published byte and no estimate changes. If one does, the slice keeps today's type at that call site by name and leaves the change to row 5.
13. Column limit: 4,096, a documented limit (section 6), with a new reason code `source_file.column_limit` added in S1. The alternative with no new code is to raise it under `source_file.column_count_mismatch`; the new code was taken because the cause is a limit of the reader, not a mismatch in the file.
14. Each piece is parsed with the one-shot `pyarrow.csv.read_csv`, which costs one entry in the inference baseline (the scan counts every pyarrow `read_csv`). The alternative is `open_csv(...).read_all()` on the same bytes, which adds no entry and gave the same verdict table. It was not taken: with it, processes that had only read files successfully ended with an abort at interpreter exit in 8 of 146 runs under CPU load; with `read_csv`, 0 of 630 over 13 cases. The cause was not found (section 19). The entry lands in the same commit as the site.
15. One-column whitespace line: refused by a check on physical lines, which also refuses such a line inside a quoted multi-line cell of a one-column file. The exact alternative (track quote state per line in Python) costs a per-line loop on every one-column file.
16. The record limit is stated as: at most `block_bytes` always read; more than three times that always refused. The public limit is 16 MiB.
17. The lone-CR, NUL and whitespace-line refusals apply to every file, with and without a header. The old reader applies the first two the same way.
18. The header pass opens the file a second time. A one-shot stream is not served.
19. The exact cut reuses `io/csv_framer.py` and adds a `delimiter` keyword to `iter_csv_records` (default: comma, so existing callers are unchanged). The alternative, a second small state machine inside `csv_text`, would be a second copy of the framing rules.
20. The proposals are kept in front of the exact cut although the exact cut alone would be correct: the proposals cost one `count` and one `rfind` per read, the framer walks every record.
21. The Arrow adapter has a second function, `csv_text_columns`, which builds the positional names and convert options once per read; `read_csv_text_piece` takes its result in place of `names`, `null_values` and `include`.
22. A library parse error on a piece is `runtime.csv_malformed` with cause `parse_error`.
23. `ValueError` also for `block_bytes` under 4, `batch_rows` under 1, an unknown codec name and an empty projection. `read_csv_text` raises for wrong arguments at the call; a projected name missing from a file's header is known only once the header is read.
24. A header pass that has seen only blank lines at its largest prefix keeps reading; blank lines longer than a block are not a record over the limit.
25. The acceptance tests are four files, `tests/unit/io/test_csv_text.py` and `test_csv_text_{refusals,boundaries,codecs}.py`.
26. Two more pins move: the `pyarrow.csv` importer set of `tests/unit/profile/test_duplicate_header_readers.py` gains `fileaccess/adapters/arrow.py`, with a cell that records the renaming (R15), and the AT11 tests carry the `serial` mark.

## 18. Open decisions

Settled (owner decision, 2026-12-24):

- Every row with a wrong field count is refused.
- Header names follow the written rule of section 7.5.
- The record limit is fixed at 16 MiB.
- A lone CR, a NUL byte, a whitespace-only line in a one-column file and a delimiter outside the domain are refused.
- The new refusals ship in the release class chosen for contract changes of this kind.

No decision is open for S0 or S1. Defaults 13 and 15 are limits a product owner may want to move; each is one constant or one check.

## 19. Unverified

- The cause of the interpreter-exit aborts of default 14. Both variants were run through the same harness; `read_csv` showed none in 630 processes, which is evidence and not an explanation. A bare `open_csv` over a buffer, outside the prototype, also showed none in 180, so the trigger is not isolated. AT18 keeps a small version of the harness in the suite.
- The planned adapter shape hands the library `MemoryHandle.library_path()`, a `BytesIO`. With it the prototype gave the same verdict table on 14.0.2 and 24.0.0, the memory numbers of section 6, the speed numbers of section 15, 0 aborts of 180, and 7,000 generated files with no differing and no unexplained file. The 21,000-file run of section 5.3 used an Arrow buffer as the in-memory source.
- The prototype is one file of 272 lines; the adapter split of section 7.1 was run only as a shape through the sentries, not as the working reader.
- The memory statement is a measured ceiling over the shapes of section 6 with headroom, not a proof. A shape outside the test can exceed it.
- The import-layer test was not run (its tool is not in the probe environment). `io/csv_text.py` imports what `io/bounded_reader.py` already imports from `fileaccess`.
- The reason-code addition (fixtures, baselines, the generated reference, the compatibility contract's code list) was read, not run.
- S0's four pins were read, not run after a move. The refusal-text baseline key ends in a hash; whether the hash depends on the path is not known, so S0 regenerates the entry with the baseline's own tool and the diff must be one key.
- Byte parity end to end was run on the Python full-frame and chunked routes. Sequential, out-of-core and both native routes were not run (no companion in the probe environment). S3 to S5 own that proof.
- The exit codes and the reporting order of the new refusals on each route (section 10).
- The S7 effect of `string` for an all-null column in the CLI resident read.
- The lifecycle ingest term after S3.
- Peak RSS under the companion's allocator, and with several CSV sources open at once on the out-of-core route.
- The slow shapes of section 15 are measured, not tuned. Two obvious savings were not built or run: going straight to the exact cut for the rest of a file once it was needed, and replacing the quote-by-quote proposal search. Either is a change inside one function, with AT20, AT22 and PT2 as its guard.
- The `delimiter` keyword of the framer was run as a patched constant in the prototype, with tab, semicolon, pipe and space delimiters in the generated files; the keyword itself is not written.
- Whether the two library behaviors of section 3 are known upstream was not established.
- Windows: the decoders and the adapter over a Windows file handle were not run.

## 20. Open points

- A source that can be opened only once (a cloud object stream) needs the header pass and the data pass to share one stream. The change is local to `read_csv_text` (keep the header prefix as the start of the buffer). It is not built because no run read of this row has such a source; row 14 owns the cloud readers.
- `iter_csv_chunks` stays a second Arrow CSV call site, with an exact per-record cap. Its callers are not on the CLI run path. Moving it onto `csv_text` changes that cap and needs its consumer's agreement; it is recorded as follow-up.
- Declared quote, escape, encoding and null spellings: additive config keys, each one argument of `CsvTextRead`. No row yet.
- `pad_short_rows` appears in the current Arrow docs. When the locked pyarrow has it, padding short rows again is one option in the adapter and a refusal that becomes a success.
- Rows 4b, 13 and 14 start from `read_csv_text`: row 4b needs the whole-table read, row 13 the projection, row 14 the exact-text columns of default 11.
- `profile/_csv_guard.py` belongs to the old reader. No slice of this plan deletes it: it goes with `read_csv_source`, `read_csv_bytes` and the column-names check, which rows 12 to 14 own. The new reader applies the same two refusals in its byte scan (section 7.2) and imports nothing from it.
- `working-rules.md` sections 3 and 4 apply at merge: the row status and the shipped-log entry in the CLI roadmap.

## 21. Test depth for S0 and S1

```text
Test scope (S0)
Tiers:        T0, T1
Named tests:  tests/sentry/test_reason_registry.py, tests/unit/profile/test_reason_registry_config_explicit_e2.py,
              tests/unit/profile (the refusal text tests), tests/unit/execution (the composite strategy)
Guards:       tests/sentry/layout/test_import_layers.py, tests/sentry/test_module_size.py,
              tests/sentry/test_package_map_paths.py, the config-refusal-text baseline
Mutations:    the one of section 11

Test scope (S1)
Tiers:        T0, T1
Named tests:  tests/unit/io/test_csv_text*.py (AT1 to AT19), on the locked pyarrow and on pyarrow 14.0.2
              tests/parity/csv_text/test_reader_parity.py (PT1, PT2)
Selection:    scripts/dev/gates.sh --keep-going tests/unit/io tests/parity/csv_text
              tests/unit/profile tests/fileaccess tests/unit/reasons
Guards:       tests/sentry/test_file_access_boundary.py, tests/sentry/test_csv_scan_single_copy.py,
              tests/sentry/layout/test_no_runtime_inference.py, tests/sentry/layout/test_no_pandas_import.py,
              tests/sentry/layout/test_import_layers.py, tests/sentry/layout/test_package_fanout.py,
              tests/sentry/test_module_size.py, tests/sentry/test_package_map_paths.py,
              tests/sentry/test_reason_registry.py
Triggers:     a new reason code (the registry and its release fixtures)
Full suite:   not at slice
Budget:       PT2 at 21,000 files took about four minutes in the probe, most of it in the old reader.
              T1 runs 3,000 files; the full 21,000 run under a slow marker and at the gate
Mutations:    the nineteen of the AT table and the two of the PT table, on the final head
14.0.2 run:   a second virtual environment with pyarrow==14.0.2; the acceptance file must pass there.
              The reader uses no API newer than 14.0.2, but the engine does not import below 16.0.0
              today (safe_output/_file_metadata.py), so the run needs stand-ins for the missing type
              predicates, and the declared floor needs its own fix
              If the CI matrix has no such job, the run is done by hand and its output is attached
Full parity:  the 21,000-file run is a hand run at the gate (`pytest -m slow tests/parity/csv_text`);
              no CI lane runs it
```

S2 to S5 are route changes: each runs its named byte test, the affected route's package tests, and the full suite at the gate (trigger: a change to what every route reads).
