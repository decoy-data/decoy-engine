Status: plan

# Generate speed catalog: every provider and strategy on every generate route

Rules consulted: dev-rules `README.md`, `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md` (PLAN, Proportion), `performance.md`, `testing.md` (Test depth), `api-and-compatibility.md`, `reuse-first.md`, `proportionality.md`; engine `CODEMAP.md`, `docs/execution-backends.md` ("Generation"), `docs/records/2026-11-19-engine-speed-and-route-completeness.md`; vault `STRATEGY-ROUTE-MATRIX.md` (2026-12-02).

Owner: Cam. Author: planner (Architect role). Date: 2026-12-10. Base: engine `origin/main` `696a0b5c0` (0.28.14). Twin of the mask routing plan (`docs/plans/2026-12-10-routing-1x.md` on `origin/plan/routing-1x`). That plan is in redesign, so this catalog uses its table form only and none of its slice names.

Anchors: a path with no prefix is under `src/decoy_engine/`. `CLI:` is the CLI repo. Line numbers are at `696a0b5c0`.

Owner goal (2026-12-10): "Write down all the ways we can speed up each provider and strategy so the app is as fast as possible." Section 2 is the table that goal is measured against.

This is a catalog. It names levers, owner rows and an order. It does not plan a build. Each row gets its own plan before any code. No code and no test changes ship with this file.

## 1. Summary

- Generation has four bulk routes (section 2). 42 provider and strategy rows by 4 routes is 168 cells.
- Today 46 cells are fast, 74 run Python per row, 26 push the plan off the core, and 22 are refused in pinned mode.
- No generation column runs a Rust kernel of its own. "Fast" here means an Arrow or NumPy array per batch, a pool pick, or one C call per batch. The Rust selection experiment for generation (FR3) measured slower than NumPy and was shelved (`docs/execution-backends.md` "Generation"). Rust is proposed only where the work is a keyed hash or an expression, not a draw.
- Four existing roadmap rows own most of the 122 gap cells (GEN-PER-COLUMN-REST, GEN-EXPR-ENGINE, GEN-VECTOR-DRAWS, KEYED-ID-NATIVE). This catalog proposes seven new rows for the rest.
- The largest gains: pool more Faker types, run per-row Faker on worker processes, move the expression kinds to DuckDB, finish per-column routing, and a keyed kernel for the nine identifiers.
- Three rows hold levers that change output for the same seed: GEN-POOL-WIDEN (pool widening and the floor), the pooled part of GEN-COMPOSITE-STREAM, and option B of the statistical draw. Each is a named behavior change (section 3). Every other lever is expected to keep bytes, and each slice has to prove it.

## 2. Provider by route coverage

Rows are every generate kind in `ADMISSION_MATRIX` (`generation/_admission.py:84-123`, 16 kinds), split by the config that changes its draw path. The registry has 36 providers (`providers_v2.get_default_registry().known_providers()`): 17 pool, 3 computed, 9 keyed, 1 seeded batch and 6 composite. Faker 40.23.0 exposes 258 built-in types.

| Column | Route | How a job gets there | Anchor |
|---|---|---|---|
| STR | streamed core, bounded sink. This is the chunked route of generation: 65,536-row batches, bounded memory | a generate job whose sink is bounded and whose plan the core admits | `generation/_plan_entry.py:301`, `generation/_streamed.py:231` |
| RES | resident core. The same batches, kept in memory | the generate step of a full-frame job and of the mixed route | `generation/_plan_entry.py:220`, `execution/_pipeline_generate_mask.py:142`, `execution/_pipeline_mixed_route.py:83` |
| LEG | legacy whole-table route. Every column is a Python list | a plan with a declined column that the held allowlist does not cover | `generation/_streamed.py:339`, `:465`, `generation/stream/_column_plan.py:98` |
| PIN | pinned execution. Each column runs the legacy column function | `execute_pinned` | `generation/_pinned_execute.py:203`, `:226` |

STR and RES run the same streams, so their cells are equal by construction (`generation/_streamed.py:1-8`).

Cell codes. **V**: an Arrow or NumPy array per batch, no Python object per row. **P**: a value pool built once, then a NumPy index and an Arrow take. **C**: one C call per batch that returns a Python list (`random.choices`, the Mersenne Twister replay). **Py**: Python work for every row. **H**: held. The column runs its Python function once over the table while the other columns stream. **D**: the column declines the core and the plan runs on LEG. **X**: refused with a coded error. V, P and C are fast. An arrow names the row that owns the gap.

