Status: plan
Tracks: the generation speed program (CLI docs/ROADMAP.md)

# Generate speed catalog: every provider and strategy on every generate route

Rules consulted: dev-rules `README.md`, `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md` (PLAN, Proportion), `performance.md`, `testing.md` (Test depth), `api-and-compatibility.md`, `reuse-first.md`, `proportionality.md`, `refactoring.md`; engine `CODEMAP.md`, `docs/execution-backends.md` ("Generation"), `docs/records/2026-11-19-engine-speed-and-route-completeness.md`; vault `STRATEGY-ROUTE-MATRIX.md` (2026-12-02).

Accountable: maintainer. Author: planner (Architect role). Date: 2026-12-10. Revision 3, a redesign after two rounds (on `a230d072b` and `047271c83`). Base: engine `origin/main` `696a0b5c0` (0.28.14, Faker 40.54.0). Twin of the mask routing plan (`docs/plans/2026-12-10-routing-1x.md` on `origin/plan/routing-1x`).

Anchors: a path with no prefix is under `src/decoy_engine/`. `CLI:` is the CLI repo. Line numbers are at `696a0b5c0`.

Owner goal (2026-12-10): "Write down all the ways we can speed up each provider and strategy so the app is as fast as possible." Section 2 is the table that goal is measured against.

Maintainer decision (2026-12-10, final): a lever that changes output for the same seed lands after 0.1.0, behind the BEHAVIOR-VERSION key. A config with no version key keeps its 0.1.0 bytes.

## 1. Summary

What changed in the redesign. Revisions 1 and 2 argued, lever by lever, that output bytes would stay the same. Both reviews found such arguments wrong (seven in round 2). The same class sank the routing plan. So this catalog no longer proves determinism:

- It is an inventory: a cell code with a code anchor for each provider and route, an owner row for each gap, a rough gain, and an order.
- Each lever carries one of two labels and no mechanism. "Byte-safe: to be proven" means the row's own plan must prove sameness against the generation boundary corpus (section 3). "Changes bytes: gated" means it ships only behind BEHAVIOR-VERSION.
- Every wrong claim the reviews found is now a named risk that the owning row's plan must cover, with the test case it needs (section 5).
- A new first slice, G0, builds the generation boundary corpus on main. Every later speed slice proves sameness against it with a diff budget, as the routing plan does with its C0.
- A new section (7) measures where generation repeats the same work per route, and recommends one shared draw per kind before the speed levers.

Numbers. 48 provider and strategy rows by 4 routes is 192 cells. Today 26 are fast, 51 run a light Python loop per value, 54 do heavy Python work per row, 34 push the plan off the core, 26 are refused in pinned mode, and 1 follows its kind. No generation column runs a Rust kernel of its own; the Rust selection experiment (FR3) measured slower than NumPy and was shelved (`docs/execution-backends.md` "Generation").

No code and no test changes ship with this file.

## 2. Provider by route coverage

Rows are every generate kind in `ADMISSION_MATRIX` (`generation/_admission.py:84-123`, 16 kinds), split by the config that changes its path. The registry has 36 providers (`providers_v2.get_default_registry().known_providers()`): 17 pool, 3 computed, 9 keyed, 1 seeded batch and 6 composite. Faker 40.54.0 exposes 258 built-in types through the engine's reflection (counted with 40.54.0 on the path).

| Column | Route | How a job gets there | Anchor |
|---|---|---|---|
| STR | streamed core, bounded sink. The chunked route of generation: 65,536-row batches | a generate job whose sink is bounded and whose plan the core admits | `generation/_plan_entry.py:301`, `generation/_streamed.py:231` |
| RES | resident core. The same batches, kept in memory | the generate step of a full-frame job and of the mixed route | `generation/_plan_entry.py:220`, `execution/_pipeline_generate_mask.py:142`, `execution/_pipeline_mixed_route.py:83` |
| LEG | legacy whole-table route. Every column is a Python list | a plan with a declined column that the held allowlist does not cover | `generation/_streamed.py:339`, `:465`, `generation/stream/_column_plan.py:98` |
| PIN | pinned execution. Each column runs the legacy column function, with pinned inputs | `execute_pinned` | `generation/_pinned_execute.py:203`, `:250` |

STR and RES run the same streams (`generation/_streamed.py:1-8`), so their cells are equal.

Cell codes:

- **V**: an Arrow or NumPy array per batch. No Python object per row.
- **P**: a value pool built once, then a NumPy index and an Arrow take.
- **C**: the values come from one vectorized or C call and leave as a Python list.
- **Cl**: a Python loop runs once per value, with light work in it (an index pick, a dict probe, `as_text`, a scan of object cells). `random.Random.choices` and `sample` are Python code in CPython and are in this class.
- **Py**: heavy Python work for every row: a Faker provider call, an HMAC, a reseed, an expression.
- **H**: held. The column runs its whole-table function once while the other columns stream. The function's own cost is the row's LEG cell.
- **D**: the column declines the core and the plan runs on LEG.
- **X**: refused with a coded error.
- **K**: the cost of the underlying kind (row 48 only).

V, P and C are fast. A cell shows the slowest path an admitted config of that row can take. An arrow names the row that owns the gap.

