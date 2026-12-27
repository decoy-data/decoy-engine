Status: plan

# OWN-VALUE-FOLD: a masked value is never the source value in another spelling of its letters

Date: 2026-12-27. Base: engine `origin/main` `7c9ea28e`.

Roadmap row: OWN-VALUE-FOLD, release 0.1.1 (engine only).

Rules consulted: engine repository rules (established methodology, validation never mutates, library code does not know its callers, module size), `docs/compatibility-contract.md` (3.3, 4.7, 5), `docs/strategies.md` (the own-value rule), `docs/determinism.md`.

Anchors: a path with no prefix is under `src/decoy_engine/`. A number is from a run on the base, or on the base with section 4 built, unless it is marked "not measured".

Risk: R2 (changes masked values of a keyed strategy). Rollback is a revert: nothing is persisted. No seed protocol, key, vault, plan, schema or kernel ABI change.

Design in one paragraph: two functions in one module decide what "the row's own value" means, `canonical_key` and `own_value_rows` in `internal/own_value.py`. Every value-keyed draw from a set goes through them. Both compare text after one shared fold, `fold_text`. No draw, route, handler or kernel changes: a first pick that is the source after folding takes the second keyed pick that the rule already defines.

## 1. The guarantee

For each site marked "folds" in section 3, in a run that ends with success:

1. No output equals its row's source text after `fold_text` (section 2).
2. In `reuse` mode and in every composite member drawn from a pool, a row whose first pick differs from its source after folding keeps that pick, byte for byte.
3. In `unique` and `match_source_cardinality`, every distinct source still gets its own pool value. A changed claim can move another value, as the documented rule says.
4. The result is a function of the key, the namespace and the source value (for the two set modes, of the set of source values). It does not depend on row order, chunking or route.
5. When folding leaves no allowed value, the run stops before any output with an existing code (section 5). Nothing falls back to the source.
6. Numbers, dates and integer ranges compare as before. Post-run check verdicts do not change (section 7).

## 2. The comparison

`fold_text(x)`: remove outer spaces and make inner runs one space; canonical caseless form, `NFD`, `str.casefold`, `NFC`; then `ı` becomes `i`, and `i` followed by U+0307 becomes `i`. It is used only to compare and is never written.

| Case | Result | Why |
|---|---|---|
| `RIVERA`, `rivera`, `Rivera` | same | default case folding |
| `STRAUSS`, `Strauß` | same | full folding maps `ß` to `ss` |
| final and medial sigma | same | default folding |
| `KILIÇ`, `Kılıç`; `İBRAHİM`, `İbrahim` | same | the last step. With `casefold` alone, 106 of 1,461 `tr_TR` names differ from their own `str.upper` form and 614 from their Turkish capitals; with the step, 0 |
| composed and decomposed accent | same | canonical equivalence; the draw key already treats them as one value |
| `"RIVERA   "`, two inner spaces | same | the place fold in the engine does this |
| `José`, `Jose` | different | accents are letters |
| `O'Neill`, `ONeill`; `Smith-Jones`, `Smith Jones` | different | punctuation is kept |

`fold_text` exists as `generation/composite/_locality.py::fold_text` (space and `casefold`, used for cities and states). It moves to `internal/own_value.py`, gains the normalization and the `i` step, and `_locality.py` imports it. Its home is `internal/cell_text.py`, below both `internal/own_value.py` and the candidate keys of `internal/cell_codes.py`, which add the folded key. One function, one home, no new module.

The form is the canonical caseless match of the Unicode Standard 17.0, section 3.13.5, definition D145: `NFD(toCasefold(NFD(X)))`, here composed with `NFC`, which compares the same. `NFD` before the fold matters for U+0345 and the letters that decompose to it. `NFC` and `NFD` come from the pinned `unicodedata2`; `casefold` follows the interpreter, and the one supported minor (3.12) fixes its data at Unicode 15.0. The `i` step joins the default and the Turkic (status T) mappings of `CaseFolding.txt`. It can also join two words that a Turkic reader keeps apart (3 pairs in the `tr_TR` sample). Joining too much only means one more redraw.