| # | Provider or strategy | STR | RES | LEG | PIN | Anchor |
|---|---|---|---|---|---|---|
| 1 | `sequence` | V | V | Py → GEN-PER-COLUMN-REST S5 | Py → GEN-PIN-CORE | [g1] |
| 2 | `sequence` read as a join key, a sibling or a cast source | Py → GEN-ARROW-HANDOFF | Py → GEN-ARROW-HANDOFF | Py → GEN-PER-COLUMN-REST S5 | Py → GEN-PIN-CORE | [g2] |
| 3 | `constant` | V | V | C | C | [g3] |
| 4 | `distribution` (uniform) | V | V | C | C | [g4] |
| 5 | `categorical` | C | C | C | C | [g5] |
| 6 | `categorical` with `condition_on` | H → GEN-PER-COLUMN-REST | H → GEN-PER-COLUMN-REST | Py → GEN-PER-COLUMN-REST S5 | Py → GEN-PIN-CORE | [g6] |
| 7 | `categorical`, `unique: true` | H → GEN-UNIQUE-STREAM | H → GEN-UNIQUE-STREAM | C | C | [g7] |
| 8 | `lookup` | C | C | C | X → PIN-SCOPE | [g5] |
| 9 | `faker`, computed draw (`uuid4`, `random_int`, `random_element`) | V | V | C | X → PIN-SCOPE | [g8] |
| 10 | `faker`, pooled, the ten legacy types, any locale | P | P | P | X → PIN-SCOPE | [g9] |
| 11 | `faker`, pooled, a certified type and locale pair (47 types, 5 locales) | P | P | P | X → PIN-SCOPE | [g9] |
| 12 | `faker`, one of the 18 group types under 50,000 rows | Py → GEN-POOL-WIDEN | Py → GEN-POOL-WIDEN | Py → GEN-POOL-WIDEN | X → PIN-SCOPE | [g10] |
| 13 | `faker`, any other built-in type, an uncertified locale or a locale list | Py → GEN-POOL-WIDEN, GEN-ROW-PARALLEL | Py → GEN-POOL-WIDEN, GEN-ROW-PARALLEL | Py → GEN-PER-COLUMN-REST S5 | X → PIN-SCOPE | [g11] |
| 14 | `faker`, join key of a group type, or `pooled: false` | Py → GEN-ROW-PARALLEL | Py → GEN-ROW-PARALLEL | Py → GEN-PER-COLUMN-REST S5 | X → PIN-SCOPE | [g10] |
| 15 | `faker`, `unique: true` | H → GEN-UNIQUE-STREAM, GEN-ROW-PARALLEL | H → GEN-UNIQUE-STREAM, GEN-ROW-PARALLEL | Py → GEN-PER-COLUMN-REST S5 | X → PIN-SCOPE | [g7] |
| 16 | `faker`, custom provider | D → GEN-PER-COLUMN-REST, GEN-ROW-PARALLEL | D → GEN-PER-COLUMN-REST, GEN-ROW-PARALLEL | Py → GEN-PER-COLUMN-REST S5 | X → PIN-SCOPE | [g12] |
| 17 | `provider`, pool (17 providers) | P | P | P | X → PIN-SCOPE | [g13] |
| 18 | `provider`, computed (`uuid`, `random_int_range`, `random_choice`) | C | C | C | X → PIN-SCOPE | [g13] |
| 19 | `provider`, keyed identifier (9 providers) | Py → KEYED-ID-NATIVE | Py → KEYED-ID-NATIVE | Py → KEYED-ID-NATIVE | X → PIN-SCOPE | [g14] |
| 20 | `provider`, seeded batch (`address_full`) | D → GEN-PER-COLUMN-REST, GEN-COMPOSITE-STREAM | D → GEN-PER-COLUMN-REST, GEN-COMPOSITE-STREAM | Py → GEN-PER-COLUMN-REST S5 | X → PIN-SCOPE | [g15] |
| 21 | `provider`, composite group (6 composites) | D → GEN-PER-COLUMN-REST, GEN-COMPOSITE-STREAM | D → GEN-PER-COLUMN-REST, GEN-COMPOSITE-STREAM | Py → GEN-PER-COLUMN-REST S5 | X → PIN-SCOPE | [g15] |
| 22 | `provider`, custom callback | D → GEN-PER-COLUMN-REST | D → GEN-PER-COLUMN-REST | Py → GEN-PER-COLUMN-REST S5 | X → PIN-SCOPE | [g15] |
| 23 | `reference`, `random` | C | C | Py → GEN-PER-COLUMN-REST S5 | Py → GEN-PIN-CORE | [g16] |
| 24 | `reference`, `sequential` | Py → GEN-VECTOR-DRAWS | Py → GEN-VECTOR-DRAWS | Py → GEN-PER-COLUMN-REST S5 | Py → GEN-PIN-CORE | [g16] |
| 25 | `reference`, `weighted` | C | C | C | C | [g16] |
| 26 | `reference` with `min_per_parent` or `max_per_parent` | D → GEN-PER-COLUMN-REST | D → GEN-PER-COLUMN-REST | Py → GEN-PER-COLUMN-REST S5 | Py → GEN-PIN-CORE | [g17] |
| 27 | `reference`, `distribution: fitted` | D → GEN-PER-COLUMN-REST | D → GEN-PER-COLUMN-REST | Py → GEN-PER-COLUMN-REST S5 | Py → GEN-PIN-CORE | [g17] |
| 28 | `reference` to its own table | D → GEN-PER-COLUMN-REST | D → GEN-PER-COLUMN-REST | Py → GEN-PER-COLUMN-REST S5 | X → PIN-SCOPE | [g17] |
| 29 | `reference`, `unique: true` | D → GEN-UNIQUE-STREAM | D → GEN-UNIQUE-STREAM | C | C | [g7] |
| 30 | `unique_together` pair | D → GEN-PER-COLUMN-REST | D → GEN-PER-COLUMN-REST | Py → GEN-PER-COLUMN-REST S5 | X → PIN-SCOPE | [g7] |
| 31 | `inherit` | Py → GEN-ARROW-HANDOFF | Py → GEN-ARROW-HANDOFF | Py → GEN-PER-COLUMN-REST S5 | X → PIN-SCOPE | [g18] |
| 32 | `statistical`, pinned snapshot with a `cell_format` | Py → GEN-VECTOR-DRAWS | Py → GEN-VECTOR-DRAWS | Py → GEN-PER-COLUMN-REST S5 | Py → GEN-PIN-CORE | [g19] |
| 33 | `statistical`, no `cell_format` or not pinned | D → GEN-PER-COLUMN-REST | D → GEN-PER-COLUMN-REST | Py → GEN-PER-COLUMN-REST S5 | Py → GEN-PIN-CORE | [g19] |
| 34 | `windowed_date`, anchor in the same table | V | V | V | V | [g20] |
| 35 | `windowed_date` with `anchor_via` | D → GEN-PER-COLUMN-REST, GEN-ARROW-HANDOFF | D → GEN-PER-COLUMN-REST, GEN-ARROW-HANDOFF | Py → GEN-PER-COLUMN-REST S5 | X → PIN-SCOPE | [g20] |
| 36 | `formula` | H → GEN-EXPR-ENGINE | H → GEN-EXPR-ENGINE | Py → GEN-PER-COLUMN-REST S5 | X → PIN-SCOPE | [g21] |
| 37 | `derived` | H → GEN-EXPR-ENGINE | H → GEN-EXPR-ENGINE | Py → GEN-PER-COLUMN-REST S5 | Py → GEN-PIN-CORE | [g21] |
| 38 | `derived_aggregate`, same table | H → GEN-EXPR-ENGINE | H → GEN-EXPR-ENGINE | Py → GEN-PER-COLUMN-REST S5 | Py → GEN-PIN-CORE | [g21] |
| 39 | `derived_aggregate`, per parent | D → GEN-PER-COLUMN-REST, GEN-EXPR-ENGINE | D → GEN-PER-COLUMN-REST, GEN-EXPR-ENGINE | Py → GEN-PER-COLUMN-REST S5 | X → PIN-SCOPE | [g21] |
| 40 | `grouped_series` | H → GEN-EXPR-ENGINE | H → GEN-EXPR-ENGINE | Py → GEN-PER-COLUMN-REST S5 | Py → GEN-PIN-CORE | [g21] |
| 41 | `group_key` | H → GEN-EXPR-ENGINE | H → GEN-EXPR-ENGINE | Py → GEN-PER-COLUMN-REST S5 | Py → GEN-PIN-CORE | [g21] |
| 42 | any kind with `determinism: fresh` | D → GEN-PER-COLUMN-REST | D → GEN-PER-COLUMN-REST | Py → GEN-PER-COLUMN-REST S5 | X → PIN-SCOPE | [g22] |