| # | Provider or strategy | STR | RES | LEG | PIN | Anchor |
|---|---|---|---|---|---|---|
| 1 | `sequence`, values inside int64 | V | V | Cl → GEN-ONE-DRAW | Cl → GEN-ONE-DRAW | [g1] |
| 2 | `sequence`, a formatted value beyond int64 | Cl → GEN-ARROW-HANDOFF | Cl → GEN-ARROW-HANDOFF | Cl → GEN-ONE-DRAW | Cl → GEN-ONE-DRAW | [g1] |
| 3 | `sequence` read as a join key or a sibling | Cl → GEN-ARROW-HANDOFF | Cl → GEN-ARROW-HANDOFF | Cl → GEN-ONE-DRAW | Cl → GEN-ONE-DRAW | [g2] |
| 4 | `constant` | V | V | C | C | [g3] |
| 5 | `constant`, a wide string, or any string with `null_probability` | C | C | C | C | [g3] |
| 6 | `distribution` (uniform) | V | V | C | C | [g4] |
| 7 | `categorical` | Cl → GEN-VECTOR-DRAWS | Cl → GEN-VECTOR-DRAWS | Cl → GEN-ONE-DRAW | Cl → GEN-ONE-DRAW | [g5] |
| 8 | `categorical` with `condition_on` | H → GEN-PER-COLUMN-REST | H → GEN-PER-COLUMN-REST | Cl → GEN-ONE-DRAW | Cl → GEN-ONE-DRAW | [g6] |
| 9 | `categorical`, `unique: true` | H → GEN-UNIQUE-STREAM | H → GEN-UNIQUE-STREAM | Cl → GEN-ONE-DRAW | Cl → GEN-ONE-DRAW | [g7] |
| 10 | `lookup` | Cl → GEN-VECTOR-DRAWS | Cl → GEN-VECTOR-DRAWS | Cl → GEN-ONE-DRAW | X → PIN-SCOPE | [g5] |
| 11 | `lookup`, zero rows or `null_probability: 1` | D → GEN-PER-COLUMN-REST | D → GEN-PER-COLUMN-REST | Cl → GEN-ONE-DRAW | X → PIN-SCOPE | [g23] |
| 12 | `faker`, computed draw (`uuid4`, `random_int`, `random_element`) | V | V | Cl → GEN-ONE-DRAW | X → PIN-SCOPE | [g8] |
| 13 | `faker`, pooled, the ten legacy types, any locale | P | P | C | X → PIN-SCOPE | [g9] |
| 14 | `faker`, pooled, a certified type and locale pair (47 types, 5 locales) | P | P | C | X → PIN-SCOPE | [g9] |
| 15 | `faker`, one of the 18 group types under 50,000 rows | Py → GEN-ROW-PARALLEL, GEN-POOL-WIDEN | Py → GEN-ROW-PARALLEL, GEN-POOL-WIDEN | Py → GEN-ONE-DRAW | X → PIN-SCOPE | [g10] |
| 16 | `faker`, any other built-in type, an uncertified locale or a locale list | Py → GEN-POOL-WIDEN, GEN-ROW-PARALLEL | Py → GEN-POOL-WIDEN, GEN-ROW-PARALLEL | Py → GEN-ONE-DRAW | X → PIN-SCOPE | [g11] |
| 17 | `faker`, join key of a group type, or `pooled: false` | Py → GEN-ROW-PARALLEL | Py → GEN-ROW-PARALLEL | Py → GEN-ONE-DRAW | X → PIN-SCOPE | [g10] |
| 18 | `faker`, `unique: true` | H → GEN-UNIQUE-STREAM, GEN-ROW-PARALLEL | H → GEN-UNIQUE-STREAM, GEN-ROW-PARALLEL | Py → GEN-ONE-DRAW | X → PIN-SCOPE | [g7] |
| 19 | `faker`, custom provider | D → GEN-PER-COLUMN-REST, GEN-ROW-PARALLEL | D → GEN-PER-COLUMN-REST, GEN-ROW-PARALLEL | Py → GEN-ONE-DRAW | X → PIN-SCOPE | [g12] |
| 20 | `provider`, pool (17 providers) | Cl → GEN-ARROW-HANDOFF | Cl → GEN-ARROW-HANDOFF | Cl → GEN-ONE-DRAW | X → PIN-SCOPE | [g13] |
| 21 | `provider`, computed (`uuid`, `random_int_range`, `random_choice`) | Cl → GEN-ARROW-HANDOFF | Cl → GEN-ARROW-HANDOFF | Cl → GEN-ONE-DRAW | X → PIN-SCOPE | [g13] |
| 22 | `provider`, keyed identifier (9 providers) | Py → KEYED-ID-NATIVE | Py → KEYED-ID-NATIVE | Py → KEYED-ID-NATIVE | X → PIN-SCOPE | [g14] |
| 23 | `provider`, seeded batch (`address_full`) | D → GEN-PER-COLUMN-REST, GEN-POOL-WIDEN | D → GEN-PER-COLUMN-REST, GEN-POOL-WIDEN | Py → GEN-ONE-DRAW | X → PIN-SCOPE | [g15] |
| 24 | `provider`, composite group (6 composites) | D → GEN-PER-COLUMN-REST, GEN-COMPOSITE-STREAM | D → GEN-PER-COLUMN-REST, GEN-COMPOSITE-STREAM | Py → GEN-ONE-DRAW | X → PIN-SCOPE | [g15] |
| 25 | `provider`, custom callback | D → GEN-PER-COLUMN-REST | D → GEN-PER-COLUMN-REST | Py → GEN-ONE-DRAW | X → PIN-SCOPE | [g15] |
| 26 | `reference`, `random` | Cl → GEN-VECTOR-DRAWS | Cl → GEN-VECTOR-DRAWS | Cl → GEN-ONE-DRAW | Cl → GEN-ONE-DRAW | [g16] |
| 27 | `reference`, `sequential` | Cl → GEN-VECTOR-DRAWS | Cl → GEN-VECTOR-DRAWS | Cl → GEN-ONE-DRAW | Cl → GEN-ONE-DRAW | [g16] |
| 28 | `reference`, `weighted` | Cl → GEN-VECTOR-DRAWS | Cl → GEN-VECTOR-DRAWS | Cl → GEN-ONE-DRAW | Cl → GEN-ONE-DRAW | [g16] |
| 29 | `reference` with a positive `min_per_parent` or `max_per_parent` | D → GEN-PER-COLUMN-REST | D → GEN-PER-COLUMN-REST | Py → GEN-ONE-DRAW | Py → GEN-ONE-DRAW | [g17] |
| 30 | `reference`, `distribution: fitted` | D → GEN-PER-COLUMN-REST | D → GEN-PER-COLUMN-REST | Py → GEN-ONE-DRAW | X → PIN-SCOPE | [g17] |
| 31 | `reference` to its own table | D → GEN-PER-COLUMN-REST | D → GEN-PER-COLUMN-REST | Py → GEN-ONE-DRAW | X → PIN-SCOPE | [g17] |
| 32 | `reference`, `unique: true`, `random` | D → GEN-UNIQUE-STREAM | D → GEN-UNIQUE-STREAM | Cl → GEN-ONE-DRAW | Cl → GEN-ONE-DRAW | [g7] |
| 33 | `reference`, `unique: true`, `sequential` | D → GEN-UNIQUE-STREAM | D → GEN-UNIQUE-STREAM | C | C | [g7] |
| 34 | `unique_together` pair | D → GEN-PER-COLUMN-REST | D → GEN-PER-COLUMN-REST | Cl → GEN-ONE-DRAW | X → PIN-SCOPE | [g7] |
| 35 | `inherit` | Cl → GEN-ARROW-HANDOFF | Cl → GEN-ARROW-HANDOFF | Cl → GEN-ONE-DRAW | X → PIN-SCOPE | [g18] |
| 36 | `statistical`, pinned spec with a `cell_format` | Py → GEN-VECTOR-DRAWS | Py → GEN-VECTOR-DRAWS | Py → GEN-ONE-DRAW | Py → GEN-ONE-DRAW | [g19] |
| 37 | `statistical`, pinned spec without a `cell_format` | D → GEN-PER-COLUMN-REST | D → GEN-PER-COLUMN-REST | Py → GEN-ONE-DRAW | Py → GEN-ONE-DRAW | [g19] |
| 38 | `statistical`, no pinned digest | D → GEN-PER-COLUMN-REST | D → GEN-PER-COLUMN-REST | Py → GEN-ONE-DRAW | X → PIN-SCOPE | [g19] |
| 39 | `windowed_date`, anchor in the same table | Cl → GEN-ARROW-HANDOFF | Cl → GEN-ARROW-HANDOFF | Cl → GEN-ONE-DRAW | Cl → GEN-ONE-DRAW | [g20] |
| 40 | `windowed_date` with `anchor_via` | D → GEN-PER-COLUMN-REST, GEN-ARROW-HANDOFF | D → GEN-PER-COLUMN-REST, GEN-ARROW-HANDOFF | Py → GEN-ONE-DRAW | X → PIN-SCOPE | [g20] |
| 41 | `formula` | H → GEN-EXPR-ENGINE | H → GEN-EXPR-ENGINE | Py → GEN-ONE-DRAW | X → PIN-SCOPE | [g21] |
| 42 | `formula` with `references` (post-fill) | D → GEN-PER-COLUMN-REST, GEN-EXPR-ENGINE | D → GEN-PER-COLUMN-REST, GEN-EXPR-ENGINE | Py → GEN-ONE-DRAW | X → PIN-SCOPE | [g21] |
| 43 | `derived` | H → GEN-EXPR-ENGINE | H → GEN-EXPR-ENGINE | Py → GEN-ONE-DRAW | Py → GEN-ONE-DRAW | [g21] |
| 44 | `derived_aggregate`, same table | H → GEN-EXPR-ENGINE | H → GEN-EXPR-ENGINE | C | C | [g21] |
| 45 | `derived_aggregate`, per parent | D → GEN-PER-COLUMN-REST, GEN-EXPR-ENGINE | D → GEN-PER-COLUMN-REST, GEN-EXPR-ENGINE | Py → GEN-ONE-DRAW | X → PIN-SCOPE | [g21] |
| 46 | `grouped_series` | H → GEN-EXPR-ENGINE | H → GEN-EXPR-ENGINE | Py → GEN-ONE-DRAW | Py → GEN-ONE-DRAW | [g21] |
| 47 | `group_key` | H → GEN-EXPR-ENGINE | H → GEN-EXPR-ENGINE | Py → GEN-ONE-DRAW | Py → GEN-ONE-DRAW | [g21] |
| 48 | any kind with `determinism: fresh` | D → GEN-PER-COLUMN-REST | D → GEN-PER-COLUMN-REST | K → GEN-ONE-DRAW | X → PIN-SCOPE | [g22] |

