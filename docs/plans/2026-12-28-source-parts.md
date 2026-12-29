Status: plan
Tracks: SRC-PREFIX

# SRC-PREFIX: a folder of Parquet part files read as one table

Date: 2026-12-28. Engine only here; the option itself and its evidence follow in E2 and E3.

Rules consulted: established methodology, module size, library code does not know its callers, `docs/compatibility-contract.md`.

Source patterns: pyarrow dataset discovery (`ignore_prefixes`), Spark file index and `pathGlobFilter`, DuckDB multiple files (no match is an error).

## 1. Guarantee

1. The table is the rows of every part, in part order, and nothing else. No part is skipped without a refusal or a message.
2. It equals one Parquet file that holds the same rows in the same order with the same schema, in every batch size.
3. Every part agrees on the schema before any row is read.
4. One set of files is seen. A part added, removed, replaced or renamed after the first read of facts is `runtime.lazy_source_changed`. A rewrite in place that keeps inode, size and modification time is not seen.
5. Memory is bounded by the largest row group and the batch size, not by the number of parts. One part is open at a time per read stream.

## 2. What is a part

Direct children of the folder. The first matching row decides.

| Child | Rule |
|---|---|
| `_delta_log`, `.hoodie`, `_temporary` | `source_file.parts_not_plain` |
| Any other name that starts with `.` or `_` | Ignored |
| A folder | `source_file.parts_has_subfolder` |
| A link that matches the pattern, or a matching name that is not a regular file | `source_file.parts_not_regular` |
| A matching file | A part |
| Any other file | Not a part; counted |

The pattern matches the whole file name, case-sensitive: `*` is any run of characters and `?` is one. No match is `parts_no_parts`; more than 10,000 parts is `parts_too_many`; a path that is not a folder is `parts_not_folder`. A part that does not open as Parquet, or a part name that is not UTF-8, is `parts_unreadable`. The folder is opened through the file-access policy and each part by name under it.

## 3. Order

File names compared by their UTF-8 bytes, so `part-10` comes before `part-2`. The order of the file system is never used.

## 4. Schema rule

Every footer is compared with the first part's. Refused as `parts_schema_mismatch`: column names, case, count or order; type; nullability; dictionary against plain; a column of the Arrow type null in one part only; the `pandas` metadata block (column types, index columns, presence). Accepted: all-null values, zero rows, key-value and field metadata (the first part's is used), and the size of a `pandas` `RangeIndex`, which the set states as its total row count.

Facts are sums over parts for rows, null counts and row groups, and the maximum for row-group rows and bytes. A null count unknown in one part is unknown for the set.

## 5. Pin

The pin is the ordered (name, device, inode, size, modified time) of every part, as listed. It is taken at the first read of facts and never replaced by the same object. Every later facts call and the end of every stream and `to_table` list the folder again and compare. The set form lives in `profile/_lazy_identity.py`.

`_agree.py` and the streaming code take an ordered list of (name, size, identity) and a function that opens a name; they do not import the folder listing, so another store can supply the list.

## 6. Slices

| Slice | Holds |
|---|---|
| E1 | `profile/parts/` (listing, agreement, reader), the set pin, reason codes. Not reachable from a config |
| E2 | The `parts` config key, the two builders, one shared pin from profile to run, scan integrity, starter target, subset refusal, sentry, route parity, docs |
| E3 | The part list in the evidence record, digests from the reader, contract text |

## 7. Decisions

- `path` names the folder and `parts` matches file names (decided 2026-12-28).
- A column of the Arrow type null in one part is refused (decided 2026-12-28).
- Partition folders are refused (decided 2026-12-28).
- Local folders only; object stores come later (decided 2026-12-28).
- The schema is strict: nothing is cast or filled.