Checked over every code point in three positions: `fold_text(m(x)) == fold_text(x)` for `str.upper`, `str.lower` and `str.title`, and folding twice changes nothing.

`canonical_key` returns the number when the text reads as one, else `fold_text(text)`. `own_value_rows` keeps its two rules and adds a third: two cells with the same text key are the same value.

## 3. Every site

| Site | Code | Decision | Reason |
|---|---|---|---|
| pooled `faker`, `reuse` | `generation/pool/_own_value.py::keyed_slots` | folds | the shared comparison |
| `unique`, `match_source_cardinality`, `scale_source_cardinality` | `generation/pool/_modes/_value_keyed_modes.py` | folds | same call |
| `random_choice` | `keyed_slots` over the element set | folds | one rule for every spelling, so `[M, F]` over `m` and `f` refuses as over `M` and `F` |
| `random_int_range` | `IntRange` | no change | integers have no case |
| `uuid` | no set to draw from | no change | outside the own-value rule |
| `nested` children with `faker` | the pooled draw | folds | same |
| composite members: first and last name, provider name, street, practice address, every `composite_custom` slot | `generation/composite/_frames.py::member_slots` | folds | calls `keyed_slots` |
| composite city, state | `_locality.py` | already folds | same function after the move |
| composite zip | `_locality.py::_zip_rows` | no change | digits |
| composite `email`, `npi` | built from the delivered members | no change | outside the rule, as documented |
| foreign key child, `from_parent` | the parent's map | follows the parent | never draws |
| `remap` orphans | the parent's `faker` draw | folds | same call |
| native kernel, chunked entries, out of core | `execution/native/draw/_faker_array.py`, `execution/out_of_core/_faker_native.py` | folds | they draw through `keyed_slots`; the kernel only draws slot numbers |
| position-keyed `faker` (not reachable from a public config) | `execution/_strategies/_faker_positional.py` | no change | never compares a text with a source |
| `code_set` | `transforms/_codeset_index.py` | no change | case is part of a code; a user's list may hold codes that differ only by case |
| `categorical`, `shuffle` | their handlers | no change | re-emit source values by design; no own-value rule |
| `hash`, `tokenize`, `fpe`, `group_key` | their transforms | no change | identifiers; case is part of the value |
| `text_mask` spans, `joint_mask` | their transforms | no change | no own-value rule |
| `formula`, `truncate`, `redact`, `derived` | their handlers | no change | the user wrote the output |
| generated columns | `generation/` | no change | there is no source value |

No provider list is needed. For an identifier provider (`synthetic_*`), folding can only exclude one more fake.

## 4. The change

1. `internal/cell_text.py`: `fold_text`. `internal/cell_codes.py`: the candidate keys of a cell include its folded text. `internal/own_value.py`: `canonical_key` folds text; the text-key rule joins the pair rules inside `_validator_rows`, with a small memo of drawn texts. `validator_identical`, which `leak_check` imports, is not touched.
2. `generation/composite/_locality.py`: drops its copy and imports the shared one.
3. `generation/pool/_own_value.py`: for a text source and a set of text values, the excluded slots of a large set (more than 64 keys) come from the index the set already holds, not from a comparison with every slot. This is required: the set modes ask for the excluded slots of every distinct source, and the fold would otherwise be paid for each source and slot pair. The claim it rests on (two texts that the pair rules call equal have equal keys) held for all 2,237 equal pairs among 303,185 built from awkward parts. If it failed, the final check on the delivered column would refuse the run.

Fold and key live with the comparison, so the choke point is `internal/own_value.py`. No new file under `src`.

## 5. Small sets

| Set after folding | Source | Result | Code |
|---|---|---|---|
| three or more values | any | delivered, never own | |
| two values | matches neither | delivered | |
| two values | matches one | refused | `own_value_forced_swap` |
| fewer than two values (`Ann`, `ANN`, `ann`) | any | refused | `own_value_no_alternative` |
| `unique` or `match`: more spellings of one name than other pool values | | refused | `uniqueness_impossible` |