Anchors:

| Key | Where | What it shows |
|---|---|---|
| g1 | `generation/_column_streams.py:154-217`, `generation/synthesize.py:386`, `tests/unit/generation/stream/test_vector_streams.py:168` | the array branch needs the row count and values inside int64; otherwise, and for the legacy and pinned callers, a Python loop |
| g2 | `generation/stream/_batches.py:67-84` | a key collector, a sibling read, a declared cast or a kept column forces the Python list |
| g3 | `generation/kinds/_constant.py:38`, `:65-66`, `generation/_column_streams.py:347` | array path; a wide string and every masked string constant take the list path (`[value] * n`) |
| g4 | `generation/kinds/_parametric.py:61`, `:81-82` | one NumPy generator, array path; the legacy call is `tolist` |
| g5 | `generation/_column_streams.py:219-243`, `generation/kinds/_lookup.py:255` | `random.choices(k=batch)`: a Python loop per draw |
| g6 | `generation/_admission.py:521-523`, `generation/synthesize.py:398-436` | declined, on the held list; one `choices` call per row |
| g7 | `generation/_admission.py:512-516`, `generation/_unique.py:54`, `:101`, `:115`, `:121`, `:149`, `:175` | unique draws. Faker: a retry loop. Categorical and random reference: `sample`. Sequential reference: the first n parent keys, no draw. A pair: sampled indices and light loops. `reference` is not a held kind |
| g8 | `generation/stream/_computed_draw.py:54`, `:133-139`, `generation/_numeric_typing.py:399` | one PCG64 word stream, array path; the legacy call is `to_pylist`, and a numeric `random_int` is restored with a Python cast per value |
| g9 | `generation/_faker_pool.py:73-86`, `:144`, `:452`, `generation/pool/_eligible.py:13` | the ten legacy types and the 221 certified pairs; the legacy call returns a list |
| g10 | `generation/_faker_pool.py:101`, `:125-141`, `generation/pool/_eligible.py:239-260` | the 50,000-row floor and the join-key opt-out for the 18 group types |
| g11 | `generation/_column_streams.py:246-276`, `generation/synthesize.py:490-513` | `seed_instance` and one provider call per row |
| g12 | `generation/_admission.py:542-546`, `generation/stream/_column_plan.py:98` (rule B) | a custom Faker provider is declined and never held |
| g13 | `generation/stream/_provider.py:57-66`, `:94-98`, `:116-123`, `generation/kinds/_provider.py:186-191` | pool and computed draws; a Python list with `as_text` per value |
| g14 | `generation/stream/_provider.py:68-83`, `generation/kinds/_provider.py:207` | one `adapter.generate` call per row |
| g15 | `generation/stream/_provider.py:101-113`, `generation/kinds/_provider.py:57-67` | composite, custom callback and seeded batch decline the core |
| g16 | `generation/_column_streams.py:298-335`, `generation/relational/_cardinality.py:123-146`, `generation/kinds/_mt_replay.py:88`, `generation/_synthesize_derived.py:231` | the core replays the `choice` indices, then builds the list in a comprehension; the legacy call draws one `choice` per row; `sequential` is a list loop; `weighted` is `choices` |
| g17 | `generation/_admission.py:378-403`, `plan/_generation.py:502`, `generation/_pinned_compile.py:236` | repair (a positive bound; zero means unset), fitted fan-out and self-reference decline. A fitted reference needs `snapshot_file`, which pinned mode refuses on a reference |
| g18 | `generation/relational/_inherit_stream.py:141-165`, `generation/relational/_parent_lookup.py:94` | a dict probe per row |
| g19 | `generation/statistical/_stream.py:31-55`, `generation/statistical/_sample.py:439`, `:473`, `generation/_admission.py:473-481`, `generation/_pinned_execute.py:153` | each row reseeds one `random.Random`. With no `cell_format` the core declines and pinned mode runs. With no pinned digest pinned mode refuses |
| g20 | `generation/_column_streams.py:89-122`, `transforms/windowed_date.py:433`, `generation/_admission.py:405-425`, `generation/_grouped_windowed_generators.py:160` | batched derive since GEN-WINDOWED-BATCH, but object anchors are scanned in Python and the fallback parses and formats per row; `anchor_via` declines; pinned mode resolves `now` and `today` first |
| g21 | `generation/_synthesize_derived.py:35`, `:66`, `transforms/derived_aggregate.py:151`, `generation/stream/_column_plan.py:143` | held kinds. A same-table aggregate is one pandas reduction repeated. A per-parent aggregate and a `formula` with a post-fill reference send the plan to LEG |
| g22 | `generation/_admission.py:510-511`, `generators/derivation.py:295` | `determinism: fresh` declines; the draw is its kind's draw on a fresh entropy root |
| g23 | `generation/_admission.py:427-434`, `tests/unit/generation/stream/test_lookup_stream.py:203` | a zero-row lookup table and `null_probability: 1` decline; a test on main requires LEG and an Arrow `null` type for the second |

Notes on the table:

- `null_probability` is a wrapper, not a row (`generation/_column_streams.py:338-378`).
- A column with a declared `output_type` always takes the list path through `cast_output_values` (`generation/stream/_batches.py:136-139`). No lever changes that.
- Plan-level fallbacks that are not rows. Each sends the plan to LEG, and GEN-PER-COLUMN-REST owns each: a table whose columns are all held; a held key that a child reads; a `statistical` column beside a held column (`generation/stream/_column_plan.py:113-192`, rules D to F; `tests/unit/generation/stream/test_route_digests.py:253`).
- A held table keeps every streamed batch and every whole-column value in memory (`generation/stream/_held_table.py:86-128`). Holding more columns does not restore bounded memory. Bounded memory for held tables is a separate completion condition of GEN-PER-COLUMN-REST.
- The pinned refusals are by design (`generation/_pinned_compile.py:46-84`, `:236`). PIN-SCOPE in the table is not a build row. It stands for maintainer question OQ-4.
- The mixed route adds a job-level gap that is not a cell: it declines when a generated table has a null or zero rows. The routing plan names MIXED-ARROW-ECHO for it.
- The window read (`generation/window.py:321`) is a preview read, not a bulk route. It is out of the count.

### 2.1 Count

| | Cells |
|---|---|
| Total (48 rows by 4 routes) | 192 |
| Fast today | 26 (V 8, P 4, C 14) |
| Light Python loop per value (Cl) | 51 |
| Heavy Python per row | 54 (Py 38, H 16) |
| Declines the core (D) | 34 |
| Refused in pinned mode (X) | 26 |
| Follows its kind (K) | 1 |

Fast today by column: STR 7, RES 7, LEG 7, PIN 5.

Gap cells by owner (a cell with two owners counts for both): GEN-ONE-DRAW 57 (every LEG and PIN gap cell that is not a refusal), GEN-PER-COLUMN-REST 32, PIN-SCOPE 26, GEN-ARROW-HANDOFF 14, GEN-EXPR-ENGINE 14, GEN-VECTOR-DRAWS 12, GEN-ROW-PARALLEL 10, GEN-UNIQUE-STREAM 8, GEN-POOL-WIDEN 6, KEYED-ID-NATIVE 3, GEN-COMPOSITE-STREAM 2.