Anchors:

| Key | Where | What it shows |
|---|---|---|
| g1 | `generation/_column_streams.py:154-217`, `generation/synthesize.py:386` | the array branch needs the row count; the legacy and pinned callers pass none, so they loop |
| g2 | `generation/stream/_batches.py:67-84` | a key collector, a sibling read, a declared cast or a kept column forces the Python list |
| g3 | `generation/kinds/_constant.py:38` | array path; the legacy call is `next_batch(0, n)` |
| g4 | `generation/kinds/_parametric.py:61` | one NumPy generator, array path |
| g5 | `generation/_column_streams.py:219-243` | `random.choices(k=batch)` on one persistent generator |
| g6 | `generation/_admission.py:521-523`, `generation/stream/_column_plan.py:46-56` | declined, on the held list |
| g7 | `generation/_admission.py:512-516`, `generation/_unique.py:54`, `:101`, `:115`, `:149` | unique draws; `reference` is not a held kind, so a unique reference and a pair send the plan to LEG |
| g8 | `generation/stream/_computed_draw.py:54` | one PCG64 word stream, row addressed, array path |
| g9 | `generation/_faker_pool.py:73-86`, `:144`, `generation/pool/_eligible.py:13` | the ten legacy types and the 221 certified pairs |
| g10 | `generation/_faker_pool.py:101`, `:125-141`, `generation/pool/_eligible.py:239-260` | the 50,000-row floor and the join-key opt-out for the 18 group types |
| g11 | `generation/_column_streams.py:246-276` | `seed_instance` and one provider call per row |
| g12 | `generation/_admission.py:542-546`, `generation/stream/_column_plan.py:98` (rule B) | a custom Faker provider is declined and never held |
| g13 | `generation/stream/_provider.py:57-66`, `:94-98`, `:116-123` | pool and computed draws; every value passes `as_text` in a Python list |
| g14 | `generation/stream/_provider.py:68-83` | one `adapter.generate` call per row |
| g15 | `generation/stream/_provider.py:101-113`, `generation/kinds/_provider.py:57-67` | composite, custom callback and seeded batch decline the core |
| g16 | `generation/_column_streams.py:298-335`, `generation/relational/_cardinality.py:123-146`, `generation/kinds/_mt_replay.py:1-9`, `generation/_synthesize_derived.py:231` | the core replays `choice`; the legacy call draws one `choice` per row; `sequential` is a list loop |
| g17 | `generation/_admission.py:378-403` | repair, fitted fan-out and self-reference decline |
| g18 | `generation/relational/_inherit_stream.py:141-165`, `generation/relational/_parent_lookup.py:94` | a dict probe per row |
| g19 | `generation/statistical/_stream.py:31-55`, `generation/statistical/_sample.py:439`, `:473` | each row reseeds one `random.Random` |
| g20 | `generation/_column_streams.py:89-122`, `generation/_admission.py:405-425` | batched derive since GEN-WINDOWED-BATCH; `anchor_via` declines |
| g21 | `generation/_synthesize_derived.py:35`, `:66`, `generation/stream/_held_table.py:86`, `generation/stream/_column_plan.py:98` | held kinds; a per-parent aggregate sends the plan to LEG (rule C) |
| g22 | `generation/_admission.py:510-511` | `determinism: fresh` declines |

Notes on the table:

