Status: record

# EXPR-ENGINE P1: mask `formula` draws use a keyed per-row seed

Accountable: maintainer. Author: planner. Date: 2026-12-03. Row: EXPR-ENGINE (group mask). Slice: P1, pulled into 1.0 by the maintainer (decided 2026-12-02). Risk: R2. Every mask `formula` that draws gets new output values, and the secret-admission classifier changes for those columns. Plan review: tech-lead review (up to 2 rounds), then independent review. Code check: independent review and tech-lead review.

Revision notes: rev 2 (2026-12-03): M1 adds the draw-site inventory doc and the out-of-core comments; M2 moves the family to `per_row_reseed`; M3 makes the classifier safe on a missing, non-str or unparseable formula; M4 scopes G1 to columns that are not nested children and adds `gauss` cases; L1 to L5 folded in. Rev 3: one evaluation per physical row on the drawing path (no `Series.apply`), a 32-byte mask root required for a drawing formula, Python scalars on the drawing path (AT-17), a hand-derived protocol pin, `MaskFormulaProvider.partitioned_draw`, a parseable indirect draw in AT-8, `DeriveContext` exported from `decoy_engine.determinism`, and the V2-LOG notes.

Anchors are in this repository (decoy-engine) at `origin/main` `542af47ba`, after P2 (#932, `677f576a2`) merged.

Rules consulted: dev-rules `README.md`, `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md` (PLAN: guarantee, size, established solutions, choke point, placement), `profiles/local-operations.md` (pre-merge done-state), `testing.md` (test depth T0 to T4), `api-and-compatibility.md` (a breaking output change), `cross-cutting-concerns.md` (one "does this formula draw" rule with two sites), `security.md` (keyed material, no custom crypto). Vault `TEST-RUNBOOK.md` for where tests run.

Inputs: vault `10_Projects/decoy/EXPR-ENGINE-advisor.md` (section 2 Q1, section 3 first finding, section 4 slice P1), vault `10_Projects/decoy/EXPR-ENGINE-research.md` ("formula (mask)"), the P2 diff, `determinism/_derive.py`, `execution/_positional_keys.py`, the `windowed_date` handler and kernel (the closest keyed per-row strategy), `secret_providers/_requirements.py`, and `docs/compatibility-contract.md` sections 3.3 and 4.7.

## 1. Frame

### 1.1 What happens today

`FormulaStrategy.apply` (`transforms/formula.py:92-94`) builds ONE `random.Random` per column, seeded with `int(sha256(f"{column}|{formula}")[:16], 16)`. It binds `randint`, `choice`, `random` and `gauss` to that Random through `make_mask_globals` (`expressions/_safe_eval.py:107`). Rows use up the stream in order through `column.apply`.

This has three results:

1. The draws do not depend on the mask key or the job. Someone with the config and the masked output can replay every draw and undo a noise formula such as `value + randint(-5, 5)`.
2. Row `r`'s draw depends on how many draws the earlier rows used. A null row draws nothing, so when a row becomes null every later row shifts. A row whose formula takes a branch with no draw call shifts later rows the same way.
3. The stream cannot be split, so `formula` cannot join the chunked lane with its current output. F1 needs that.

The draw-site record agrees (`execution/native/_draw_sites_mask.py:379-402`: `entropy_root="none"`, `identity="column"`, `partitionable=False`), and so does the capability row (`execution/native/_capabilities.py:329`: "self-seeded (no key)").

### 1.2 Maintainer decision

Advisor Q1 (2026-12-02): seed each row from the mask key, the namespace `formula/<column>` and the global row number. The byte change is accepted. The maintainer approved P1 for 1.0 on 2026-12-02. The advisor's three acceptance tests are AT-1 to AT-3 below.

### 1.3 V1 bar

The V1 bar does not make this a blocker (advisor section 3). It is in 1.0 because the owner chose it. Every other strategy that draws is already keyed, and a user will assume formula noise is secret.

## 2. Guarantee and non-goals

After P1, a mask `formula` column whose formula names a draw function (`randint`, `choice`, `random`, `gauss`) has these guarantees:

- G1. For a column that is not a nested child, row `r`'s draws depend only on the mask key, the column's draw identity, `r` and the formula. They do not depend on other rows, nulls, the `when:` selection, chunking or the order columns run in. A nested child formula keys on its JSON leaf position, which depends on the leaves of earlier rows and on which outer rows a `when:` gate selects (Q7).
- G2. Two different mask keys give different draws. One key gives the same draws on every run and every route.
- G3. A drawing formula is keyed work. A job that has one needs an admitted mask secret, the same as `date_shift` or `windowed_date`. There is no `job_seed` fallback.
- G4. A formula that names no draw function does not change. It gives the same bytes, reads no key and needs no secret.

Non-goals (these belong to other slices):

- Letting `formula` run on the chunked or out-of-core lane (F1, which needs a declared `output_type`).
- Seeding for generate `formula` (F2 shares the helper later).
- Arrow batches, a declared output type, grammar work (F1, C1 to C3).
- Mask formula `references`, `i` or `index` (advisor Q9 said no).

## 3. Behavior and failure modes

### 3.1 Behavior

For each non-null cell at global row number `r`, P1 does the steps below. `r` is the full-table row number. Under a `when:` gate it is the row's full-table position, from `row_positions`.

```
identity  = context_draw_identity(ctx, column, strategy="formula")   # see Q2
namespace = "formula/" + identity
digest_r  = DeriveContext.for_column(mask_key, namespace).derive_source(namespace, r.to_bytes(8, "big"))
rng.seed(int.from_bytes(digest_r, "big"))       # one Random, reseeded per row
value_r   = safe_eval(formula, make_mask_globals(rng), {"value": cell}, previously_parsed=tree.body)
```

- The HKDF key is built once per column (`DeriveContext.for_column`). Each row then costs one HMAC finish, using `derive_sources`, the same batching `date_shift` uses at `_date_shift.py:314`.
- Null cells pass through and derive nothing, as today. Each row seeds itself, so a null row does not move any other row.
- When one row makes several draws, they come from that row's stream in evaluation order, as today.
- The reseed runs before every non-null row, whether or not that row's branch calls a draw function. A branch choice in row `r` cannot change row `r + 1`.
- A formula that names no draw function skips all of this: no key read, no derive, no reseed (G4).

### 3.2 Failure modes and guards

| ID | Failure | Guard |
|---|---|---|
| F1 | A drawing formula runs with no secret (unkeyed plan, `mask_key == job_seed`) | The classifier marks the column keyed (section 4.3), so admission refuses with `keyed_strategy_requires_secret` before any read. AT-6. |
| F2 | A direct caller of `FormulaStrategy.apply` or of the handler passes no key, or the 8-byte public `job_seed` (a default `StrategyContext` puts `job_seed` in `mask_key`, and `DeriveContext.for_column` accepts 8 bytes) | For a drawing formula, `apply` refuses any `draw_key` that is not exactly 32 bytes (the mask root length, `MIN_SECRET_BYTES` in `keyprovider.py`) with `KeyedStrategyRequiresSecret`, an existing code, so no new reason. AT-7. |
| F10 | `Series.apply` on a pandas categorical runs the function once per category, so rows that share a category share one draw | The drawing path iterates the actual cells by position (4.2 item 2), never `Series.apply` or `map`. AT-16. |
| F3 | The classifier and the handler disagree on "draws" (the classifier says unkeyed and the handler draws) | Both use one predicate, `formula_draws(tree)`. AT-8 puts every draw name through both. |
| F4 | A nested child formula keys every nested column on the synthetic `_nested_leaves` name | The identity uses `draw_column(ctx, column)`, the outer column. AT-10. |
| F5 | One column name in two tables gets the same noise, so subtracting the two outputs gives the difference of the real values | The identity binds the table (Q2). AT-11. |
| F6 | A row number outside `uint64` | `row_positions` already raises `chunked_row_offset_out_of_domain`. P2 calls it at `_formula.py:51`. No new check. |
| F7 | Key bytes stay in a traceback frame | Follow the `del seed` pattern of `_draw_offsets` and `derive`. The secret-material census rows change with the code (section 4.5). |
| F8 | Error text leaks the cell | No change from P2: `failure_text` with a fixed reason word. AT-12 runs P2's leak test again on a drawing formula. |
| F9 | An unparseable formula is classified keyed, so the user sees "needs a secret" and not `mask.formula_invalid` | The classifier treats a missing or unparseable formula as one that does not draw. P2's compile check and the handler preflight refuse it first. AT-9. |

## 4. Design

### 4.1 Established solutions

Search run (2026-12-03): a web search for counter-based keyed random number generation, plus a code search of the engine for keyed per-row draws (`derive(`, `DeriveContext`, `row_positions`, `row_int`).

What the search found:

- Counter-based generators (Salmon, Moraes, Dror, Shaw, "Parallel random numbers: as easy as 1, 2, 3", SC'11, the Random123 library; Philox in NumPy, cuRAND and MKL). Output `n` is a keyed function of the counter `n`, so any record's draw is computed directly, with no dependence on earlier records. Keys or counters must be hashed first: simple stream keys 1, 2, ..., s correlate if used raw. Sources: [Counter-based RNG (Wikipedia)](https://en.wikipedia.org/wiki/Counter-based_random_number_generator), [Random123 paper (SC'11)](https://users.cs.utah.edu/~hari/teaching/bigdata/random123sc11.pdf), [NumPy Philox](https://numpy.org/devdocs/reference/random/bit_generators/philox.html).
- In this codebase the same pattern already exists as "keyed hash of (key, namespace, row number)". `windowed_date` uses `derive_index(seed, namespace, 2r + k)` (`transforms/windowed_date.py:256`). Generate `formula` reseeds one `random.Random` per row from an HMAC of the row number (`generators/_formula.py:206-209`, `GenDeriveContext.row_int`).

The design follows these. The counter is the global row number, and the keyed mixing function is the engine's HMAC-SHA256 under an HKDF-SHA256 key (RFC 5869), which also hashes the counter as the Random123 note advises. Python's Mersenne Twister then turns the 32-byte digest into `randint`, `choice` and `gauss` values. A Philox generator would also work, but its `integers` and `choice` differ from Python's `randint` and `choice` in meaning and range, so formulas would change behavior and not only values. No new primitive and no custom crypto (security.md).

What is reused:

- Key derivation: `DeriveContext.for_column` plus `derive_sources` (`determinism/_derive.py:171-257`), `SEED_PROTOCOL_VERSION` 7. This is the envelope every keyed mask strategy uses. `DeriveContext` is not exported from `determinism/__init__.py` today. P1 exports it there (add to the imports and `__all__`) and imports it as `from decoy_engine.determinism import DeriveContext` in `transforms/formula.py` and the provider. Moving the existing private import at `execution/_strategies/_date_shift.py:76` to the public name is allowed in the same slice and is a one-line change.
- Global row number: `row_positions(ctx.row_offset, n, ctx.gate_positions, ...)` (`execution/_positional_keys.py:23`). P2 already computes it in the handler for error text. P1 uses the same array for seeding.
- Draw identity: `context_draw_identity` (`_positional_keys.py`), which positional Faker and shuffle already use. It binds the table, uses the nested outer column, and fails closed when the table is not set.

### 4.2 Code changes

1. `expressions/_safe_eval.py`: add `MASK_DRAW_NAMES`, the four names `make_mask_globals` binds. Build the factory from this tuple so the two cannot drift. Add `formula_draws(tree: ast.Expression) -> bool`, true when any `ast.Name` in the tree is in `MASK_DRAW_NAMES`. Walk the same first-statement tree `parse_formula` returns, because only that statement runs. Export both from `expressions/__init__.py`.
2. `transforms/formula.py`:
   - `prepare` also returns `draws: bool` (or a small frozen result type, the builder chooses). `prepare` stays the one parse.
   - `apply` gets the keyword-only arguments `draw_key: bytes | None = None` and `namespace: str | None = None`. When `draws` is true: require both, and require `len(draw_key) == 32`; anything else (no key, the 8-byte `job_seed`, a short key) raises `KeyedStrategyRequiresSecret` before any row is read. Then call one named function, `row_seeds(draw_key, namespace, rows) -> Iterator[int]`, that builds one `DeriveContext`, runs `derive_sources` over the non-null rows' numbers and yields each digest as an int. `apply` reseeds one `random.Random` from it before each non-null row. On the drawing path `apply` evaluates once per physical row: it iterates the cells by position as Python scalars, the same values `Series.apply` passes today (`for i, cell in enumerate(column.tolist())`, or `column.astype(object)` read by position). It must not iterate `column.array` or `.to_numpy()`, which yield NumPy scalars: `str(value + randint(1, 1))` at `2**63 - 1` would wrap to a negative number. Nulls are checked with `pd.isna(cell)` and passed through as today. It builds the output list and returns a `Series` with the input index. It never calls `Series.apply` or `map` there, because on a categorical those run once per category. The non-drawing path keeps today's `column.apply` so its bytes do not move (AT-14). `MaskFormulaProvider` (item 6) calls the same `row_seeds`, so the engine and the reference share one per-row seed rule. `row_numbers` is now also the seeding source. Without it, positions `0..n-1` are used (direct callers and tests).
   - Delete the `sha256(column|formula)` seed and its comment block. Update the class docstring (the "QA-1 M21" paragraph).
3. `execution/_strategies/_formula.py`: read `ctx.mask_key` and build the namespace only when the prepared `draws` is true. Pass both, with the existing `numbers`. Update the module docstring, because "No determinism keying" stops being true.
4. `secret_providers/_requirements.py`: take `formula` out of `KNOWN_UNKEYED_STRATEGIES`. Add `CONDITIONALLY_KEYED_STRATEGIES = {"formula"}` and one helper, `formula_config_draws(config: object) -> bool`, used by `column_is_keyed` and by `_child_is_keyed`. It returns false unless `config` is a mapping whose `formula` is a `str` that `parse_formula` accepts and `formula_draws` marks as drawing. So a missing formula, a non-str value (`5`, `None`), a non-dict `strategy_config` and an unparseable text all count as not drawing, and admission never raises on them; P2's compile check and handler preflight refuse them. The column is keyed when `vault`, `deterministic`, or `formula_config_draws(provider_config)`; the nested child uses `child.strategy_config` as it comes. `test_classifier_equivalence.py:78` requires every strategy to be in a classifier set, so extend its check to the three sets and keep them disjoint.
5. `execution/native/_draw_sites_mask.py` `MASK_FORMULA_DRAW_SITE`: set `entropy_root="mask_key"`, `identity="row_index"`, `partitionable=True`, and write a new `seed_derivation`, `call_shape`, `null_draw_behavior`, `config_fingerprint_source` and `notes`. The family moves from `python_mt19937` to `per_row_reseed` ("one Random reseeded every row from a per-row key", `execution/native/_draw_site_types.py:27-28`), the family of `gen.formula_per_row`. The provider moves with it to the per-row-reseed group in `providers_mask.py`, and the family counts in `docs/native/draw-site-inventory.md` move (4.5).
6. `execution/native/protocol/providers_mask.py` `MaskFormulaProvider`: replace `formula_seed(column, formula)` with `row_seed(mask_key, identity, r)` and `rng(mask_key, identity, r)`, both built on the shared `row_seeds`. Because the site becomes `partitionable=True`, the provider must override `partitioned_draw(mask_key, identity, r)` (the base class raises `NotImplementedError`, `protocol/providers_base.py:129-137`). It returns `rng(mask_key, identity, r).random()`, the first draw of row `r`. The protocol test calls it at a nonzero global row (for example `r = 1_000_003`) with a literal key and identity and pins the literal value, and checks that it equals the first `random()` of row `r` in the engine. The goldens grade the engine against this reference.
7. `execution/native/_capabilities.py` `"formula"` row: use the `windowed_date` shape: not row-local, not order-sensitive, not global, needs global row identity, output type not static. Write new notes text. `is_keyed` follows from the draw site's `entropy_root`. Routes do not change, because `output_type_is_static=False` still declines native (`_plan.py:401`) and out-of-core (`out_of_core/_compat.py:115`). Update the out-of-core reason text and comments so they no longer say "order-dependent RNG channel": `out_of_core/_compat.py` comment near line 103 and reason at line 115, and `out_of_core/_mask_group_c.py:67`. The new reason is the output type alone. Line limits: `out_of_core/_compat.py` is at 600 lines, the 600-line aim, and has no size-census entry, so its edits must not add lines (shorter wording, net zero or fewer). `native/_capabilities.py` is at 581 and must stay at or below 600.

Design notes: no new module or abstraction. `CONDITIONALLY_KEYED_STRATEGIES` is a third entry in an existing registry and the only new structure. The fact "which names draw" lives in one place (`MASK_DRAW_NAMES`), and the scope factory and the predicate both read it.

### 4.3 Secret admission and the choke point

A drawing formula is keyed work. The config classifier (before any read) and the plan classifier both return `MASK_ROOT` for it, and `require_mask_key` then gives the handler the 32-byte mask root. A formula that does not draw stays unkeyed.

The rule "does this formula draw" has two sites: the classifier and the handler. Its choke point is `formula_draws`, which both call, and nothing else decides it. Guard: the sentry `test_handlers_that_read_mask_key_are_classified_keyed` (`tests/secret_providers/test_classifier_equivalence.py:216`) walks the handler modules' syntax trees for `mask_key`, and it will flag `_formula.py` once that file reads the key. Extend its allowed shapes with "conditionally keyed": keyed for a literal drawing config, unkeyed for a literal non-drawing one. The check uses the two literal configs, not the predicate. The mutation that must turn it red: drop `formula` from `CONDITIONALLY_KEYED_STRATEGIES`, so `column_is_keyed("formula", ..., {"formula": "randint(1, 2)"})` is false.

The strategy-docs sentry `test_keyed_sections_name_mask_key_not_job_seed` (`tests/sentry/defects/test_strategy_docs_agree.py:172`) walks only `ALWAYS_KEYED_STRATEGIES`. Extend it to `ALWAYS_KEYED_STRATEGIES | CONDITIONALLY_KEYED_STRATEGIES`, so the mask `formula` section cannot say draws come from `job_seed`.

### 4.4 Routes

| Route | Formula today | Row number P1 uses |
|---|---|---|
| full frame (`run_pipeline`) | runs | `row_offset` 0, plus gate positions |
| sequential / auto | runs on the whole table (not chunk-safe) | same |
| native chunked, chunked lane | declined (not in `CHUNK_SAFE_STRATEGIES` or `CHUNK_DGRN_STRATEGIES`) | not reached; F1 admits it |
| out-of-core | declined, falls back to sequential or full frame | same as full frame |
| physical shadow | deferred: `formula` is not in `ADMITTED_GLOBAL_STRATEGIES` (`execution/physical/_shadow_full_frame.py:119`), so the job runs on another route | not reached |
| sample / preview | head of rows | numbered within the sample, as for `windowed_date` |
| nested child | leaf batch, gate cleared | leaf position (Q7) |

The builder walks every route that can dispatch the formula handler (the `SCALAR_HANDLERS` dispatch and every writer of `row_offset=`), not a grep alone, and records the list in the PR. AT-5 runs the public ones.

### 4.5 Frozen surfaces touched

- Draw-site catalogue pin (`tests/native/test_draw_sites_catalogue_pinned.py:170`), provider golden (`tests/native/test_draw_site_providers_golden.py:183,283`) and determinism protocol test (`tests/native/test_determinism_protocol.py:245`): re-baselined in the same commit as the code and the compatibility entry. `docs/native/draw-site-inventory.md` moves too; `tests/native/test_c1b_i_metadata_inventory.py` pins it. Lines to change: 50 (partitionable count, 27 and 19 become 28 and 18), 52 (family counts: `python_mt19937` 7 becomes 6, `per_row_reseed` 2 becomes 3), 411 (the `mask.formula` entry moves from the `python_mt19937` section at 373 to the `per_row_reseed` section at 423 with the new derivation), 622 (drop `mask.formula` from the sites that refuse a partitioned request), 633-634 (registry counts), and 664 (table row: `per_row_reseed`, partitionable yes, `seed_protocol_v7` keyed). Add `mask.formula` to `tests/native/test_determinism_goldens.py` so the shipped engine is graded against the provider.
- Secret material census (`tests/sentry/secret_material_census.json:933,2012` and `tests/sentry/baselines/secret-material-census.json:313,676`): remove the two `seed_material` rows. Add rows for the key and digest locals in `apply` and in the provider, with the key-material class in place of "independent of every key by design".
- `SEED_PROTOCOL_VERSION` stays 7. The reason is the same as in the 2026-11-20 `windowed_date` entry: a bump changes the key of every column and vault.
- No new reason code, no config key, and no public signature change outside `FormulaStrategy.apply`, which is internal.

### 4.6 Compatibility contract

A dated pre-GA entry is needed. This is change class C in section 4.7 ("masked value change": a maintainer answer for each change, with its fixed vector). The maintainer answer is advisor Q1, approved 2026-12-02. Add this to section 3.3, after the `windowed_date` entry:

> **2026-12-03, mask formula draws are keyed (pre-GA break, EXPR-ENGINE P1).** A mask `formula` that names a draw function (`randint`, `choice`, `random` or `gauss`) now seeds each row from `derive(mask_key, "formula/" + identity, r.to_bytes(8, "big"))`, where `r` is the global row number and the identity names the table and column. Before, one `random.Random` per column was seeded from the column name and formula text and used in row order. The output of every drawing formula changes, with no shim and no flag, and such a job now needs a mask secret. A formula with no draw function does not change. A nested child formula keys on its JSON leaf position instead of the row number, so its draws move when earlier leaves change or a `when:` gate selects different outer rows. `SEED_PROTOCOL_VERSION` stays 7. The draw-site entry `mask.formula` moves to `entropy_root` `mask_key`, identity `row_index`, partitionable, and the catalogue pin and provider golden are re-baselined with it.

The builder changes the date to the merge date if it differs.

### 4.7 User docs

- `docs/strategies.md` mask "formula" (line 1222): replace "Deterministic by its expression" with two sentences. A formula with no draw function is a pure function of the cell. `randint`, `choice`, `random` and `gauss` are keyed by the mask secret, the table and column, and the row number, so a drawing formula needs a mask secret. Add one sentence that the noise is keyed by row position, not by the cell value: the same value in two rows gets different noise, and the same row number gets the same noise in two runs with the same secret. In the nested section, say that a nested child formula keys on the JSON leaf position, so its draws move when an earlier row's leaves change or when a `when:` gate selects different outer rows.
- `docs/determinism.md:97`: take the drawing case of `formula` out of "deterministic by construction", with the same text. Check the docs sentry `test_keyed_sections_name_mask_key_not_job_seed`.
- `changelog.d/expr-engine-p1-keyed-formula.md`: one breaking-change fragment.
- Advisor section 3 says that if P1 slipped, the 1.0 docs must say formula draws are not keyed. With P1 that note is not needed. Confirm that no doc still says "self-seeded".

### 4.8 Placement

| New file | Directory | Beside |
|---|---|---|
| `test_formula_keyed_seed.py` | `tests/unit/transforms/` | `test_formula_refusal.py`, `test_formula_unchanged_vectors.py` (P2) |
| `expr-engine-p1-keyed-formula.md` | `changelog.d/` | `expr-engine-p2-mask-formula-refuse.md` |

No new source file.

## 5. Acceptance tests (red first)

Fixed vectors are the gate. Every key in the tests is a literal 32-byte value. Every expected output is a literal computed once from the reference provider and written into the test, never computed again inside the test.

| AT | Test | Asserts |
|---|---|---|
| AT-1 | Different keys give different draws (advisor) | `value + randint(0, 10**6)` on 8 rows under key A and key B through `run_pipeline`: the outputs differ in at least 7 rows. |
| AT-2 | One key gives the same draws (advisor) | Two runs under key A are equal and equal the literal vector. Disturb the module `random` state between runs (keeps the M21 guard). |
| AT-3 | An earlier null does not move a row (advisor) | Rows `[1, 2, 3, 4, 5]` vs `[1, None, 3, None, 5]`: rows 0, 2 and 4 are equal in the two runs. Repeat with `value if value > 2 else randint(0, 9)`, so a branch that skips the draw does not move later rows. Repeat both with `round(gauss(0, 1), 6)` in place of `randint(0, 9)`, because `gauss` keeps a cached second value between calls and a per-row reseed must clear it. |
| AT-4 | Split equals whole | The handler on rows 0-4 with `row_offset=0` and on rows 5-9 with `row_offset=5` gives the same 10 values as one call on rows 0-9. Run it for `value + randint(0, 10**6)` and for `round(gauss(0, 1), 6)`. F1 depends on this. |
| AT-5 | Route parity | Full frame, sequential, auto and the out-of-core fallback give the same formula column for a 3-table job. Property-based (Hypothesis, fixed seed) over row count, null pattern and gate selection, with the failing examples pinned. |
| AT-6 | Admission | A config with a drawing formula and no secret is refused with `keyed_strategy_requires_secret`. `value.upper()` with no secret runs. The same through `secret_requirements_for_plan`, and for a nested child formula. |
| AT-7 | Direct call without a 32-byte key | `FormulaStrategy().apply` on `randint(1, 9)` raises `KeyedStrategyRequiresSecret` with no `draw_key`, with an 8-byte key and with a 31-byte key. The handler called with a default `StrategyContext` (no `mask_key`, so `mask_key == job_seed`, 8 bytes) raises the same and writes no output. `value.upper()` does not raise in any of these cases. |
| AT-8 | One predicate | For each name in `MASK_DRAW_NAMES`, and for a formula that names none: `formula_draws`, the config classifier and the plan classifier agree. The indirect draw `min([[1, 2], [3, 4]], key=choice)[0]` counts as drawing. |
| AT-9 | Missing, non-str or unparseable formula | With no secret, on a plain column and on a nested child (including a nested child whose `strategy_config` is not a dict): `value +` is refused with `mask.formula_invalid`; `formula: 5` and `formula: None` reach the P2 refusal (`mask.formula_missing` or `mask.formula_invalid`). None of them raises from admission or gets `keyed_strategy_requires_secret`. `[randint][0](1, 2)` does not parse, so it is in this test too: it is refused with `mask.formula_invalid`. |
| AT-10 | Nested identity | Two nested columns with the same child formula under one key give different draws. Each equals the provider with its outer column. |
| AT-11 | Table bound | One column name and formula in tables `a` and `b`, same rows, same key: the outputs differ. |
| AT-12 | Value-free errors | P2's leak test on `int(value) + randint(0, 9)` over a cell `abc`: the code and row number are present and `abc` is absent. |
| AT-13 | Gate | With `when:` selecting rows 1 and 3 of 5, the two selected rows equal the same rows of a run with no gate. |
| AT-14 | No-draw formulas unchanged | `tests/unit/transforms/test_formula_unchanged_vectors.py` passes with no edit. |
| AT-16 | One draw per physical row on a categorical | A `category` column with categories `["a", "b", "unused"]` (`"unused"` is declared and never appears) and cells `["a", "a", None, "b", "a"]`, with `value + str(randint(0, 10**6))` under key A: the outputs equal a literal vector, row 2 stays null, rows 0, 1 and 4 differ from each other, and the output equals the run on the same cells as an `object` Series. |
| AT-17 | Python scalars, as today | An `int64` column with `2**63 - 1` and `str(value + randint(1, 1))`: the drawing path gives `"9223372036854775808"`, the same text `Series.apply` gives on the same cell (Python int, no wraparound). |
| AT-15 | Engine equals provider | `mask.formula` in `test_determinism_goldens.py`: engine output under key A equals `MaskFormulaProvider` output row by row. The protocol test pins `partitioned_draw(key, identity, 1_000_003)` to a literal that does not come from the provider: the expected value is produced once, by hand, with the public scalar `derive(key, "formula/" + identity, (1_000_003).to_bytes(8, "big"))` and `random.Random(int.from_bytes(seed, "big")).random()`, and the test writes out both that derivation and the literal. So a provider that encodes the row number little-endian cannot supply its own passing golden. |

Existing tests whose expected values change. Rewrite them, do not delete them, and keep each one's intent:

- `tests/unit/execution/test_dateshift_formula.py`: `test_random_output_is_deterministic_and_seed_pinned` gets a new known-answer vector under a literal key. `test_missing_column_key_defaults_to_unnamed_seed` becomes "drawing formula with no key is refused". `test_random_formula_is_seeded_by_column_name` still holds, now through the identity.
- `tests/unit/transforms/test_formula_base_removal.py`: the drawn vector in `test_formula_golden_output_unchanged`, and the census-key assertion at line 79.
- `tests/integration/test_qa1_engine_column_rng.py:150`: pass a key.
- `tests/native/test_determinism_protocol.py:245`: pin `TestMaskFormulaEmulation` to the new derivation.
- `tests/native/test_capabilities.py` and `test_requirements.py:111`: formula is still not native. Add asserts for the new shape.
- `tests/secret_providers/test_keyed_columns.py` oracle: `formula` leaves the known-unkeyed list. Add a drawing row and a non-drawing row.

Mutations (each must turn a named test red):

| Mutation | Red test |
|---|---|
| Drop `r` from the source (use a constant) | AT-1 or AT-3 |
| Use the position in the batch, not `numbers` | AT-4, AT-13 |
| Seed once per column, not per row | AT-3 |
| Use a constant row source (every row seeds from the same number) | AT-2 (literal vector), AT-1 |
| Evaluate with `Series.apply` on the drawing path | AT-16 |
| Accept an 8-byte key | AT-7 |
| Iterate `column.array` (NumPy scalars) on the drawing path | AT-17 |
| Encode the row number little-endian | AT-15 (hand-derived pin) |
| Use `job_seed`, not `mask_key` | AT-15, AT-6 |
| Drop the table from the identity | AT-11 |
| Use `column`, not `draw_column` | AT-10 |
| `formula_draws` misses `gauss` | AT-8 |
| The classifier keeps `formula` unkeyed | AT-6, classifier sentry |
| Reseed only when the branch draws | AT-3 (branch case) |

### 5.1 Class table

| Class | Topic | Closing structure | Sentry or property test | Mutation |
|---|---|---|---|---|
| 1 | value-free errors and logs | no new error text or log line; the row error stays P2's `failure_text` with a fixed reason word; `KeyedStrategyRequiresSecret` carries the fixed guidance only | AT-12; P2's `test_mask_formula_no_publication.py` | put the cell in the row error: AT-12 fails |
| 2 | cleanup | key material is dropped on every exit (`del` in the `except BaseException` path, as in `derive` and `_draw_offsets`); no file or handle opened | secret-material census sentry | keep the key in a local the census does not list: census sentry fails |
| 3 | state | one `random.Random` per `apply` call, reseeded before each non-null row; no module or cross-column state | AT-2 (module `random` disturbed), AT-3 | seed once per column: AT-3 fails |
| 4 | route | every route reaches the one handler and passes `row_positions`; chunked and out-of-core still decline `formula` (output type not static) | AT-5 (property test over routes); AT-4 | number rows within the batch: AT-4 fails |
| 5 | referential | N/A: `formula` is not join-safe (`join_safe=False`) and is refused as an FK parent strategy; P1 does not change that | | |
| 6 | untrusted input | the formula text is parsed by the existing `parse_formula` only; the classifier treats an unparseable text as not drawing and P2 refuses it | AT-9 | classify unparseable text as keyed: AT-9 fails |
| 7 | toctou | N/A: the "draws" fact is computed from the same parsed text at classification and at run; the compiled plan carries the text, so nothing can change between the check and the use | AT-8 | |
| 8 | weak tests | literal 32-byte keys and literal expected vectors written at the slice base; route parity is a property test with pinned failures; AT-14 file unedited | AT-1, AT-2, AT-14, AT-15 | recompute the expected vector inside the test: reviewer check, AT-15 still grades engine against provider |
| 9 | refactor | N/A: no structure moves; `prepare` keeps its one-parse role and the handler keeps its shape | | |
| 10 | frozen | draw-site catalogue, provider golden, census and compatibility contract move in one commit with a class C entry (4.6); `SEED_PROTOCOL_VERSION`, reason codes and config keys do not move | AT-15; catalogue pin; AT-14 | a moved fingerprint on a job with no drawing formula is a stop |

## Enumerations

### Routes

Section 4.4 has the reasons. If the builder's walk finds a different list, the builder updates it.

- Full frame: runs the handler, `row_offset` 0 (`execution/_strategies/_formula.py:51`).
- Sequential and auto: whole table, `formula` is not in `CHUNK_SAFE_STRATEGIES` (`execution/_chunked_fk_vocab.py:44`).
- Chunked lane: declined, not in `CHUNK_DGRN_STRATEGIES` (`execution/_chunked_dgrn.py:66`).
- Native chunked: declined, output type not static (`execution/native/_plan.py:401`).
- Out-of-core: declined, falls back (`execution/out_of_core/_compat.py:115`).
- Physical shadow: deferred, not in `ADMITTED_GLOBAL_STRATEGIES` (`execution/physical/_shadow_full_frame.py:119`).
- Sample or preview: head of rows.
- Nested child: leaf batch with the gate cleared (`execution/_strategies/nested/_handler.py:391`).

### Exit paths of `FormulaStrategy.apply`

1. Missing or blank formula: `mask.formula_missing` (P2, unchanged).
2. Unparseable formula: `mask.formula_invalid` (P2, unchanged).
3. Drawing formula with no key or namespace: `KeyedStrategyRequiresSecret` (new path, existing code).
4. Row number outside `uint64`: `chunked_row_offset_out_of_domain` (handler, unchanged).
5. Seed or namespace refused by `DeriveContext.for_column`: `DeterminismError` (existing).
6. A row that fails to evaluate: `mask_formula_evaluation_failed` (P2, unchanged).
7. Success.

### FK shapes

N/A. `formula` is not join-safe and cannot key a relationship.

### Fields

- `provider_config.formula`: existing; the handler reads it (`execution/_strategies/_formula.py:48`) and now the classifier does too (`secret_providers/_requirements.py:222`).
- `ColumnSeed.provider_config` on the compiled plan: the plan classifier reads it (`secret_providers/_requirements.py` `secret_requirements_for_plan`).
- No new field.

### Output surfaces

- The masked column: values change for drawing formulas only.
- Admission refusal: `keyed_strategy_requires_secret` now also fires for a drawing formula (`secret_providers/_preflight.py:370`).
- Not changed: reports, logs, manifests, vault files, plan hash.

### Draw names

`randint`, `choice`, `random`, `gauss` (`MASK_DRAW_NAMES`, the bindings of `make_mask_globals`).

## Reuse inventory

| Need | Reused | Where |
|---|---|---|
| Keyed per-row digest | `DeriveContext.for_column`, `derive_sources` | `determinism/_derive.py` |
| Global row number | `row_positions` | `execution/_positional_keys.py` |
| Table and column identity | `context_draw_identity`, `draw_column` | `execution/_positional_keys.py` |
| One parse | `parse_formula`, `FormulaStrategy.prepare` | `expressions/_safe_eval.py`, `transforms/formula.py` |
| Scope with RNG bindings | `make_mask_globals` | `expressions/_safe_eval.py` |
| No-secret refusal | `KeyedStrategyRequiresSecret`, `KEY_REQUIRED_GUIDANCE` | `keyprovider.py` |
| Value-free row error | `failure_text`, `failure_reason` | `transforms/derived.py` |

## Frozen contracts

See 4.5 and 4.6. In short: the `mask.formula` draw-site record, its provider golden and catalogue pin, and the secret-material census move, with a class C pre-GA entry. Nothing in contract sections 3.1 (persisted formats), 3.2 (vault) or 3.4 (public API and CLI) moves.

## Slices

One slice. The classifier change and the seed change ship together. The seed change alone would read the mask key in an unkeyed plan, where the key is `job_seed`. The classifier change alone would demand a secret for nothing.

## Pre-mortem

- A user config with `value + randint(...)` and no secret fails after the upgrade. This is expected and documented (G3, the compatibility entry, a CHANGELOG breaking line). The error names the fix.
- The classifier misses a draw spelled through an alias. The scope has no alias, and simpleeval blocks attributes that start with `_`, so `randint.__self__` cannot reach the Random. AT-8 covers an indirect spelling that parses, `min([[1, 2], [3, 4]], key=choice)[0]`.
- A route numbers rows within a batch, and the draws drift between routes. AT-4 and AT-5 catch it.
- A later Python changes `randint` or `choice`. This risk exists today, and generate `formula` has it too. The provider golden detects it on the Python version CI uses.

## 6. Files and size

| File | Change | Lines (est.) |
|---|---|---|
| `src/decoy_engine/expressions/_safe_eval.py`, `__init__.py` | `MASK_DRAW_NAMES`, `formula_draws` | +25 |
| `src/decoy_engine/determinism/__init__.py` | export `DeriveContext` | +2 |
| `src/decoy_engine/transforms/formula.py` | keyed per-row seed, `draws` from `prepare` | +35 / -15 |
| `src/decoy_engine/execution/_strategies/_formula.py` | pass key and namespace | +12 / -4 |
| `src/decoy_engine/secret_providers/_requirements.py` | conditional keyed set | +25 / -1 |
| `src/decoy_engine/execution/native/_draw_sites_mask.py` | site record | ~20 changed |
| `src/decoy_engine/execution/native/protocol/providers_mask.py` | provider | ~20 changed |
| `src/decoy_engine/execution/native/_capabilities.py`, `out_of_core/_compat.py`, `out_of_core/_mask_group_c.py` | row, reason text and comments (no net lines in `_compat.py`) | ~14 changed |
| `docs/native/draw-site-inventory.md` | `mask.formula` entry, family and partitionable counts | ~15 changed |
| `tests/sentry/defects/test_strategy_docs_agree.py` | include the conditionally keyed set | ~3 changed |
| tests (`tests/unit/transforms/test_formula_keyed_seed.py` plus the edits above) | AT-1 to AT-17 | +330 |
| sentry JSON (census, census baseline, catalogue pin, provider golden) | re-baseline | ~30 |
| `docs/compatibility-contract.md`, `docs/strategies.md`, `docs/determinism.md`, `changelog.d/` | entries | +25 |

New public names: `MASK_DRAW_NAMES`, `formula_draws`, `CONDITIONALLY_KEYED_STRATEGIES`, and the export `decoy_engine.determinism.DeriveContext`. Source is about 150 changed lines, about 500 with tests. No file goes past 800 lines (`transforms/formula.py` is 118 lines today). Estimate: one builder day. The advisor said half a day; the classifier and the frozen re-baselines add the rest.

## 7. Test scope

```text
Test scope
Tiers:        T0, T1, T3 because of a frozen contract surface (draw-site catalogue, compatibility
              contract) and secret admission (an authorization-like classifier)
Named tests:  tests/unit/transforms/test_formula_keyed_seed.py (AT-1..AT-4, AT-7, AT-8, AT-10..AT-14, AT-16, AT-17),
              tests/secret_providers/test_classifier_equivalence.py, test_keyed_columns.py (AT-6, AT-9),
              tests/native/test_determinism_goldens.py and test_determinism_protocol.py (AT-15), AT-5 under tests/integration
Selection:    T1 by impact: every test that imports transforms.formula, execution._strategies._formula,
              expressions, secret_providers._requirements, native._draw_sites_mask,
              native.protocol.providers_mask or native._capabilities
Plus:         tests/unit/transforms/test_formula_*.py, tests/unit/execution/test_dateshift_formula.py,
              tests/integration/test_qa1_engine_column_rng.py, tests/native/test_determinism_protocol.py,
              test_draw_site_providers_golden.py, test_draw_sites_catalogue_pinned.py,
              test_draw_sites_assembly.py, test_c1b_i_metadata_inventory.py, test_capabilities.py,
              test_requirements.py, tests/unit/test_expressions.py, tests/unit/plan/test_mask_formula_checks.py
Guards:       tests/sentry/test_secret_material_census.py, tests/sentry/defects/test_strategy_docs_agree.py,
              tests/sentry/test_capability_matrix.py, the physical-seam sentry
Triggers:     frozen contract surface; secret admission classifier
Mutations:    section 5 table
Full suite:   T3 once on the merge head against the saved main baseline (decoy-vm-t3 default mode)
```

Where tests run: as `TEST-RUNBOOK.md` says (Mac first, then the Dell gate runners), never on the devbox. Builders run T0 and T1 only. The orchestrator runs T3.

Performance (a metric, not a gate): each non-null row of a drawing formula adds one HMAC finish and one `Random.seed` of a 256-bit int. That is a few microseconds, next to 4 to 7 microseconds for a Python `safe_eval`. Record rows per second for `value + randint(0, 9)` on 1M rows, before and after, in the PR.

## 8. Neighbours

- P2 (#932) changed both formula files. P1 builds on its `prepare` and `numbers`. Nothing on main conflicts.
- F1 (1.x) lets `formula` run on the chunked lane. AT-4 is what F1 needs.
- F2 (1.x) moves generate `formula` to "the same keyed seed helper". P1 does not touch generate. F2 decides whether generate moves to `derive` or keeps `GenDeriveContext.row_int`.
- `windowed_date` and `grouped_series` key on `<strategy>/<column>` with no table. Q2 binds the table for formula. A follow-up row should review those two; it is not part of P1.
- CLI repo: `origin/main` has no mask formula that draws in its tests or examples. CLI admission goes through the engine's public `admit_mask_key` (CLI `src/decoy/_mask_secret.py:194`), so a drawing formula with no secret is refused there with no CLI change. `decoy explain` lists keyed columns through the engine classifier, so it follows on its own.
- Platform (parked): a drawing formula job with no secret will now be refused at admission. Note this for when platform work restarts.
- Release: the next engine release needs a CHANGELOG line under breaking changes.

## 9. Open questions (each with a recommended answer)

1. **Is every mask `formula` keyed, or only one that draws?** Recommended: only one that draws (`CONDITIONALLY_KEYED_STRATEGIES`). If every formula were keyed, every `value.upper()` job with no secret would be refused, a function break for a column that has nothing to key. The cost is a third classifier set and one sentry shape. If the maintainer wants the simpler rule, move `formula` to `ALWAYS_KEYED_STRATEGIES` and drop AT-8 and AT-9.
2. **Namespace: `formula/<column>` (the advisor's text) or `formula/<table and column identity>`?** Recommended: `"formula/" + context_draw_identity(ctx, column, strategy="formula")`. With the column only, the same column name and noise formula in two tables add the same noise to row `r`, and subtracting the two outputs gives the difference of the real values. The identity also fixes nested children, which all run as `_nested_leaves`. This differs from the advisor's wording, so the advisor or the owner must confirm it.
3. **Seed width and RNG.** Recommended: one `random.Random` reseeded per row with the full 32-byte digest as an int, and the row number as 8-byte big-endian unsigned (the `row_positions` domain). `randint`, `choice` and `gauss` keep their meaning, and this matches the generate pattern.
4. **Does the formula text go into the seed?** Recommended: no. The advisor named three inputs. When a user edits a formula, for example to tune noise bounds, each row keeps its random stream. A column has one formula, so there is no collision.
5. **Compatibility entry?** Recommended: yes, a dated pre-GA class C entry in section 3.3 (text in 4.6). The maintainer answer is advisor Q1 of 2026-12-02. No `SEED_PROTOCOL_VERSION` bump.
6. **Update the capability row now or in F1?** Recommended: now, to the `windowed_date` shape. It is true after P1, and `output_type_is_static=False` keeps every route decision the same.
7. **Nested child formulas.** They key on the leaf position (the existing nested rule, C8-iii-d). The nested handler clears `gate_positions` and numbers only the leaves of the selected outer rows (`execution/_strategies/nested/_handler.py:391`), so a nested child's draw moves when an earlier JSON leaf disappears and when a `when:` gate selects different outer rows. G1 is therefore scoped to columns that are not nested children. Recommended: accept this and say so in `strategies.md` next to the nested rule. It is not a V1-bar issue.
8. **A missing, non-str or unparseable formula in the classifier.** Recommended: classify it as not drawing (unkeyed), for the column and for a nested child whose `strategy_config` may not be a dict. P2 refuses it at compile and in preflight with a clearer code, and a refused formula never runs, so it needs no key.