### 2.2 Throughput facts, checked against the records

Not measured again. Benchmarks wait until the speed work is done (decided 2026-12-10). The old numbers were taken under Faker 40.23.0; each slice bench measures again.

| Fact | Value | Source |
|---|---|---|
| Per-row Faker | about 9k to 18k rows/s | `generation/_faker_pool.py:3-5` |
| Per-row `email` | about 8,600 rows/s | plan `2026-11-22-gen-stream-all.md` section 1 (branch `origin/plan/gen-stream-all`), the Linux test machine |
| Per-row `phone_number`, keyed `npi` | about 65k and 80k rows/s | same |
| Pooled `first_name` to Parquet | 6.9M rows/s at 10M rows | same |
| Pool pick as a Python list, as an Arrow take | 48 ns and 12.6 ns per row | same |
| Pure generation before GEN-WINDOWED-BATCH | 14k to 15k rows/s | `docs/records/2026-10-18-f4a-gen-capacity.md` |

The brief gave "pooled Faker about 2.2M rows/s, per-row 10k to 23k". The per-row band agrees with the records. No record on main holds a 2.2M figure; the recorded pooled figure is 6.9M rows/s for one column to Parquet on the Linux test machine. The ratio between pooled and per-row is 100 times or more in every record.

## 3. The generation boundary corpus (slice G0)

Purpose: one recorded reference for what generation gives a caller, taken from runs on main. A speed slice is "byte-safe" when the corpus does not change, or changes only inside a budget the plan of that slice states and a reviewer accepts. No slice argues sameness from reading the code.

What G0 is:

- Tests only, on main, with no `src/` change. Risk R1.
- Scenarios run through the public entries: `generate_tables` (RES), `generate_tables_streamed` with a bounded sink (STR), `execute_pinned` (PIN), and `run_pipeline` for one generate-only and one mixed job.
- Each scenario records only what a caller can see: a digest of each output table (the IPC digest form of `tests/unit/generation/stream/test_route_digests.py`), the Arrow schema, the row count, the warnings, the error code when the run refuses, and the observed generation route with its decline codes. The observed route is part of every baseline: a digest is always stored as "this digest, from this route".
- Each scenario runs at three batch layouts where the entry takes one (1, 7 and 65,536 rows) and must give one digest.
- It extends the existing digest fixtures (`tests/unit/generation/stream/test_route_digests.py:138`, `:205`, `_main_digests.py`); it does not add a second digest mechanism.
- The diff budget and the checker are the routing plan's (`scripts/check_boundary_diff.py`, a budget file as data, one entry per slice, scenario, field and kind). If routing C0 has merged, G0 registers the generation corpus with that checker. If it has not, G0 waits for it or ships the checker itself and routing C0 reuses it. There is one checker in the repo, not two.

Scenarios G0 must hold. The first group is one per table row (48). The second group is the cases the reviews named:

| Scenario | What it pins |
|---|---|
| sequential unique reference | the first n parent keys in insertion order, no draw |
| random unique reference and unique categorical | the CPython `sample` order |
| custom Faker provider with state (a counter) | its values in row order on one process; recorded as outside the reproducibility guarantee |
| each of the six composites, every field | the bytes each field takes from the row digest |
| pinned `windowed_date` with `now` and `today` | resolution against the plan's reference date |
| pinned fitted reference, pinned statistical with no digest | the refusals and their codes |
| parent lookup with a null child key, and with a matched parent whose value is null | a null, and the matched-null error. These are the two cases a valid plan can reach. A missing key cannot come from a valid plan, because the child draws from the parent's own keys; that case is the existing injected test (R8) |
| a built-in clock-reading Faker type (`date_between`) on the streamed core, with and without a controlled clock | that it is outside the reproducibility guarantee without a clock (`tests/unit/generation/test_fr0_reproducibility.py:136`), and its values in row order with one |
| lookup with zero rows, lookup with `null_probability: 1` | LEG and the Arrow `null` type |
| a table with one held column, an all-held table, a held key read by a child, a statistical column beside a held column | route, decline codes, schema |
| pooled Faker at 10 rows, 10,000 rows, 10,001 rows and 60,000 rows | the pool size rule and build order |
| `formula` with `references` | the post-fill pass |
| `determinism: fresh` with an injected entropy root | route parity under the same entropy |
| declared `output_type`: a passing prefix, then the same prefix plus one invalid cell | the refusal code and where the failure starts, with no data value in the record |
| `sequence` at the int64 edge, a masked string constant | the list path |
| edges for every row | zero rows, one row, 65,535, 65,536 and 65,537 rows; `null_probability` 0, 0.5 and 1 |

Rules for later slices:

- LEG-only cases. Some configs can only run on LEG on main (for example `windowed_date` with `anchor_via`: admission always declines it, the held allowlist does not cover it, and dispatch picks LEG even with a bounded sink; `generation/_admission.py:409`, `generation/stream/_column_plan.py:46`, `generation/_streamed.py:339`). G0 saves the LEG digest for such a case with its observed route. Calling both public entries proves nothing there, because both run LEG. The slice that first admits the case must show a run whose observed route is the core and whose digest equals the saved LEG digest. The comparison test asserts the two observed routes differ; a test that compares LEG with itself fails.
- A speed slice never adds, edits or deletes a scenario. A missing scenario is added on main first, in a tests-only PR.
- A slice marked byte-safe has an empty budget for digests, schemas and errors. Its budget may name route fields (for example a decline code that goes away).
- A gated slice adds scenarios under the new behavior version beside the 0.1.0 ones. The 0.1.0 records, the 0.1.0 goldens and `scripts/faker-determinism/output_lock.json` do not change.

## 4. Speed levers

An inventory. Gains are rough estimates from the code form and the records in 2.2. The byte label is a requirement on the row plan, not a finding of this catalog.

| # | Lever | Rows it helps | Rough gain | Byte label | Owner row |
|---|---|---|---|---|---|
| L0 | One draw per kind: LEG and PIN call the stream's draw (section 7) | every LEG and PIN gap cell | none by itself; each later lever is then built once | byte-safe: to be proven | GEN-ONE-DRAW |
| L1 | Readers take Arrow (key collector, sibling read, kept-column tap) | 3, 39, any V or P column that is a join key | 5 to 30 times on that column | byte-safe: to be proven | GEN-ARROW-HANDOFF |
| L2 | Reference draws leave as an Arrow take | 26, 27 | 3 to 10 times | byte-safe: to be proven | GEN-VECTOR-DRAWS |
| L3 | Replay of `random()` doubles for `choices`, a new primitive | 7, 10, 28 | 5 to 20 times | byte-safe: to be proven; if it cannot be, gated | GEN-VECTOR-DRAWS |
| L4 | Provider streams hand over arrays | 20, 21 | 2 to 4 times | byte-safe: to be proven | GEN-ARROW-HANDOFF |
| L5 | Inherit and `anchor_via` as an Arrow lookup | 35, 40 | 3 to 10 times | byte-safe: to be proven | GEN-ARROW-HANDOFF |
| L6 | Pool more Faker types | 16 | 100 times or more | changes bytes: gated | GEN-POOL-WIDEN |
| L7 | Pool under the 50,000-row floor | 15 | 1 to 5 times | changes bytes: gated. Not recommended (OQ-1) | GEN-POOL-WIDEN |
| L8 | Row-addressed draws on worker processes | 15, 16, 17, 18; 22 and 36 only with their own stream work | 8 to 20 times on the Linux test machine | byte-safe: to be proven. Admission rule: a column goes to workers only if it is a built-in provider with no custom callback and it does not read the clock. A clock-reading type (`date_between` and the like) stays serial, with or without a controlled clock | GEN-ROW-PARALLEL |
| L9 | Keyed kernel for the nine identifiers | 22 | 20 to 100 times | byte-safe: to be proven | KEYED-ID-NATIVE |
| L10 | Statistical draw: A, exact replay; B, a new generator | 36 | A 5 to 10 times; B 20 times or more | A byte-safe: to be proven. B changes bytes: gated | GEN-VECTOR-DRAWS |
| L11 | Expression kinds on DuckDB; `group_key` on the raw-hex kernel | 41 to 47 | 20 to 100 times | byte-safe: to be proven; a form that cannot match stays held or is gated | GEN-EXPR-ENGINE |
| L12 | Hold every declined case per column; delete LEG last | all D cells | 2 to 30 times for columns that get their stream back | byte-safe: to be proven per case; a case that fails keeps LEG | GEN-PER-COLUMN-REST |
| L13 | Stream unique draws | 9, 18, 32, 33 | route gain only | byte-safe: to be proven | GEN-UNIQUE-STREAM |
| L14 | Composite groups on the core | 24 | 10 times or more | byte-safe: to be proven | GEN-COMPOSITE-STREAM |
| L15 | Pool `address_full` | 23 | 100 times or more | changes bytes: gated | GEN-POOL-WIDEN |
| L16 | Pool cache on disk | 13, 14, 20 | saves the pool build on a repeat run; small | byte-safe: to be proven | candidate GEN-POOL-CACHE |