- `null_probability` is a wrapper, not a row. It keeps the array path of the stream under it (`generation/_column_streams.py:338-378`).
- A fast cell holds for the admitted config. Row 2 is the common exception: a `sequence` primary key that a child reads loses its array path.
- A held table keeps every streamed batch in memory until its held columns are done (`generation/stream/_held_table.py:86-92`). So one H column removes the bounded-memory property of STR for that table. GEN-PER-COLUMN-REST owns this.
- The pinned refusals are by design (`generation/_pinned_compile.py:46-84`): pinned mode has no Faker, provider, lookup, formula or inherit. PIN-SCOPE is owner question OQ-5, not a build row.
- The mixed route adds a job-level gap that is not a cell: it declines when a generated table has a null or zero rows. The routing plan names MIXED-ARROW-ECHO for it.
- The window read (`generation/window.py:321`) is a random-access read for previews, not a bulk route. It refuses every column that is not row addressed (`generation/_window_admission.py:445-505`). It is out of the count. GEN-ROW-PARALLEL and the window read need the same property, so work on one helps the other.

### 2.1 Count

| | Cells |
|---|---|
| Total (42 rows by 4 routes) | 168 |
| Fast today | 46 (V 12, P 9, C 25) |
| Python per row today | 74 (Py 58, H 16) |
| Declines the core today (D) | 26 |
| Refused in pinned mode (X) | 22 |

Fast today by column: STR 13, RES 13, LEG 13, PIN 7.

Gap cells by owner (a cell with two owners counts for both): GEN-PER-COLUMN-REST 53 (26 on STR and RES, 27 LEG cells that end when slice S5 deletes the legacy route), PIN-SCOPE 22, GEN-PIN-CORE 13, GEN-EXPR-ENGINE 12, GEN-ROW-PARALLEL 8, GEN-ARROW-HANDOFF 6, GEN-UNIQUE-STREAM 6, GEN-POOL-WIDEN 5, GEN-COMPOSITE-STREAM 4, GEN-VECTOR-DRAWS 4, KEYED-ID-NATIVE 3.

### 2.2 Throughput facts, checked against the records

Not measured again for this catalog. Benchmarks wait until the speed work is done (owner 2026-12-10).

| Fact | Value | Source |
|---|---|---|
| Per-row Faker | about 9k to 18k rows/s | `generation/_faker_pool.py:3-5` |
| Per-row `email` | about 8,600 rows/s, about 20 minutes for 10M rows | plan `2026-11-22-gen-stream-all.md` section 1 (branch `origin/plan/gen-stream-all`), Dell |
| Per-row `phone_number`, keyed `npi` | about 65k and 80k rows/s | same |
| Pooled `first_name` to Parquet | 6.9M rows/s at 10M rows | same |
| Pool pick as a Python list, as an Arrow take | 48 ns and 12.6 ns per row | same |
| Pure generation before GEN-WINDOWED-BATCH | 14k to 15k rows/s | `docs/records/2026-10-18-f4a-gen-capacity.md` |
| Mixed generate and mask | 174k to 176k rows/s | `docs/records/2026-10-17-f4-mixed-capacity.md` |

The brief gave "pooled Faker about 2.2M rows/s, per-row 10k to 23k". The per-row band agrees with the records. No record on main holds a 2.2M figure. The recorded pooled figure is 6.9M rows/s, on the Dell, for one column to Parquet. The ratio between pooled and per-row is 100 times or more in every record, and that ratio is what the order in section 6 uses.

## 3. Speed levers

Gains are estimates from the code form and the records in 2.2. They are not measurements. "Same seed" means the same config, seed and engine version give the same output bytes.