These are the existing codes with their existing texts. Refusing is right for two values: the only other choice would tell the reader the source.

With as many sources as pool values (3, 4, 8, 30 and 70 values, 200 keys each), every run delivered one to one with no own value. Two spellings of one name over three values delivered; three spellings over three refused. Capacity is lost only through a refusal.

Uniqueness still counts exact delivered text: `Ali` and `ALI` in a pool are two values to hand out and one value to exclude.

## 6. Rows that change, routes and cost

**Rows.** The base and the change were compared draw by draw. Each source set held the pool's values as given, in capitals, in lower case and with trailing spaces, plus 500 names not in the pool.

| Draw | Rows | Rows that moved | Moved, first pick not own after folding |
|---|---|---|---|
| `reuse`, four providers, 12 keys | 167,772 | 130 | 0 |
| `unique`, 30% and 90% full, 6 keys | 22,866 | 486 | 444 |

So in `reuse` exactly the rows of guarantee 1 move. In `unique` a value also moves when a claim it depended on moves.

What depends on them:

- A foreign key child follows its parent in one run. Parent and child files masked by two different versions can disagree on a moved key: mask them again together.
- Two columns that share a namespace and a pool move together.
- Vault, `unmask`, plan hash and pool identity: not read or written by this code.
- `SEED_PROTOCOL_VERSION` does not change. The determinism promise holds within a version. This is an approved class C change (compatibility contract 4.7) with a `Breaking:` line.

**Routes.** One four-column job gives equal bytes on full frame, chunked with pandas, chunked with the dispatcher, and the native chunked entry with the compiled companion admitted. A second job with a relationship gives equal bytes on full frame, sequential and out of core.

**Cost.**

| Measure | Base | With the change |
|---|---|---|
| 1,000,000 rows, all distinct, pool of 10,000, CPU seconds | 7.4 to 8.4 | 8.2 to 8.5 |
| 1,000,000 rows, values repeated from the pool, CPU seconds | 2.9 to 3.8 | 3.4 to 4.1 |
| peak memory of the first | 662 MB | 663 MB |
| `unique`, 2,000 sources, pool of 10,000, CPU seconds | 84 | 0.05 |
| a 10,000-slot pool with its index | 2.74 MB | 3.25 MB |

The machine was shared, so times are rough. The index is charged to the pool budgets, so a pool within about 20% of a budget can refuse with the existing budget codes; the release note says so.

## 7. Post-run checks

`leak_check`, the leakage scan and the residual scan do not change. They answer another question: is the output cell the source cell, as written?

- They cover strategies whose right output is a change of case, for example a `formula` that upper-cases a column.
- For `faker` they judge a share of rows, so they are a net for a mask that did not run, not the per-row rule. The per-row rule is the last comparison in `keyed_slots`, on the real source and the delivered column.
- A foreign key child takes the value-set path, where a fake of another row can be a source value. Folding would widen that.

## 8. Slice

One slice. The key and the pair rule must agree, or small sets refuse.

| Part | Lines |
|---|---|
| source, three files | about 70 |
| tests | about 330 |
| docs: `strategies.md` (own-value rule, composites), `determinism.md`, a class C paragraph in the compatibility contract, one `changelog.d` fragment | about 60 |

Stop if: a `reuse` row moves whose first pick is not its source after folding; a route needs its own code; the kernel or a public signature changes; a post-run verdict changes; the all-distinct draw costs more than 5 CPU seconds extra per 1,000,000 rows.

### Acceptance tests

New file `tests/acceptance/no_own_value/test_folded.py`, native cases in `tests/native/no_own_value/`. Unless noted, they land first and red.