Not proposed: a Rust kernel for pool picks (FR3 measured it slower); one Faker seed per block of rows (under 2 times, changes bytes); one pool shared between columns (changes bytes); an Arrow cast for declared `output_type` (a different kernel from `cast_output_values`).

## 5. Risks the row plans must cover

Each line is a claim an earlier revision got wrong, or a condition a review named. The owning row's plan must show the test case in G0 or add it on main first.

| # | Risk | Row | Test case it needs |
|---|---|---|---|
| R1 | A sequential unique reference takes the first n parent keys and draws nothing. A sample-at-open stream would reorder them | GEN-UNIQUE-STREAM | sequential unique reference; random unique reference; unique categorical (`generation/_unique.py:109-129`) |
| R2 | `sample` uses `_randbelow` with retries, not one `random()` per draw | GEN-UNIQUE-STREAM, GEN-VECTOR-DRAWS | the two `sample` scenarios at several sizes |
| R3 | A custom provider can keep state. Workers each restart it. Custom callbacks and uncontrolled clocks are outside the reproducibility guarantee (`generation/_reproducibility.py:18`) | GEN-ROW-PARALLEL | stateful custom provider: must stay on one process. Clock: a worker test for the built-in `date_between`, which reads wall time on the streamed core. Chosen rule: it stays serial. The test asserts the column is not sent to a worker, with the clock uncontrolled and with it controlled, and that its output equals the one-process run under a controlled clock |
| R4 | Editing `PerRowFakerStream` alone does not speed the keyed-provider or statistical streams | GEN-ROW-PARALLEL | route evidence per stream class |
| R5 | `determinism: fresh` cannot be compared across routes by two same-seed runs | GEN-PER-COLUMN-REST | fresh with an injected entropy root, or LEG stays (`generators/derivation.py:295`) |
| R6 | A composite reads several slices of one row digest. The keyed index kernel reads only the first eight bytes (`generation/composite/_name_email.py:183`, `determinism/_derive.py:302`) | GEN-COMPOSITE-STREAM | all six composites, every field; the plan needs a batch derive that keeps the full digest and the source encoding, or keeps the scalar path |
| R7 | Pinned mode has its own resolver and refusals: `now` and `today` against the reference date, the fitted reference refusal, the digest check | GEN-ONE-DRAW | the pinned scenarios of section 3 |
| R8 | `index_in` and a take lose the difference between a null key, a missing key and a matched parent with a null value | GEN-ARROW-HANDOFF | three cases. Two are in G0 (null child key; matched parent with a null value). The third, a key with no parent, is the existing injected test `test_at11c_a_foreign_key_with_no_parent_is_the_lookups_refusal` (`tests/unit/generation/relational/test_routes.py:935`), which this row owns. The replacement lookup must pass all three before any caller moves to it; match status must travel with the value (`generation/_grouped_windowed_generators.py:108`) |
| R9 | A zero-row lookup and `null_probability: 1` must keep LEG and the Arrow `null` type | GEN-PER-COLUMN-REST, GEN-VECTOR-DRAWS | the two lookup scenarios |
| R10 | An all-held table, a held key read by a child, a statistical column beside a held column, and a `formula` with a post-fill reference are plan-level fallbacks with their own schemas | GEN-PER-COLUMN-REST | the held-column scenarios |
| R11 | Holding a column keeps the table's batches and values in memory | GEN-PER-COLUMN-REST | a peak-memory check on a held table, as its own completion condition |
| R12 | `windowed_date` scans object anchors in Python. `next_array` alone does not make it a V cell | GEN-ARROW-HANDOFF | route evidence; typed anchors and string anchors; the per-row fallback |
| R13 | A pool cache keyed without the effective pool size returns wrong values or indexes past the end. The provider binding is part of the identity too (`generation/_faker_pool.py:108`, `generation/pool/_builder.py:138`) | GEN-POOL-CACHE | pooled Faker at 10 rows then 100 rows with one build seed; a provider override between runs |
| R14 | The double replay for `choices` does not exist; only `choice` is replayed | GEN-VECTOR-DRAWS | a self-test against CPython; weights with ties, a zero weight, one category |
| R15 | A declared `output_type` goes through `cast_output_values`, which refuses at the first failing cell | GEN-ARROW-HANDOFF | a passing prefix, then the prefix plus one invalid cell: same code, same failure boundary. The refusal carries no row index (`generation/kinds/_output_type.py:237`), so the boundary comes from the two runs |
| R16 | The old per-column plan expects its S2 to change bytes for pooled `faker`, `categorical` and `distribution` | GEN-PER-COLUMN-REST, GEN-ONE-DRAW | every table row, with its observed route. A row that main can run on both LEG and the core records both digests, and both where they differ. A LEG-only row records its LEG digest only; the slice that first admits it shows a real core run that matches it (section 3). A comparison whose two runs have the same observed route fails |
| R17 | Wider pools cap a column at 10,000 distinct values | GEN-POOL-WIDEN | duplicate-rate check under the new version; the opt-outs still hold |
| R18 | Expression kinds drift in type and format, most for `derived_aggregate` | GEN-EXPR-ENGINE | the held-kind scenarios with nulls, NaN and mixed types |
| R19 | arm64 and x86 already differ for some seeded jobs (GEN-CROSS-ARCH) | every row with a float path | the corpus runs on the Linux test machine and the Mac; a new difference blocks |

## 6. Owner rows

### 6.1 Existing roadmap rows

All are in `CLI:docs/roadmap/groups/generate.md` except KEYED-ID-NATIVE (`groups/mask.md`) and BEHAVIOR-VERSION (`releases-1x.md`). All are 1.x, NOT STARTED, with no plan.

| Row | Levers | Change this catalog asks for |
|---|---|---|
| GEN-PER-COLUMN-REST | L12 | Add: the `condition_on` sibling stream (row 8), the plan-level fallbacks of section 2, bounded memory for held tables as its own completion condition, and that deleting LEG is conditional |
| GEN-VECTOR-DRAWS | L2, L3, L10 | Keep its text for now. It says the random draws change bytes. Its plan decides, against G0, which slices are byte-safe and which are gated |
| GEN-EXPR-ENGINE | L11 | None. It needs the row-batch slice of GEN-PER-COLUMN-REST first |
| KEYED-ID-NATIVE | L9 | None |
| BEHAVIOR-VERSION (0.1.1) | none | Name it as the prerequisite of GEN-POOL-WIDEN and of every lever that fails its byte proof |