| # | Lever | Rows it helps | What changes | Estimated gain | Same-seed risk |
|---|---|---|---|---|---|
| L1 | Readers take Arrow. The key collector, the sibling read, the declared cast and the kept-column tap read an array, so the stream keeps `next_array` | 2, and every V or P column that is a join key or a cast source | `generation/stream/_batches.py:67-84`; `KeyPool` holds an Arrow array | 5 to 30 times on that column (a Python loop against `arange`) | None expected. The module states that both paths give the same values (`generation/stream/_batches.py:16-17`). Proof: route digests |
| L2 | Reference draws as indices. `replay_randbelow` already returns int64 indices; take them from an Arrow key array. `sequential` becomes `arange % n` and a take | 23, 24, 25 | `generation/_column_streams.py:298-335`, `generation/kinds/_mt_replay.py` | 3 to 10 times | None for `random` and `sequential`: the indices are the same. `weighted` needs a replay of `random()` doubles and `bisect`; if the replay cannot be proven it stays on `choices` |
| L3 | Categorical and lookup as a dictionary take, from the same replay of `choices` | 5, 8 | `generation/_column_streams.py:219-243` | 2 to 5 times. Low priority: `choices` is already one C call | None if the replay self-test passes (the `replay_ok` pattern). The roadmap text for GEN-VECTOR-DRAWS says these draws change bytes. That was written before the replay merged, and it no longer has to be true |
| L4 | Provider streams hand over arrays. The pool pick becomes an Arrow take; the computed stream keeps its array | 17, 18 | `generation/stream/_provider.py:57-66`, `:116-123` | 2 to 4 times (48 ns to about 13 ns per row) | None expected: same indices. `as_text` must give the same text for a non-string pool value; the slice checks every pool provider |
| L5 | Inherit and `anchor_via` as an Arrow lookup (`index_in` and a take) | 31, 35 | `generation/relational/_parent_lookup.py:94` | 3 to 10 times | None: values are copied. The repeated-key refusal must stay before the first batch |
| L6 | Pool more Faker types: certify more type and locale pairs with the determinism harness | 13 | `scripts/faker-determinism/`, `generation/pool/_eligible.py` (generated) | 100 times or more per column (per-row 8.6k to 65k rows/s against a pool pick) | **Changes output.** A newly pooled column goes from one draw per row to picks from 10,000 values. It also caps the column at 10,000 distinct values. Named change, one `Breaking:` line per batch of pairs |
| L7 | Lower the 50,000-row floor for the 18 group types. Proposed form: at or under 10,000 rows the column is the pool in build order (one seeded Faker, no pick, no cap on distinct values); the band from 10,001 to 49,999 rows is OQ-2 | 12 | `generation/_faker_pool.py:101`, `:108-123` | 2 to 5 times under 10,000 rows (no reseed per row); up to 100 times in the band if pooled | **Changes output** for every affected column. In the band it also adds duplicates, which is why the floor exists |
| L8 | Per-row Faker on worker processes. `PerRowFakerStream` seeds each row from its row number, so row ranges can be drawn in any process and joined in order | 13, 14, 15 (attempt 0), 16, 19, 32 | `generation/_column_streams.py:270-275` | Near the worker count on those columns: 8 to 20 times on the Dell | None by construction: a row's value depends only on its row number. Risks are elsewhere: custom providers must reach the worker, Faker's provider tables load once per process, and memory |
| L9 | Keyed kernel for the nine identifiers | 19 | `generation/stream/_provider.py:68-83` | 20 to 100 times (about 80k rows/s today) | None by design: the kernel must match the Python HMAC path on fixed vectors |
| L10 | Statistical draw. Option A: replay the per-row `random.Random` seed and first draws in a compiled batch, same bytes. Option B: a counter-based generator with `searchsorted` | 32 | `generation/statistical/_sample.py:439-548` | A: 5 to 10 times. B: 20 times or more | A: none if the replay matches. B: **changes output** for every fitted column, and is listed in `CLI:docs/roadmap/2.0-holding.md` as a re-baselined oracle |
| L11 | Expression kinds on DuckDB, `group_key` on the raw-hex kernel | 36 to 41 | `generation/_synthesize_derived.py:35`, `:66` | 20 to 100 times (Python per row today) | Risk of type and format drift, highest for `derived_aggregate` (object dtype, NaN to None). The oracle stays the rule; any difference is a named change |
| L12 | Hold every declined case per column, then delete LEG | all D cells, the LEG column | `generation/stream/_column_plan.py:46-71` | Per column: 2 to 30 times for the columns that get their stream back. Per job: bounded memory returns | S2a shipped with bytes unchanged for seven cases. The old plan expected pooled `faker`, `categorical` and `distribution` to differ between LEG and the core. That text predates the shared pool size rule, so it is unproven either way. Each new held case proves equality with the IPC route digests |
| L13 | Stream unique draws | 7, 15, 29 | `generation/_unique.py` | Route gain: the table is no longer held. Row 15 stays a retry loop | None per the old plan (attempt 0 equals the plain draw) |
| L14 | Composite groups and `address_full`. Batch the per-row derive of a composite with the keyed index kernel. Pool `address_full` | 20, 21 | `generation/kinds/_provider_group.py`, `generation/kinds/_provider.py:158-205` | 10 times or more | Composite: none if the batch derive equals the per-row derive (GEN-WINDOWED-BATCH S1 did this with bytes unchanged). `address_full` pooled: **changes output** and caps distinct values at 10,000 |
| L15 | Pinned execution on the core | every PIN cell that is Py | `generation/_pinned_execute.py:226-250` | Same as the STR column | None expected: the core makes the legacy draws. The pinned goldens prove it |
| L16 | Pool cache on disk, keyed by Faker version, type, locale, arguments and build seed | 10, 11, 17 | `generation/_faker_pool.py:246-300` | Saves the build (10,000 provider calls, about 1 s for `email`) on a repeat run. Small | None: the cached values are the built values. A stale cache is the risk, so the key holds every input |

Levers considered and not proposed:

- A Rust selection kernel for pool picks. Measured slower than NumPy (FR3). Stay.
- One Faker seed per block of rows in place of one per row. The provider call, not the reseed, is the cost for slow types (`email` is about 115 microseconds per row). Gain under 2 times, and it changes output.
- Sharing one pool between columns of the same type. It changes output (each column has its own build seed) for a saving of about 1 s per column.
- NumPy draws for `categorical` and `lookup` with a new generator. L3 gets the same speed with no byte change.

## 4. Owner rows

### 4.1 Existing roadmap rows

All are in `CLI:docs/roadmap/groups/generate.md` except KEYED-ID-NATIVE (`groups/mask.md`). All are 1.x and NOT STARTED with no plan.

| Row | Levers | Cells | Change this catalog asks for |
|---|---|---|---|
| GEN-PER-COLUMN-REST | L12 | 26 D cells, then the 27 LEG gap cells at S5 | Add the held-table memory gap and the `condition_on` sibling stream (row 6) to its scope |
| GEN-VECTOR-DRAWS | L2, L3, L10 | 24, 32 (4 cells), plus the C to V moves of 5, 8, 23, 25 | Rewrite its text: reference, categorical and lookup are expected to keep bytes through the replay. Only the statistical option B changes bytes |
| GEN-EXPR-ENGINE | L11 | 36 to 41 (12 cells) | None. It needs the row-batch slice of GEN-PER-COLUMN-REST first |
| KEYED-ID-NATIVE | L9 | 19 (3 cells) | None |
| 24qb (distribution families) | none | none | Not a speed row. Each new family must ship on the array path of `ParametricStream` |

### 4.2 Proposed new rows