| Id | Promise | Mutation that must fail it |
|---|---|---|
| F1 | The table of section 2, cell by cell | plain `str.lower`; drop the `i` step; drop the normalization |
| F2 | Fold is stable under `upper`, `lower`, `title` and itself, every code point | `NFC` before `casefold` |
| F3 | Pool values in capitals, lower case and padded: no output equals its source after folding, in `reuse`, `unique`, `match` and `scale`, over many keys | fold only in `canonical_key`; fold only in `own_value_rows` |
| F4 | A row whose first pick is allowed keeps the scalar `derive_index` pick; a redrawn row equals the scalar oracle | always redraw; use another suffix |
| F5 | `random_choice`, a nested child, each composite member of section 3 | give `member_slots` its own exact comparison |
| F6 | The table of section 5, with codes, and no label in the message | return the first pick when two values are left |
| F7 | One job, equal output on every route of section 6, native admission recorded, a `remap` orphan included | compare exactly in `_faker_array.py` |
| F8 | The index lookup gives the slots the pair rules give, for random texts; a set with a non-text value takes the pair-rule path | use the index for a set that holds dates |
| F9 | Post-run checks: an upper-casing `formula` passes with enforcement on (green before and after) | call `own_value_rows` from `leak_check` |
| F10 | `code_set` and `categorical` give the bytes captured at the base commit (green before and after) | fold the code index |
| F11 | City and state exclusion unchanged by the move (existing locality tests), and one definition of `fold_text` | leave a second `fold_text` in `_locality.py` |

### Existing tests that change

| Test | Change |
|---|---|
| `tests/unit/internal/test_own_value.py`: the union, named cells, pandas and Arrow, text and NaN spelling, and canonical domain tests | expected values: `TX` and `tx` are one value; a text key is folded |
| `tests/unit/generation/pool/test_cache.py`, the index charge test | the expected byte count includes the folded keys |
| `tests/parity/test_faker_native_widen.py`, the fitting-pool budget test | its budget leaves room for the larger index: five construction floors, not four |
| `tests/acceptance/no_own_value/test_routes.py::test_n12_a_two_key_set_over_unrelated_sources_delivers` | its source `y` is no longer unrelated to `Y`; use another letter |

Any other test that fails is identified and explained before it is edited. A recorded value changes only where its row delivered its own value before, or where its claim moved in a set mode, shown row by row.

### Class table

| Class of case | Decided by | Guard |
|---|---|---|
| a new draw from a set | it calls `keyed_slots` | the existing choke-point tests, F5 |
| a second fold with other rules | one owner, `fold_text` | F11 |
| key and pair rule disagree | both use `canonical_key` | F3, F8 |
| a set too small after folding | existing refusals | F6 |
| a route that compares for itself | the shared draw | F7 |
| a check starts to fail a good run | checks not touched | F9 |

### Frozen contracts

| Surface | Effect |
|---|---|
| masked values (contract 4.7, class C) | the rows of section 6 move; dated paragraph with a fixed vector |
| derivation labels, `SEED_PROTOCOL_VERSION`, vault, companion ABI | none |
| public names, config schema, reason codes and texts | none |
| pool byte budgets | a larger index is charged |

## 9. Not in this row

Accents and punctuation; an own-value rule for `text_mask`, `joint_mask` or `code_set` in another case; any change of a delivered value's letter case.

## 10. Established solutions

| Source | What it gives |
|---|---|
| The Unicode Standard 17.0, section 3.13.5, D144 and D145 | default and canonical caseless matching |
| Unicode `CaseFolding.txt` | full folding (status C and F) and the Turkic mappings (status T) that the `i` step joins |
| Python `str.casefold` | the implementation of full folding |
| In repo: `_locality.py::fold_text` | the fold for places, reused |
| In repo: the own-value redraw (`OWN_SUFFIX`) | what happens after a match, unchanged |

## 11. Decisions

1. Ships in 0.1.1 as a class C change, with a `Breaking:` line that says to mask related tables again together.
2. A two-label `random_choice` over the same labels in another case refuses.
3. `code_set` keeps case as part of the code.
4. Outer and repeated spaces do not make a value another value.
5. The post-run checks stay on exact text.