### 6.2 Proposed new rows

Seven build rows and one candidate.

| New row | Levers | Scope | Size |
|---|---|---|---|
| GEN-BOUNDARY-CORPUS | G0 | The corpus of section 3. Tests only | S to M, 1 slice |
| GEN-ONE-DRAW | L0 | One draw implementation per kind; LEG, PIN and the held stage call it (section 7). Replaces the GEN-PIN-CORE idea of revision 2 | M, 3 slices |
| GEN-ARROW-HANDOFF | L1, L4, L5 | Readers and streams exchange Arrow arrays. Declared casts are out | M, 3 slices |
| GEN-ROW-PARALLEL | L8 | Worker processes for row-addressed streams, built-in providers only. Starts with a spike | M to L, spike then 2 slices |
| GEN-UNIQUE-STREAM | L13 | A plan exists on `origin/plan/gen-unique-stream`, revision 1, never reviewed. It needs a new revision | M, 3 slices |
| GEN-COMPOSITE-STREAM | L14 | Composite groups on the core | S to M, 1 slice |
| GEN-POOL-WIDEN | L6, L15 (L7 only under OQ-1) | More certified pairs and pooled `address_full`, as one new behavior version. After BEHAVIOR-VERSION | M, 2 slices plus one per batch of pairs |
| GEN-POOL-CACHE (candidate) | L16 | Only if a bench shows the pool build matters | S |

## 7. Code health: the same work, repeated per route

Measured from the code at `696a0b5c0`. "Copies" counts separate implementations of the draw, not callers of one shared function.

| Work | Copies | Where | Shared today |
|---|---|---|---|
| `sequence`, `constant`, `distribution` draw | 1 | `generation/synthesize.py:386`, `generation/kinds/_constant.py:69`, `generation/kinds/_parametric.py:85` call the stream's `next_batch(0, n)` | yes |
| `categorical` draw | 2 | `generation/synthesize.py:398-436`; `generation/_column_streams.py:219-243` | no |
| `lookup` draw | 2 | `generation/kinds/_lookup.py:255`; `generation/_column_streams.py:236` | no |
| per-row Faker loop | 3 | `generation/synthesize.py:490-513`; `generation/_column_streams.py:266-275`; `generation/_unique.py:73-92` | no |
| Faker pool: build | 1 | `generation/_faker_pool.py:246` | yes |
| Faker pool: pick | 2 | `generation/_faker_pool.py:361` (`PoolSampler`, legacy); `generation/_faker_pool.py:392` (persistent generator, stream) | no |
| provider pool draw | 2 | `generation/kinds/_provider.py:186-191`; `generation/stream/_provider.py:61-65` | no |
| provider keyed draw | 2 | `generation/kinds/_provider.py:207`; `generation/stream/_provider.py:68-83` | the spec builder `keyed_draw` only |
| `reference` draw | 2 callers of 1 function, plus a replay branch in the core only | `generation/_synthesize_derived.py:231`; `generation/_column_streams.py:329-335`; `generation/relational/_cardinality.py:123` | partly |
| `statistical` draw | 1 | `sample_column`, called from `generation/_statistical_column.py:105`, `generation/statistical/_stream.py:40`, `generation/window.py:285` | yes |
| `windowed_date` | 1 | `apply_windowed_date`, called from `generation/_column_streams.py:126` and `generation/_grouped_windowed_generators.py:167` | yes, but the pinned caller resolves `now` and `today` first |
| `inherit` probe | 1 | `probe_parent_index`, called from `generation/relational/_parent_lookup.py:148` and `generation/relational/_inherit_stream.py:161` | yes |
| null mask | 2 | `generation/synthesize.py:551`; `generation/_column_streams.py:344-373` | no |
| column loop over a table | 3 | `generation/stream/_whole_column.py:78` (LEG and the held stage); `generation/_pinned_execute.py:250`; `generation/stream/_batches.py:86` | no |
| Faker name to provider binding | 2 forms, 5 call sites | the `word` fallback, written twice: `generation/synthesize.py:490-491`, `generation/_column_streams.py:266-267`. The locked resolver `resolve_pool_provider` (`internal/faker_setup.py:547`), called from `generation/_faker_pool.py:277`, `generation/_admission.py:197`, `generation/_bounds.py:146` | the three resolver callers yes; the two per-row sites no |
| pool builder | 2 systems | `generation/_faker_pool.py:246` (Faker types); `generation/pool/_builder.py` (`PoolBuilder`, registry providers) | no, by a stated choice (`generation/_faker_pool.py:6-17`) |

Summary: of 16 kinds of work, 5 have one implementation, 8 have two or three, `reference` shares one function with an extra branch on the core, the per-row Faker binding is written twice beside one shared resolver, and the pool has two builders.

Should one shared implementation per kind come first? Yes, in a narrow form, after G0 and before the speed levers:

- The model already exists. `sequence`, `constant` and `distribution` have one stream class, and the legacy function calls `next_batch(0, n)` on it. GEN-ONE-DRAW does the same for `categorical`, `lookup`, per-row Faker, the pooled pick, the provider draws and the null mask. LEG, PIN and the held stage become callers.
- Reason. Every lever in section 4 edits a draw. With two or three copies, each lever is built on the core and the other copies stay slow, or it is built twice and can diverge. The PIN and LEG columns hold 57 gap cells for this reason alone.
- It is not a new abstraction. No new protocol or registry: the `ColumnStream` protocol exists (`generation/_column_streams.py:85`).
- It is byte-safe only if each legacy copy equals its stream today. The module text says so (`generation/_column_streams.py:5-7`). That is to be proven against G0 per kind (R16). A kind whose two copies differ on main keeps both, and the difference is recorded.
- Out of its scope: merging the two pool builders (a larger design, and the mask side uses `PoolBuilder`), the three column loops (GEN-PER-COLUMN-REST owns the legacy loop), and the pinned resolver and refusals (they stay; R7).
- The two per-row sites that repeat the `word` fallback should call one function. The three callers of `resolve_pool_provider` already share one and stay as they are, so the locked pool resolution does not change. That is a small slice of GEN-ONE-DRAW.

The mask side has a separate audit of per-route copies. The two should be read together before either builds a shared layer, because the Faker pool sampler and `PoolBuilder` are shared between mask and generate.

## 8. The old plan branches

`origin` has eleven `plan/gen-*` branches besides this one (the brief counted ten). The summary below came from a delegated read of the eleven plans.

| Branch | State on main | Still valid for speed | Stale |
|---|---|---|---|
| `plan/gen-stream-all` | shipped (S1a to S4b) | the measured numbers in 2.2; the pool rule P = min(rows, 10,000); the never-pool list (clock types, identifiers) bounds L6 | its floor now covers only the 18 group types; anchors; numbers are from Faker 40.23.0 |
| `plan/gen-nonfaker-draws` | shipped | the row-addressed PCG64 word stream as the model for a seekable draw | "needs GEN-VECTOR-STREAMS S1": done |
| `plan/gen-per-column` (rev 4) | partly shipped (S0a, S0b, S1, S2a) | S3 row-batch `derived`, S4 per-parent aggregate, S5 delete LEG; its statement that S2 changes bytes (R16) | file-size notes, anchors, route names that were never built |
| `plan/gen-unique-stream` | not shipped | the offset-checked seen set and the summed seen-set budget | anchors; it predates S2a; its sample-at-open design must be checked against R1; the two-phase parallel draw is a non-goal of that plan |
| `plan/gen-providers` | shipped | the draw path table by capability; bundles built once per table | "provider is declined by the core" |
| `plan/gen-types` | shipped (E1 to E4) | the zipf table built once per stream, for row 24qb | "lookup is declined by the core" |
| `plan/gen-unique` | shipped | the duplicate rates that justify the pool opt-outs (R17) | none for speed |
| `plan/gen-strict` | shipped | the memory floor prices a LEG column at one pointer per row; L12 must move that pricing | none for speed |
| `plan/gen-num-shape`, `plan/gen-fit-shape` | shipped | none; both note that no compiled statistical sampler exists (L10) | "statistical never streams" |
| `plan/gen-formula-seq` | shipped | the pandas hop in the referenced-formula post-pass (L11) | none for speed |