| New row | Levers | Cells | Scope | Size |
|---|---|---|---|---|
| GEN-ARROW-HANDOFF | L1, L4, L5 | 2, 31, 35 (6 cells), plus the list to array moves of 17 and 18 | Readers and streams exchange Arrow arrays. No byte change | M, 3 slices |
| GEN-POOL-WIDEN | L6, L7 | 12, 13 (5 cells) | More certified pairs, and the floor decision. Named byte change | M, 2 slices plus one per batch of pairs |
| GEN-ROW-PARALLEL | L8 | moves no cell; speeds 13, 14, 15, 16, 19, 32 | Worker processes for row-addressed streams. Starts with a spike | M to L, spike then 2 slices |
| GEN-UNIQUE-STREAM | L13 | 7, 15, 29 (6 cells) | The plan exists on `origin/plan/gen-unique-stream`, revision 1. Re-anchor it | M, 3 slices |
| GEN-COMPOSITE-STREAM | L14 | 20, 21 (4 cells) | Composite groups and `address_full` on the core | M, 2 slices |
| GEN-PIN-CORE | L15 | 13 PIN cells | `execute_pinned` runs the core. Platform-facing, so low priority while the platform is parked | S to M, 1 slice |
| GEN-POOL-CACHE | L16 | none | A candidate, not a row, until a bench shows the pool build matters | S |

## 5. The old plan branches

| Branch | State on main | Speed ideas still valid | Stale |
|---|---|---|---|
| `plan/gen-stream-all` | shipped (S1a to S4b) | The measured numbers in 2.2. The pool rule P = min(rows, 10,000). The never-pool list (clock types, identifiers) bounds L6 | Its 50,000 floor now covers only the 18 group types. Its line anchors |
| `plan/gen-nonfaker-draws` | shipped | The row-addressed PCG64 word stream (`advance`) is the model for any new draw that must be seekable. Argument forms outside the contract still run per row and belong to row 13 | "Needs GEN-VECTOR-STREAMS S1": done |
| `plan/gen-per-column` (rev 4) | partly shipped (S0a, S0b, S1, S2a) | S3 row-batch `derived`, S4 per-parent aggregate fold, S5 delete LEG. All fold into GEN-PER-COLUMN-REST. Its warning that a moved column may change bytes folds into L12 | Its file-size notes and anchors. Its route names were never built |
| `plan/gen-unique-stream` | not shipped | All of it: `UniqueFakerDraw`, the sample-at-open streams, the summed seen-set budget, the two-phase parallel draw (attempt 0 in parallel, which is L8 for unique columns) | Anchors. It predates S2a, which now holds a unique column per column |
| `plan/gen-providers` | shipped | The draw path table by capability. Composite bundles built once per table are the base of L14 | "provider is declined by the core": no longer true |
| `plan/gen-types` | shipped (E1 to E4) | The zipf table built once per stream, for row 24qb | "lookup is declined by the core": no longer true |
| `plan/gen-unique` | shipped | The duplicate rates that justify the pool opt-out for unique and key columns (22% duplicate `email` at 200,000 rows). They bound L6 and L7 | none for speed |
| `plan/gen-strict` | shipped | The memory floor prices a LEG column at one pointer per row. L12 must move that pricing | none for speed |
| `plan/gen-num-shape`, `plan/gen-fit-shape` | shipped | None. Both note that no compiled statistical sampler exists, which is L10 | "statistical never streams": no longer true |
| `plan/gen-formula-seq` | shipped | The pandas hop in the referenced-formula post-pass is a target for L11 | none for speed |

The brief counted ten branches. `origin` has eleven `plan/gen-*` branches besides this one; all are in the table. `plan/gen-per-column` also holds a copy of the stream-all plan.

## 6. Order of work

Ordered by expected gain over effort, with the no-byte-change work first. "Fast" counts V, P and C cells. "D" counts cells that push a plan off the core.

| Step | Row and slices | Why here | Fast cells after | D cells after |
|---|---|---|---|---|
| 0 | today | | 46 of 168 | 26 |
| 1 | GEN-ARROW-HANDOFF S1, S2 (L1, L4, L5 for `inherit`) | Small, no byte change, and a `sequence` key is in nearly every FK job | 50 | 26 |
| 2 | GEN-VECTOR-DRAWS, reference slices (L2) | Small, no byte change | 52 | 26 |
| 3 | GEN-POOL-WIDEN (L6, L7) | Largest gain per column. A named byte change, so it lands before a freeze (OQ-1) | 55 | 26 |
| 4 | GEN-ROW-PARALLEL spike, then build (L8) | Moves no cell. It is the only lever for Faker types that can never pool | 55 | 26 |
| 5 | GEN-PER-COLUMN-REST S2b to S4 (L12) | Ends the plan-level fallback | 57 | 2 |
| 6 | GEN-ARROW-HANDOFF S3 (`anchor_via`) | Needs step 5 | 59 | 2 |
| 7 | KEYED-ID-NATIVE (L9) | Shared with the mask side | 62 | 2 |
| 8 | GEN-EXPR-ENGINE (L11) | Large gain, large size, waits on EXPR-ENGINE | 74 | 2 |
| 9 | GEN-UNIQUE-STREAM (L13) | Route gain | 78 | 0 |
| 10 | GEN-COMPOSITE-STREAM (L14) | | 82 | 0 |
| 11 | GEN-VECTOR-DRAWS, statistical slice (L10) | Option A first (OQ-3) | 84 | 0 |
| 12 | GEN-PIN-CORE (L15) | Platform is parked | 88 | 0 |
| 13 | GEN-PER-COLUMN-REST S5: delete LEG | The LEG column ends | 73 of 126 | 0 |

At the end, by column: STR 31 of 42, RES 31 of 42, PIN 11 of 42 with 22 refused by design. The 11 cells per core column that stay off the fast list are per-row Faker that cannot pool (rows 13, 14, 15, 16), the custom provider callback (22), and the held relational forms (26, 27, 28, 30, 33, 42). Step 4 speeds the first group without moving a cell. The held forms need their own designs and are named in section 12.

Steps 1, 2 and 4 do not touch the same files as steps 3 and 5 and can run beside them. Steps 5 and 9 edit the admission lists and run one after the other.

## 7. Reuse inventory