GEN-UNIQUE-STREAM has no approval on record: the branch holds revision 1 with no review, and the CLI roadmap has no row or decision entry for it.

## 9. Order of work

Proof first, then one draw per kind, then byte-safe levers by gain over effort, then the gated levers. "Target" is the fast-cell count if the row lands and proves its bytes. It is a goal, not a result.

| Step | Row | Why here | Target fast cells | D cells |
|---|---|---|---|---|
| 0 | today | | 26 of 192 | 34 |
| 1 | GEN-BOUNDARY-CORPUS (G0) | every later step needs it | 26 | 34 |
| 2 | GEN-ONE-DRAW | each later lever is then built once; PIN and LEG follow the streams | 26 | 34 |
| 3 | GEN-ARROW-HANDOFF S1, S2 | small; a `sequence` key is in nearly every FK job | 34 | 34 |
| 4 | GEN-VECTOR-DRAWS, `random` and `sequential` reference | small | 38 | 34 |
| 5 | GEN-VECTOR-DRAWS, `categorical`, `lookup`, weighted reference | needs the new replay primitive (R14) | 44 | 34 |
| 6 | GEN-ROW-PARALLEL, spike then build | moves no cell; the only lever for per-row Faker that needs no version key | 44 | 34 |
| 7 | GEN-PER-COLUMN-REST S2b to S4 | ends most plan-level fallbacks | 44 | 4 |
| 8 | GEN-ARROW-HANDOFF S3 (`anchor_via`) | needs step 7 | 46 | 4 |
| 9 | KEYED-ID-NATIVE | shared with the mask side | 49 | 4 |
| 10 | GEN-EXPR-ENGINE | large gain, large size, waits on EXPR-ENGINE | 63 | 4 |
| 11 | GEN-UNIQUE-STREAM | route gain | 65 | 0 |
| 12 | GEN-COMPOSITE-STREAM | | 67 | 0 |
| 13 | GEN-VECTOR-DRAWS, statistical option A | needs step 5 | 69 | 0 |
| | PIN cells that followed the streams through step 2 | counted once, here | 76 | 0 |
| 14 | BEHAVIOR-VERSION (0.1.1 row, not planned) | prerequisite of step 15; moves no cell | 76 | 0 |
| 15 | GEN-POOL-WIDEN | largest gain per column; only for a config that sets the key | 78 | 0 |
| 16 | GEN-PER-COLUMN-REST S5: delete LEG | conditional: only if every held case proved equal bytes. Otherwise LEG stays as the 0.1.0 path | LEG column ends | 0 |

Target at the end, by column: STR 29 of 48, RES 29 of 48, PIN 12 of 48 with 26 refused by design. What stays off the fast list on the core: per-row Faker that does not pool (rows 15 to 19), the custom callback (25), the held forms (11, 29, 30, 31, 34, 37, 38, 48), and the light loops that remain (2, 8, 9, 32, 39). Row 23 counts as fast only for a config that sets the version key.

File overlap. Steps 2 to 5 all edit `generation/_column_streams.py` and `generation/stream/_batches.py`: one writer, one after the other. Step 7 edits `generation/stream/_column_plan.py`, `_table_stage.py` and `_held_table.py` and rebases on them. Step 6 adds a module and can run beside step 7, not beside steps 2 to 5. Steps 7 and 11 edit the admission lists and run one after the other.

## 10. Reuse inventory

| Need | What exists | Where |
|---|---|---|
| Route digests for generation | IPC digests recorded on main, core and legacy fixtures | `tests/unit/generation/stream/test_route_digests.py:138`, `:205`, `:346` |
| Boundary baseline, diff budget, checker | the routing plan's C0 design; the `run_pipeline` baseline it extends | `tests/unit/execution/_r3_scenarios.py`; `scripts/check_boundary_diff.py` (planned) |
| One stream per kind | `ColumnStream` and the three kinds that already share | `generation/_column_streams.py:85` |
| Arrow hand-over | `supports_array`, `next_array` | `generation/_column_streams.py:378-380` |
| Replay of CPython `choice` | `replay_randbelow`, `replay_ok` | `generation/kinds/_mt_replay.py` |
| Replay of `random()` doubles | does not exist | new, in GEN-VECTOR-DRAWS |
| Pool certification | the determinism harness and its output lock | `scripts/faker-determinism/` |
| Held-column split | `plan_table_columns`, `held_batches` | `generation/stream/_column_plan.py:85`, `generation/stream/_held_table.py:86` |
| Behavior version key | does not exist; row BEHAVIOR-VERSION | `CLI:docs/roadmap/releases-1x.md` |

## 11. Acceptance tests and hostile corpus

For this file: none, it ships no code. For G0, written before it is built:

1. Every scenario of section 3 exists and passes on main with no `src/` change.
2. Each scenario gives one digest at every batch layout it runs.
3. Seeded change: swap two draws in one stream on a scratch branch. At least one scenario fails, and the checker names it.
4. Seeded change: change one decline code. The route field differs and the digest does not.
5. The corpus runs on the Linux test machine and on the Mac. A scenario that differs by CPU on main is recorded per CPU and listed (R19).
6. Hostile corpus: the cases of section 3, second group.
7. Every record holds its observed route. Seeded check: a comparison helper given two runs with the same observed route fails.

For every later slice: an empty digest budget if marked byte-safe; route evidence for each speed claim; one the Linux test machine bench at 1M and 10M rows against the pinned main head as acceptance evidence, with every run reported. No sweep.

## 12. Slices and placement

This catalog has one slice: this file. G0 is the first build slice and gets its own short plan. The other slices belong to the row plans.

Placement, for G0 (the only files this catalog places):

| File | Where | Why there | Slice |
|---|---|---|---|
| generation corpus scenarios and records | `tests/unit/generation/boundary/` (new sub-package) | `tests/unit/generation/` has 53 entries, so a new flat module does not go there; CODEMAP sends generation tests to `tests/unit/generation/` | G0 |
| digest helper | reuse `tests/unit/generation/stream/test_route_digests.py` helpers, moved to a shared test module if two packages need them | no second digest mechanism | G0 |
| checker and budget | `scripts/check_boundary_diff.py` and its budget data, shared with routing C0 | one checker | routing C0 or G0, whichever is first |
| `CODEMAP.md` row | "Where Things Go": a change to what generation returns is recorded in `tests/unit/generation/boundary/` | so the next change finds it | G0 |

No `src/` file is placed by this catalog. GEN-ONE-DRAW adds no module; it removes copies.

## 13. Pre-mortem

| Risk | Sign | Answer |
|---|---|---|
| A slice marked byte-safe changes the corpus | the checker fails | Stop the slice. Fix it, or move it behind the version key |
| The corpus misses a case and a change slips through | a golden or the output lock fails later, or QA finds it | Add the scenario on main first, then redo the slice's proof. The 48-row group and the hostile group are the floor, not the limit |
| GEN-ONE-DRAW finds legacy and stream copies that differ on main | G0 records two digests for one config | Keep both copies for that kind and list it; do not pick one |
| BEHAVIOR-VERSION slips and pool widening slips with it | no plan for the row when step 13 ends | Plan it early (OQ-6). Until then GEN-ROW-PARALLEL is the answer for per-row Faker |
| Worker processes cost more than they save | the spike shows less than 3 times on 8 workers | Drop the row at the spike |
| LEG can never be deleted | one held case fails its proof | LEG stays as the 0.1.0 path for that case; the row plan prices keeping two routes |
| Gains are estimates | a slice bench shows no gain | The slice does not merge on speed grounds; section 4 is corrected |

## 14. Frozen contracts and compatibility

- Output for the same seed is a compatibility surface once 1.0 freezes (`docs/compatibility-contract.md`). No lever changes it for a config without a version key. L6, L7, L10 option B and L15 ship only as a new behavior version, with new records beside the 0.1.0 ones.
- A held case whose stream bytes differ from LEG keeps LEG with no version key. LEG is then the 0.1.0 path and is not deleted.
- The pool label strings `faker_pool_build` and `faker_pool_selection` (`generators/derivation.py:221`) do not change.
- `quality_metrics["generation_route"]` and the `gen_legacy_*` reason codes are read by the CLI generation card. Rows may change which codes appear; none renames one.
- This file changes no contract.

## 15. Out of scope

- The mask side, and a shared layer between mask and generate pools.
- The design of BEHAVIOR-VERSION.
- New generation features (COPULA, EDGE-CASES, distribution families).
- A fast path for the held relational forms (repair, fitted fan-out, self-reference, pairs).
- Sweeps and published numbers.

## 16. Maintainer questions

Decided: byte-changing levers land after 0.1.0 behind BEHAVIOR-VERSION (decided 2026-12-10, final).

| # | Question | Recommended answer |
|---|---|---|
| OQ-1 | Pool the 18 group types under the 50,000-row floor (L7)? | No. It changes bytes, gains at most 5 times on tables that take seconds, and adds duplicates |
| OQ-2 | Build GEN-ONE-DRAW before the speed levers? | Yes. 8 of 16 kinds of work have two or three copies, and 57 gap cells sit on the LEG and PIN copies |
| OQ-3 | The statistical draw: exact replay, or a new generator behind the key? | Replay first. The new generator only if a bench after the replay shows fitted generation is still the slow part of a real job |
| OQ-4 | Pinned mode refuses 26 cells by design. Count them as gaps? | No. Revisit when the platform is unparked |
| OQ-5 | GEN-ROW-PARALLEL: accept the worker memory, and keep custom providers on one process? | Yes, with the worker count from the run's thread budget and a spike gate of 3 times on 8 workers |
| OQ-6 | Plan BEHAVIOR-VERSION now, ahead of its 0.1.1 slot? | Yes, plan only. It gates the largest gain here |
| OQ-7 | Add the seven new rows to the roadmap as 1.x NOT STARTED, GEN-POOL-WIDEN after BEHAVIOR-VERSION, GEN-POOL-CACHE as a candidate? | Yes |
| OQ-8 | One boundary checker for routing and generation? | Yes. Whichever of routing C0 and G0 merges first ships it |

## 17. Enumerations

### Exit paths

- A column the core declines: the plan runs on LEG, or the column is held (`generation/_streamed.py:339`).
- A provider draw that fails: one fixed-text `GenerationError` (`generation/kinds/_provider.py:126-150`).
- A declared cast that fails: refusal at the first failing cell (`generation/stream/_batches.py:136-139`).
- A parent lookup: a missing key and a matched null value raise different errors (`generation/_grouped_windowed_generators.py:108`).
- A budget breach mid-run: the sink transaction aborts (`generation/_streamed.py:1-20`).
- A pinned refusal at compile or at execute (`generation/_pinned_compile.py:46-84`).

### Routes

- STR: `generation/_plan_entry.py:301`.
- RES: `generation/_plan_entry.py:220`.
- LEG: `generation/_streamed.py:465`.
- PIN: `generation/_pinned_execute.py:203`.
- Not counted: the window read (`generation/window.py:321`) and the mixed route's job-level decline.

### FK shapes

- Child draws a parent key: `random`, `sequential`, `weighted` (rows 26 to 28).
- Positive per-parent bounds with repair, fitted fan-out, self-reference (rows 29 to 31).
- Unique child key, random and sequential, and a `unique_together` pair (rows 32 to 34).
- Child copies a parent attribute: `inherit` (35); a date anchored through the key (40); a per-parent aggregate (45).
- A held key read by a child (a plan-level fallback, section 2).

### Fields

- Config keys that pick a path: `type`, `faker_type`, `locale`, `pooled`, `unique`, `unique_together`, `null_probability`, `determinism`, `distribution`, `condition_on`, `anchor_via`, `output_type`, `field`, `references`.
- Run-record fields that report the path: `quality_metrics["generation_route"]`, the decline records and their `gen_legacy_*` codes.
- Corpus record fields (G0): table digest, schema, row count, warnings, error code, route.

### Output surfaces

- The generated values (bytes for the same seed) and their Arrow schema.
- The generation card in the CLI and the run record route fields.
- Quality warnings raised during generation.
- Refusal codes.

## 18. Class table

| # | Class | Applies to | Structure that closes it | Sentry or property test | Mutation that must turn it red |
|---|---|---|---|---|---|
| 1 | Value-bearing output | G0: the corpus records | records hold digests, schemas, codes and names only, never a cell value | a test that no record field holds a generated value | write one cell into a record: the test fails |
| 2 | Cleanup on an exit path | N/A: no code here. GEN-ROW-PARALLEL must plan worker shutdown on every exit | the row plan | named in that plan | N/A: no code in this slice |
| 3 | State machine and concurrency | N/A: no code here. GEN-ROW-PARALLEL adds processes; stateful providers and clock-reading types stay on one (R3) | the row plan | the stateful-provider and `date_between` scenarios | N/A: no code in this slice |
| 4 | Route parity and silent fallback | every lever | the boundary corpus and its diff budget; every fallback keeps a registered `gen_legacy_*` code | the corpus on each entry and batch layout | swap two draws in a stream: a scenario fails (section 11, item 3) |
| 5 | Referential integrity | L1, L2, L5, L13 | the key collector stays the one source of parent keys, in insertion order | the reference and lookup scenarios | sort the collected keys: the digest changes |
| 6 | Untrusted producer | N/A: no new parser or child process here. GEN-ROW-PARALLEL and GEN-POOL-CACHE each add one and must plan it | the row plan | named in that plan | N/A: no code in this slice |
| 7 | Check then use on a path (TOCTOU) | N/A: no path is opened here. GEN-POOL-CACHE must key its file by every input, the pool size included (R13) | the row plan | the pool-size scenario | N/A: no code in this slice |
| 8 | Weak tests and overclaimed evidence | the whole catalog | no sameness claim is made from reading code; each is a requirement with a named test case (section 5); gains are marked rough | section 11 | accept a slice with no corpus run: the review rejects it |
| 9 | Behavior-preserving refactor drift | GEN-ONE-DRAW and every byte-safe lever | characterization first: G0 lands on main before any draw is edited | an empty digest budget | change one legacy copy only: a LEG scenario fails |
| 10 | Frozen contract drift | L6, L7, L10 option B, L15 | the behavior version key: no key means 0.1.0 bytes; 0.1.0 records and `output_lock.json` are not regenerated | the output lock and the 0.1.0 corpus records | pool one more type with no version check: a 0.1.0 scenario fails |