| Need | What exists | Where |
|---|---|---|
| Arrow hand-over from a stream | `supports_array` and `next_array` | `generation/_column_streams.py:378-380`, `generation/stream/_batches.py:67` |
| Exact replay of CPython draws | `replay_randbelow`, `replay_choice`, `replay_ok` | `generation/kinds/_mt_replay.py` |
| Row-addressed word stream | `ComputedDrawStream` | `generation/stream/_computed_draw.py:54` |
| Batched keyed derive | the keyed index kernel used by `windowed_date` | `transforms/windowed_date.py`, `generation/pool/_sampler.py` |
| Pool certification | the determinism harness and its generated allowlist | `scripts/faker-determinism/`, `generation/pool/_eligible.py` |
| Proof that two routes give the same bytes | IPC route digests (GEN-PER-COLUMN S0c) | engine #988 |
| Held-column split | `plan_table_columns`, `held_batches` | `generation/stream/_column_plan.py:85`, `generation/stream/_held_table.py:86` |
| Thread budget for a run | `run_native_threads` | `_run_threads/` |
| Throughput probe for the pool floor | built, never run at full size | `scripts/bench-generation-pool/` |
| Expression compiler | EXPR-ENGINE (partly merged) | `CLI:docs/roadmap/expr-engine.md` |

Nothing in this catalog needs a new library.

## 8. Acceptance tests and hostile corpus

The catalog ships no code. Each row's plan writes its tests first and shows them red on main. Every plan takes these from here:

1. **Same bytes.** For a lever marked "none expected", the slice compares IPC route digests of the changed route against main on a fixed corpus, over at least three batch layouts (1, 7 and 65,536 rows). A lever marked "changes output" adds a `Breaking:` line and regenerates the goldens in one reviewed act.
2. **Route evidence.** A test asserts which path ran (array, pool, list, held), not only the values. A timing with no route evidence is not accepted.
3. **Hostile corpus per row.** Zero rows; one row; a batch edge at 65,535, 65,536 and 65,537 rows; `null_probability` 0, 0.5 and 1.0; a join key that is also a cast source; a parent with repeated keys; an empty parent under each `orphan_policy`; a value wider than its declared bound; a non-string pool value; a custom provider under the same name as a built-in; a locale list.
4. **Bench check per slice**, as acceptance evidence only, on the Dell: the changed column at 1M and 10M rows against the pinned main head, same environment, every run reported. No sweep.

## 9. Slices

This catalog has one slice: this file. The build slices belong to the row plans. The sizes in 4.2 are the planner's estimate of how many slices each row needs.

## 10. Pre-mortem

| Risk | Sign | Answer |
|---|---|---|
| A lever marked "none expected" changes bytes | route digests differ | Stop the slice. Either fix the order of draws or rename it a byte change and move it with step 3 |
| Byte changes land after the 1.0 freeze | a `Breaking:` line with no version key | OQ-1 decides before step 3 starts. After the freeze a byte change needs BEHAVIOR-VERSION (1.1) |
| Wider pools give duplicate emails or phone numbers where users expect distinct values | QA finds duplicate rates like the ones in the GEN-UNIQUE plan | Keep the opt-outs (`unique: true`, join keys, `pooled: false`), show "pooled, 10,000 values" on the run card, and decide the band in OQ-2 |
| Worker processes cost more than they save | the spike shows less than 3 times on 8 workers | Drop GEN-ROW-PARALLEL at the spike, as NATIVE-THREADS-DEFAULT S3 was dropped at its 1.3 times gate |
| The replay of `choices` cannot be proven | the self-test fails on one platform | The column keeps `random.choices`. No byte change is forced |
| Deleting LEG removes the only route for a rare form | a config with no held rule | S5 lands only when the held allowlist covers every decline code (50 `gen_legacy` codes are registered) and a sentry proves it |
| Gains are estimates | a slice bench shows no gain | The slice does not merge on speed grounds. The estimate in section 3 is corrected in this file |

## 11. Frozen contracts and compatibility

- Deterministic output for the same seed is a compatibility surface once 1.0 freezes (`docs/compatibility-contract.md`). Levers L6, L7, L10 option B and the pooled part of L14 change it. They need the freeze decision (OQ-1).
- The frozen pool label strings `faker_pool_build` and `faker_pool_selection` (`generators/derivation.py:221`) must not change in any lever.
- `quality_metrics["generation_route"]` and the `gen_legacy_*` reason codes are read by the CLI generation card. L12 and L13 change which codes appear; they do not rename one.
- The `pooled` column key has one reader (`pool_opted_out`), guarded by a sentry. L6 and L7 keep that.
- This file changes no contract.

## 12. Out of scope

- The mask side. The routing plan owns it.
- New generation features (COPULA, EDGE-CASES, distribution families).
- GEN-CROSS-ARCH (arm64 against x86 output). A lever that adds a NumPy float path must not make it worse; each plan checks that.
- A fast path for the held relational forms (repair, fitted fan-out, self-reference, unique pairs). After step 5 they are held per column. A stream for each is a later design.
- Sweeps and published numbers. They wait for the end of the speed work.

## 13. Owner questions

| # | Question | Recommended answer |
|---|---|---|
| OQ-1 | The byte-changing levers (pool widening, the floor, pooled `address_full`): before the 1.0 freeze, or after it behind BEHAVIOR-VERSION? | Before the freeze, as one batch with one golden regeneration. Faker output is fixed for the life of 1.x at 1.0, so this is the cheap moment. If the batch is not ready by the freeze, hold it for BEHAVIOR-VERSION in 1.1 |
| OQ-2 | The 50,000-row floor for the 18 group types (email, phone, address and others): what happens from 10,001 to 49,999 rows? | Keep per-row draws in that band and speed them with GEN-ROW-PARALLEL. Use the build-order pool at or under 10,000 rows. Pooling the band would add duplicates to small tables for a saving of seconds |
| OQ-3 | The statistical draw: exact replay (same bytes, 5 to 10 times) or a new generator (new bytes, 20 times or more)? | Replay first. Take the new generator only if a bench after the replay shows fitted generation is still the slow part of a real job. It stays in 2.0-holding until then |
| OQ-4 | GEN-ROW-PARALLEL uses worker processes. Accept the memory (one Faker table set per worker) and a custom-provider limit (a provider that cannot be sent to a worker stays on one process)? | Yes, with the worker count taken from the run's existing thread budget and a spike gate of 3 times on 8 workers |
| OQ-5 | Pinned mode refuses 22 cells by design (Faker, provider, lookup, formula, inherit). Count them as gaps? | No. Leave them out of the goal. Pinned mode trades coverage for a fixed output. Revisit when the platform is unparked |
| OQ-6 | Should the window read count as a route in this table? | No. It is a preview read. GEN-ROW-PARALLEL should keep it in mind because both need row-addressed draws |
| OQ-7 | Add the seven new rows to the roadmap now, as 1.x NOT STARTED? | Yes: GEN-ARROW-HANDOFF, GEN-POOL-WIDEN, GEN-ROW-PARALLEL, GEN-UNIQUE-STREAM, GEN-COMPOSITE-STREAM and GEN-PIN-CORE as rows, GEN-POOL-CACHE as a candidate. Rewrite the GEN-VECTOR-DRAWS text as in 4.1 |

## 14. Enumerations

### Exit paths

- A column the core declines: the plan runs on LEG, or the column is held (`generation/_streamed.py:339`).
- A provider draw that fails: one fixed-text `GenerationError` with no cause (`generation/kinds/_provider.py:126-150`).
- A budget breach mid-run: the sink transaction aborts and no output is published (`generation/_streamed.py:1-20`).
- A pinned refusal at compile or at execute (`generation/_pinned_compile.py:46-84`).

### Routes

- STR: `generation/_plan_entry.py:301`.
- RES: `generation/_plan_entry.py:220`.
- LEG: `generation/_streamed.py:465`.
- PIN: `generation/_pinned_execute.py:203`.
- Not counted: the window read (`generation/window.py:321`) and the mixed route's job-level decline.

### FK shapes

- Child draws a parent key: `random`, `sequential`, `weighted` (rows 23 to 25).
- Per-parent bounds with repair, fitted fan-out, self-reference (rows 26 to 28).
- Unique child key and `unique_together` junction pair (rows 29, 30).
- Child copies a parent attribute: `inherit` (row 31); a date window anchored through the foreign key (row 35); a per-parent aggregate (row 39).
- Foreign key columns on the mask side: N/A here, the routing plan lists them.

### Fields

- Config keys that pick a draw path: `type`, `faker_type`, `locale`, `pooled`, `unique`, `unique_together`, `null_probability`, `determinism`, `distribution`, `condition_on`, `anchor_via`, `output_type`, `field` (composite).
- Run-record fields that report the path: `quality_metrics["generation_route"]`, the decline records and their `gen_legacy_*` codes.

### Output surfaces

- The generated values themselves (bytes for the same seed).
- The generation card in the CLI and the run record route fields.
- Quality warnings raised during generation (pool quality, unseen parents).
- `CHANGELOG.md` `Breaking:` lines for each named byte change.

## 15. Class table

| # | Class | Applies to | Structure that closes it | Sentry or property test | Mutation that must turn it red |
|---|---|---|---|---|---|
| 1 | Value-bearing output | N/A: this file adds no log, record or message. Each row plan lists its own records | existing value-free route records | existing log-hygiene checks per diff | N/A: no code in this slice |
| 2 | Cleanup on an exit path | N/A: no code. GEN-ROW-PARALLEL must plan worker shutdown on every exit | the row plan's worker pool owner | named in that plan | N/A: no code in this slice |
| 3 | State machine and concurrency | N/A: no code. GEN-ROW-PARALLEL adds processes and must list its shared state (none is the target) | row-addressed draws with no shared generator | join-order test in that plan | N/A: no code in this slice |
| 4 | Route parity and silent fallback | every lever | one admission rule per column; every fallback keeps a registered `gen_legacy_*` code | IPC route digests across routes and batch layouts (section 8) | change one draw order in a stream: the digest test fails |
| 5 | Referential integrity | L1, L2, L5 | the key collector stays the single source of parent keys, in insertion order | a child key is always a parent key, on every route | sort the collected keys: the reference draw changes and the digest fails |
| 6 | Untrusted producer | N/A: no new parser or child process in this slice. GEN-ROW-PARALLEL and GEN-POOL-CACHE each add one and must plan it | the row plan | named in that plan | N/A: no code in this slice |
| 7 | Check then use on a path (TOCTOU) | N/A: no path is opened. GEN-POOL-CACHE would read a cache file and must key it by content | the row plan | named in that plan | N/A: no code in this slice |
| 8 | Weak tests and overclaimed evidence | every gain in section 3 | gains are marked as estimates; a slice merges on speed only with a Dell bench and route evidence | section 8 item 4 | accept a timing with no route evidence: the review rejects it |
| 9 | Behavior-preserving refactor drift | L1 to L5, L8, L9, L12, L13, L15 | "none expected" is a claim to prove, with digests captured on main first | section 8 item 1 | swap two draws: the digest fails |
| 10 | Frozen contract drift | L6, L7, L10 option B, L14 | section 11 lists the surfaces; each change carries a `Breaking:` line and waits on OQ-1 | the determinism output lock (`scripts/faker-determinism/output_lock.json`) | pool one more type with no lock update: the lock test fails |
