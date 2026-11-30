Status: plan (revision 1, 2026-11-30; not yet reviewed)

# GEN-TYPES E1b: portable sampling for the deferred `distribution` families

Owner: Cam. Author: Opus (plan author). Date: 2026-11-30. Roadmap row: 24qb GEN-TYPES E1b (1.2),
split from row 24q (owner 2026-11-22), in `docs/roadmap/groups/generate.md` of the CLI repo.
The row says: "Needs a portable-sampling design first, so values match across x86 and arm64".
This plan is that design plus the build slices.

Anchors: paths are in decoy-engine. Read at engine `origin/main` `1fc7787e3`. The parent plan is
`docs/plans/2026-11-10-gen-types.md` on branch `plan/gen-types` (never merged to main); its
section "Deferred to E1b" is what this plan replaces. E1 merged as engine #467 (`45533490`).

Rules consulted: dev-rules `README.md`, `00-universal.md`, `development-loop.md` (PLAN
contract), `risk-and-exceptions.md`, `feature-dev.md`, `reuse-first.md`, `testing.md`,
`architecture.md`, `cross-cutting-concerns.md`, `api-and-compatibility.md`, `proportionality.md`,
`scope-discipline.md`, `documentation.md`, `workspace-and-vcs.md`. Memory rules applied: the plan
defines behaviour, failure modes and acceptance tests first; survey before sampling math; one
registry per cross-cutting fact; modules under the engine cap (600 aim, 700 hard); V1 threat model
is accidental leaks only; only V1 blockers count.

V1 status: row 24qb is 1.2. Nothing in this plan blocks 1.0. No finding against this plan is a V1
blocker unless it shows a 1.0 regression in the shipped `uniform` family.

## 1. Frame

Today the `distribution` generate type ships only `uniform`
(`src/decoy_engine/generation/kinds/_parametric.py`). The other six families (normal, lognormal,
exponential, poisson, beta, zipf) are refused at compile with `generate_option_value_unknown`
(`config/_generate_options.py:216`, `CONDITIONAL_REQUIRED` at `:262`). They were held back
because numpy's samplers are not bit-portable. E1 found the evidence: under numpy 2.2.6, numpy's
normal and exponential differ by one ulp between macOS arm64 and Linux x86 at rare rows (the first
near row 267,000 of 2,000,000), and `rng.uniform(low, high)` differs because arm64 fuses
`low + width * x` into one FMA (`tests/unit/generation/kinds/test_gen_types_e1_draws.py:291`).

E1b turns the six refusals into accepted families whose values are bit-identical on every
supported platform and dependency band.

## 2. Survey (sources and prior art)

| Source | What it gives | What it does not give |
|---|---|---|
| NumPy NEP 19 (RNG policy) and the `numpy.random` compatibility notes | Bit generator streams (`PCG64`) and `SeedSequence` seeding are kept stable across numpy versions | `Generator` distribution methods (normal, poisson, beta, ...) may change between versions; no cross-platform promise for any method that does float maths |
| NumPy `distributions.c` | Ziggurat normal and exponential (tails call `exp`, `log1p`), PTRS Poisson, Marsaglia-Tsang gamma, Johnk and gamma-ratio beta, `random_loggam` | Each calls the platform libm; the C code is compiled with the platform's FMA contraction, so arm64 and x86 round differently |
| NumPy ufuncs `np.log`, `np.exp`, `np.power` | Fast vector maths | CPU-dispatched SIMD kernels (AVX512F and SVML on x86, other code on arm64): results can differ by CPU, not only by architecture |
| Python `math` module | Scalar maths | Calls the platform libm (glibc vs Apple libm differ in the last bit) |
| Java `StrictMath` | The established answer to this exact problem: it is defined as the fdlibm algorithms so results are bit-for-bit identical on every JVM and platform | Java only; the algorithms are the reusable part |
| fdlibm (Sun, 1993; also FreeBSD msun and the base of musl `libm`) `e_log.c`, `e_exp.c` | `log` and `exp` built only from IEEE basic operations (`+ - * /`), integer bit work and fixed polynomials, error under 1 ulp | Not correctly rounded, so its bits differ from glibc and Apple libm; this is fine because we only need it to match itself |
| CORE-MATH, crlibm (correctly rounded libm) | Correctly rounded results are identical on any correct implementation | No maintained Python wheel; adding a C extension for this is a supply-chain and build cost out of proportion |
| Rust `libm` crate (musl port), `rand_distr` | Pure-Rust portable maths (Rust never contracts to FMA implicitly) | `rand_distr` uses `std` float maths and documents no cross-platform promise; the native companion is optional, so a Rust path would still need a bit-identical Python twin |
| R `nmath` (`qnorm` is Wichura AS241, `rpois`, `rbeta`) | Established sampler choices | Calls system `exp` and `log`; R documents that values can differ across platforms |
| JAX, PyTorch, TensorFlow stateless RNG | Counter-based bit generators | Each documents no bitwise promise across backends or platforms for float distributions |
| Wichura 1988, AS241 `PPND16` | Normal quantile, relative error about 1e-16, uses only `log`, `sqrt` and rational polynomials | Nothing missing |
| Marsaglia and Tsang 2000, "A simple method for generating gamma variables" | Gamma by rejection; acceptance above 95 percent; uses a normal, a uniform and `log` | Needs a boost for shape < 1 (`G(a) = G(a+1) * U^(1/a)`, same paper) |
| Hormann 1993, "The transformed rejection method for generating Poisson random variables" (PTRS) | Poisson for mean >= 10; numpy uses it; needs `log`, `sqrt`, `floor`, log-factorial | Small means use inversion (Devroye 1986, ch. X.3) |
| Zhang and Jin 1996 log-gamma series (numpy `random_loggam`) | `log(k!)` from a Stirling series and `log` | Nothing missing |
| Devroye 1986, "Non-Uniform Random Variate Generation", ch. 2 and 3 | Inversion by table search for finite discrete supports (bounded Zipf, small-mean Poisson) | Nothing missing |

Observations that set the design:

1. IEEE 754 requires `+ - * /` and `sqrt` to be correctly rounded. One such operation gives the
   same bits on every conforming CPU. A numpy ufunc call is one operation per element, so a chain
   of separate ufunc calls never fuses into an FMA. Integer operations and comparisons are exact.
2. `PCG64.random_raw` and `SeedSequence` are the only numpy RNG parts with a version promise.
   `Generator.random()` is a `Generator` method, but for `PCG64` it equals
   `(random_raw() >> 11) * 2**-53` exactly. A probe under numpy 2.2.6 confirmed the equality over
   100,000 draws, and that `random_raw(7)` then `random_raw(993)` concatenates to `random_raw(1000)`.
3. The only non-basic maths the six samplers need is `log`, `exp`, and `log(k!)`. A port of
   fdlibm `log` and `exp` to vectorized numpy, written as separate ufunc calls, is portable by
   construction. This follows `StrictMath`.

## 3. Options compared

| Option | Portable | Version stable | Speed | Cost | Verdict |
|---|---|---|---|---|---|
| A. numpy `Generator` methods (the deferred E1 design) | No (libm, FMA, CPU dispatch) | No (NEP 19) | Fastest | None | Rejected: E1 already measured the divergence |
| B. Python `math` per row | No | Yes | Very slow | Low | Rejected |
| C. Bind a correctly rounded libm | Yes | Yes | Fast | New C build dependency on three platforms | Rejected: cost |
| D. Rust native samplers with the `libm` crate | Yes | Yes | Fast | Native is optional, so a Python twin is still required; two implementations to keep equal | Deferred: speed follow-up after E1b |
| E. In-repo vectorized numpy port of fdlibm `log`/`exp`, samplers driven by `PCG64.random_raw` only | Yes, by construction | Yes (only NEP 19 stable parts) | About 20 to 40 ufunc passes per value; estimated 5 to 20 M values/s single thread | About 600 lines of source | Chosen |

## 4. The guarantee (pinned)

G1, portable values. For one `distribution` column of any shipped family, the same seed (or the
same master key and key label), the same table and column identity and the same column config
give bit-identical values, and identical canonical Arrow bytes, on:

- Linux x86_64, Linux aarch64 and macOS arm64;
- CPython 3.10, 3.11 and 3.12, each with its `uv.lock` numpy band (2.2.6, 2.4.6, 2.5.0);
- the resident, streamed and pinned routes, at any batch partition.

Tested scope: the nine (platform, Python band) cells above, in one CI job. Outside the tested
scope (for example Windows x86_64, or a numpy outside `uv.lock`) the same bits are expected by
construction, because the draw path touches only `PCG64.random_raw`, `SeedSequence`, IEEE basic
operations and integer operations, but the plan does not claim them as tested.

G2, version stability. The values do not depend on the numpy version, because no `Generator`
distribution method is called. A change to an E1b sampler or kernel that moves any value is a
breaking output change: it fails the committed digests, and lands only with the digests re-pinned
and a CHANGELOG `Breaking for consumers` entry.

G3, distribution correctness. Each family matches its stated distribution: a KS test (continuous)
or chi-square test (discrete) at alpha 0.001 on 200,000 draws, and mean and variance within 4
standard errors of the analytic values. The portable `log` and `exp` are within 1 ulp of an
mpmath reference at 50 digits on the test grid.

G4, unchanged `uniform`. The shipped `uniform` family keeps its exact bits: its committed
2,000,000-row digest does not change.

Stated properties (not defects):

- One uniform per value for the inversion families, from a 52-bit open grid
  `(2*m + 1) * 2**-53` with `m = raw >> 12`. So normal values are bounded at about
  `mean +/- 8.21 * std` and exponential values at about `36.7 * mean`. numpy's ziggurat can
  return larger values with probability below 1e-15.
- The values are not numpy's values. `normal(40, 10)` under E1b does not equal
  `default_rng(s).normal(40, 10)`.
- `exp` returns exactly 0.0 below -708.39 (the fdlibm subnormal path is not ported). So no
  E1b value is subnormal, and a flush-to-zero CPU mode cannot change an output.

## 5. Behaviour

### 5.1 Config surface

No new keys beyond the parent plan's table. Family table (keys are required for that family and
refused on any other with `generate_option_unknown`; `min` and `max` clip on every family; range
failures are `generate_option_range`):

| family | keys | Arrow type | range rule | sampler |
|---|---|---|---|---|
| uniform (shipped) | `low`, `high` | float64 | unchanged | `low + width * U`, two ufuncs |
| normal | `mean`, `std` | float64 | `std > 0`; `mean +/- 9 * std` finite | AS241 inversion of one open uniform |
| lognormal | `mu`, `sigma` | float64 | `sigma > 0`; `-708 <= mu - 9*sigma` and `mu + 9*sigma <= 709` | `exp(mu + sigma * Z)`, Z by AS241 |
| exponential | `mean` | float64 | `0 < mean <= 1e306` | `-mean * log(U)` |
| poisson | `mean` | int64 | `0 < mean <= 1e9` | mean < 10: inversion over a table built once; mean >= 10: PTRS |
| beta | `alpha`, `beta` | float64 | `alpha > 0`, `beta > 0`, both finite | two Marsaglia-Tsang gamma streams, ratio in log space: `1 / (1 + exp(logY - logX))` |
| zipf | `s`, `n` (support 1..n) | int64 | `s > 0`; integer `1 <= n <= 1,000,000` | inversion: `searchsorted` over the cumulative weights `exp(-s * log(k))`, built once |

`min` and `max` on poisson and zipf must be integers. On every family `min > max` is
`generate_option_range`.

### 5.2 Draw path

- One `PCG64` per column from `np.random.default_rng(ctx.base_int("dist"))`, as today. Only
  `rng.bit_generator.random_raw(k)` is read. Beta spawns two children with
  `SeedSequence(ctx.base_int("dist")).spawn(2)`, one per gamma.
- `uniform` changes its source from `rng.random(k)` to `(raw >> 11) * 2**-53`. This is the same
  bits (survey point 2), so no output moves; the existing digest proves it (PS-9).
- Inversion families (normal, lognormal, exponential, zipf, poisson below 10) use one raw value
  per output value. They are prefix-stable by the same argument as `uniform`.
- Rejection families (beta, poisson at 10 and above) read a fixed number of raw values per
  candidate (gamma: 3, PTRS: 2) and keep the accepted candidates in order. The output is the
  accepted sequence, a pure function of the raw stream. A `_CarryDraw` wrapper draws candidates
  in internal blocks, serves the requested `size` from the front, and keeps the surplus for the
  next call. So batch sizes do not change the output, as for the inversion families.
- The null mask is unchanged: it still reads the `"np"` family, so it never shares uniforms with
  the value draw.

### 5.3 Where each fact lives (one place each)

| Fact | Home | Note |
|---|---|---|
| Family names and their keys | `CONDITIONAL_REQUIRED["distribution"]["family"]` in `config/_generate_options.py` | existing registry; grows by six entries |
| Per-family range rules | one `_FAMILY_RANGES` table (family -> key -> predicate) in `config/_generate_type_checks.py`, read by one checker | replaces adding one checker per key; `mean` is shared by three families with three rules |
| Integer-valued families | `_INT_FAMILIES` beside `parametric_arrow_type` in `config/_generate_type_checks.py` (`:341`, today a constant float64) | `next_array` and the plan schema read `parametric_arrow_type` |
| Family -> sampler | `_FAMILIES` in `generation/kinds/_parametric.py` | existing table |
| Portable maths | new `generation/kinds/_portable_math.py` | the only place `log`, `exp`, `log(k!)`, the normal quantile and the open uniform are written |
| Samplers | new `generation/kinds/_parametric_samplers.py` | builders that `_FAMILIES` points to, plus `_CarryDraw` |
| Committed digests | `tests/unit/generation/kinds/test_portable_sampling.py` (new) | moves `_BIT_DIGESTS` out of `test_gen_types_e1_draws.py` |

A sentry ties the tables: the family set of `CONDITIONAL_REQUIRED`, `_FAMILIES`, `_FAMILY_RANGES`
and the digest table are one set, and `_INT_FAMILIES` is a subset (PS-11).

## 6. Design notes

- New structure: two modules in `generation/kinds/` (a package with no module freeze) and one
  wrapper type (`_CarryDraw`). Open/closed applies: a future family adds one `_FAMILIES` entry, one
  key entry, one range entry and one digest. Nothing else changes.
- Established patterns: fdlibm `e_log.c` and `e_exp.c` as in Java `StrictMath`; AS241; Marsaglia
  and Tsang; PTRS; numpy `random_loggam`; inversion by table search (Devroye). Each module
  docstring cites its source.
- Sentry over prose: an AST sentry on the two new modules and `_parametric.py` allows only a
  listed set of numpy names (`add`, `subtract`, `multiply`, `divide`, `negative`, `sqrt`, `floor`,
  `where`, `clip`, `cumsum`, `searchsorted`, `abs`, comparisons, integer and bit ops, array
  construction and views) and refuses `np.log`, `np.exp`, `np.power`, `np.log1p`, `np.expm1`,
  any `math.*` call, any `Generator` method other than `bit_generator.random_raw`, and the `**`
  operator on arrays (PS-10). The rule is enforced by construction instead of review.
- House style: samplers are free functions (mutmut skips decorated-class bodies), typed context
  over long parameter lists, no flag arguments.

## 7. Slices

| Slice | Risk and review | Branch | Files | Size | Acceptance tests | Gate tests |
|---|---|---|---|---|---|---|
| S1 portable kernel and CI lane | R2 (Dennis then Codex): new determinism contract, new required CI job | `feat/gen-types-e1b-s1` | new `generation/kinds/_portable_math.py`; `generation/kinds/_parametric.py` (uniform reads `random_raw`); `execution/native/_draw_sites_gen.py` (call-site text); new `tests/unit/generation/kinds/test_portable_sampling.py`; new `tests/unit/generation/kinds/test_portable_math.py`; new `tests/sentry/test_portable_sampling_imports.py`; `tests/unit/generation/kinds/test_gen_types_e1_draws.py` (digest table moves out); `.github/workflows/ci.yml` (job `portable-sampling`); `ci/required-jobs.toml`; `pyproject.toml` (marker) | about 300 source lines plus tests | PS-1, PS-2, PS-3, PS-9, PS-10, PS-12 | T1 on the head; T2 runs the `portable-sampling` job (9 cells) green on the exact head; one full suite (trigger: CI and test-tooling config) |
| S2 inversion families | R2 (Dennis then Codex): public config surface and catalog | `feat/gen-types-e1b-s2` | `config/_generate_options.py`; `config/_generate_type_checks.py`; `generation/kinds/_parametric.py`; new `generation/kinds/_parametric_samplers.py`; `tests/unit/generation/kinds/_support.py` (`FAMILY_COLS`, `DEFERRED_FAMILIES` shrinks); `test_portable_sampling.py` (digests); `test_gen_types_e1_registry.py`; `scripts/gen_capability_matrix.py` and `docs/capability-matrix.md`; `docs/determinism.md`; `CHANGELOG.md` | about 220 source lines plus tests | PS-4, PS-5, PS-6, PS-7, PS-8, PS-11, PS-13 for normal, lognormal, exponential, zipf | T1; T2 `portable-sampling` 9 cells; full suite (catalog JSON schema is a frozen surface) |
| S3 rejection families | R2 (Dennis then Codex): carry-buffer state across batches | `feat/gen-types-e1b-s3` | `generation/kinds/_parametric_samplers.py` (`_CarryDraw`, gamma, beta, PTRS, Poisson table); `generation/kinds/_portable_math.py` (`log_factorial`); the S2 config and test files for beta and poisson; `docs/determinism.md`; `CHANGELOG.md` | about 200 source lines plus tests | PS-4 to PS-8, PS-11, PS-13 for beta and poisson; PS-14 | T1; T2 `portable-sampling` 9 cells; full suite (catalog) |

Order: S1, then S2, then S3. S2 and S3 edit the same files, so they run one after the other, one
writer per worktree. S1 ships no user-visible change and can merge alone. After S3,
`DEFERRED_FAMILIES` is empty and is deleted.

Module sizes after S3 (estimates): `_portable_math.py` about 260, `_parametric_samplers.py` about
280, `_parametric.py` about 110, `_generate_type_checks.py` 412 to about 450,
`_generate_options.py` 596 to about 605 (over 600: S2 moves the distribution `TypeOptions` block
into `_generate_type_checks.py` or adds a census ceiling, builder's choice, recorded in the
report).

## 8. Acceptance tests

Marker `portable_sampling` tags PS-1, PS-2, PS-4 and PS-9. The `portable-sampling` CI job runs
`pytest -m portable_sampling` on a matrix of `os: [ubuntu-latest, ubuntu-24.04-arm, macos-15]`
by `python: ["3.10.20", "3.11.9", "3.12.7"]` (the three numpy bands), through the existing
`lock-env` action, whose `lock_version.sh --check` step fails the cell if the installed numpy is
not the band's locked version. The repository is public, so the arm64 Linux and macOS runners
cost no paid minutes. The job is added to `ci/required-jobs.toml`. Fallback if
`ubuntu-24.04-arm` is unavailable: QEMU `linux/arm64` with a pinned manylinux aarch64 image, the
pattern already in `.github/workflows/native-companion-release.yml:117`.

The existing pattern is kept: SHA-256 of the raw little-endian bytes of many draws, committed as
constants, one constant per case, the same constant on every cell (no per-architecture or
per-band goldens). The 2,000,000-row count stays: E1 showed one-ulp drift first near row 267,000.

| ID | Test | Fails before / mutant that must turn it red |
|---|---|---|
| PS-1 | Kernel digests: `log` over 1,000,000 points (the open-uniform grid plus a log-spaced grid over the normal float range plus the reduction boundaries near `sqrt(2)/2` and `sqrt(2)`), `exp` over 1,000,000 points in [-708.39, 709.78] plus the reduction boundaries near `k * ln 2 / 2`, `log_factorial` for k in 0..2,000,000, `normal_quantile` over the open grid, and `open_uniform` over 2,000,000 raw values: each SHA-256 equals its committed constant | red on base (module missing); mutants: replace the kernel `log` with `np.log` (red on every cell: fdlibm and the platform libm disagree on some points); swap the order of two polynomial terms (red) |
| PS-2 | Sampler digests: 2,000,000 values per case for `uniform(2, 9.5)`, `normal(40, 10)`, `normal(0, 1)` with `min: -2, max: 2`, `lognormal(0, 1)`, `exponential(3)`, `zipf(s=1.1, n=1000)`, `zipf(s=0.5, n=1,000,000)`, `poisson(3.5)`, `poisson(250)`, `poisson(1e9)`, `beta(0.5, 0.5)`, `beta(2, 5)`, plus `normal(40, 10)` under a master key and key label; each equals its committed constant | red on base for every new case; mutants: sample normal with `rng.normal` (red), draw the beta gammas from one stream instead of two children (red) |
| PS-3 | Kernel accuracy: `log` and `exp` within 1 ulp of mpmath at 50 digits on 200,000 random points and every boundary point; `normal_quantile` relative error at most 2e-15 against mpmath `erfinv`; `log_factorial` relative error at most 1e-14 for k up to 1e9 | red on base; mutant: drop the last polynomial coefficient of `log` (red) |
| PS-4 | One constant per case on every cell: PS-1 and PS-2 run unchanged in all nine `portable-sampling` cells; the assertion message names `platform.machine()`, `sys.platform` and `numpy.__version__` | proof by CI; a cell that disagrees is red with its platform named |
| PS-5 | Prefix stability: for every family, batches of 1, 7 and 1000 over 20,000 values concatenate to the one-shot draw; for beta and poisson(250) also batches of 4095, 4096 and 4097 (around the carry block size) | mutants: reseed per batch; drop the carry buffer surplus (both red) |
| PS-6 | Route parity: resident, streamed and pinned give equal canonical fingerprints for every family, with `null_probability: 0.2`, at the irregular partition `[1, 8, 8, 300, 899]` | mutant: seed the draw from `base_int("np")` (red via PS-7) |
| PS-7 | Distribution correctness: 200,000 values per family case: KS (continuous) or chi-square with bins of expected count at least 5 (discrete) passes at alpha 0.001 against scipy's reference CDF; mean and variance within 4 standard errors; with `null_probability: 0.3` the non-null values still pass and the null rate is within 4 standard errors of 0.3 | mutants: pass variance as `std`; Marsaglia-Tsang without the shape-below-1 boost; PTRS with the `0.43` constant changed to `0.5` (each red) |
| PS-8 | Config: each new family accepts exactly its keys; a foreign key is `generate_option_unknown`; a missing key is `missing`; each range rule in 5.1 refuses at its edge and accepts just inside; float `min` on poisson or zipf is `generate_option_type`; `option_problems` and the `closed_key_schema` JSON schema refuse the same inputs | mutant: drop one family from `_FAMILY_RANGES` (sentry PS-11 and the edge cell red) |
| PS-9 | `uniform` unchanged: its 2,000,000-row digest `004f9f69...a085` is byte-for-byte the constant committed by E1 after `uniform` moves to `random_raw`; and `(random_raw(k) >> 11) * 2**-53 == Generator.random(k)` on the same seed | mutant: use `raw >> 12` for uniform (red) |
| PS-10 | AST sentry: `_portable_math.py`, `_parametric_samplers.py` and `_parametric.py` call only the allowed numpy names in section 6, never `math.*`, never a `Generator` method other than `bit_generator.random_raw`, and never `**` on an array | mutant: add `np.log` to one sampler (sentry red, naming file and line) |
| PS-11 | Registry sentry: the family sets of `CONDITIONAL_REQUIRED["distribution"]["family"]`, `_FAMILIES`, `_FAMILY_RANGES` and the PS-2 digest table are equal; `_INT_FAMILIES` is a subset; `parametric_arrow_type` returns int64 for exactly `_INT_FAMILIES` and the streamed `next_array` type equals it | mutant: add a family to `_FAMILIES` only (red) |
| PS-12 | CI lane exists and is required: `ci/required-jobs.toml` lists `portable-sampling`; the job's matrix has the three OS labels and the three Python patches that `uv.lock` bands resolve to; the existing required-checks tests pass | mutant: drop `ubuntu-24.04-arm` from the matrix (red) |
| PS-13 | Docs and catalog: `docs/capability-matrix.md` regenerates clean (`tests/sentry/test_capability_matrix.py`); `docs/determinism.md` states G1 with the tested matrix and the stated properties of section 4; the CHANGELOG has an `Added` entry per slice | sentry red if the matrix is stale |
| PS-14 | Carry state is per stream: two beta columns in one table, and one beta and one poisson(250) column, give the same values as each column alone; a stream rebuilt from scratch at offset 0 repeats its values | mutant: make the carry buffer a module-level object (red) |

Unchanged tests that must stay green: the E1 golden, prefix and moment tests for `uniform`;
`tests/parity/_f0_expected.py` entries; `tests/native/test_draw_site_inventory_coverage.py`
(the `dist` draw site keeps its key source; only its call-site text changes).

## 9. Pre-mortem (failure modes)

| # | Failure | Where it would bite | Guard |
|---|---|---|---|
| F1 | A kernel or sampler step calls platform maths (`np.log`, `math.exp`, a `Generator` method) | values drift by one ulp on one platform at rare rows | PS-10 sentry by construction; PS-1 and PS-2 at 2,000,000 rows on nine cells |
| F2 | Digests are captured on one machine and never run on the others | a non-portable step passes locally | PS-4: the required `portable-sampling` job, nine cells, on every PR that touches the listed files and nightly on main |
| F3 | numpy changes `Generator.random` | `uniform` moves on a new numpy | `uniform` reads `random_raw` (S1); PS-9 |
| F4 | numpy changes `PCG64` or `SeedSequence` (breaking NEP 19) | every value moves | PS-1 digests the raw stream and the spawned children; the job names the numpy version |
| F5 | Carry surplus dropped or shared across columns | batch size or a sibling column changes values | PS-5 at the block boundary, PS-14 |
| F6 | Rejection consumes a varying number of raw values per candidate | prefix stability breaks only for some seeds | fixed raw count per candidate (gamma 3, PTRS 2), stated in the module docstring; PS-5 |
| F7 | Open uniform hits 0 or 1 | `log(0)` gives `-inf`, normal gives infinity | `(2*m + 1) * 2**-53` with `m < 2**52` is never 0 or 1 and is exact in float64; PS-1 checks the grid ends |
| F8 | Overflow or 0 from `exp` in lognormal or beta | `inf` in output, or `0/0` in the beta ratio | range rules in 5.1 for lognormal; beta in log space with `1 / (1 + exp(d))`, where `exp` overflow gives `1/inf = 0.0` and underflow gives `1.0`, both valid; PS-7 at `beta(0.5, 0.5)` and PS-8 at the edges |
| F9 | Subnormal intermediates under flush-to-zero CPU modes | a process that loaded a fast-math library changes values | `exp` clamps to 0.0 below -708.39, `log` input is never subnormal (open grid), params are checked; non-default rounding modes are a non-goal |
| F10 | Zipf cumulative sum order differs by platform | zipf moves | `np.cumsum` (sequential `add.accumulate`, not pairwise); digest of the CDF inside PS-1; compare against `U * total`, no normalising division |
| F11 | Poisson small-mean table does not reach 1 by rounding | `searchsorted` returns past the table | clamp to the last index (probability below 2**-52), documented; PS-7 |
| F12 | Speed regression makes `distribution` the slow column | big generate runs slow down | a codspeed benchmark beside `tests/codspeed/test_distribution_snapshot.py` per family, recorded in the slice report; target at least 2 M values/s single thread on the Mac; a miss is reported, not a merge block |
| F13 | `mean` shared by three families gets one rule | `poisson(mean=-1)` or `normal(mean=-1)` handled wrong | `_FAMILY_RANGES` is family-keyed; PS-8 edge cells per family |
| F14 | Value text in an error message (log hygiene) | a config value or drawn value in a log | all refusals use the existing registry summaries with no value quoted (`refuse_unlisted_generate_families` pattern); no new log lines in the draw path |

## Class table

| # | Class | Where it can bite here | Closing structure | Sentry or property test | Mutation |
|---|---|---|---|---|---|
| 1 | Wrong value | A sampler uses the wrong parameter or constant; a kernel is off by more than 1 ulp; the draw shares uniforms with the null mask | Samplers fixed per family in `_FAMILIES`; kernels from cited fdlibm and AS241 constants; own `"dist"` family, unchanged | PS-2 digests, PS-3 accuracy, PS-7 GOF and moments with nulls | variance as `std`; drop a `log` coefficient; PTRS constant `0.43` to `0.5` |
| 2 | Cleanup | None: no files, handles or temp state; the carry buffer is freed with its stream | Buffer is a stream attribute, no module-level cache | PS-14 | make the buffer module-level |
| 3 | State | Carry surplus lost, shared across columns, or reset per batch; zipf or poisson table rebuilt per batch | One `_CarryDraw` per stream built in the constructor; tables built once per stream | PS-5 at the carry block boundary, PS-14 | drop the surplus; reseed per batch |
| 4 | Route divergence | Resident, streamed and pinned draw differently; `next_array` type differs from the plan schema for int families | One `ParametricStream` on all routes; one `parametric_arrow_type` read by both | PS-6, PS-11 | hard-code float64 in `next_array` |
| 5 | Referential integrity | None: `distribution` columns are not FK parents in a way this changes; a child referencing one reads emitted values, as today | No change | existing reference tests | none |
| 6 | Untrusted input | YAML parameters at range edges (huge `mean`, tiny `sigma`, `n` past the cap, float bounds on int families) | `_FAMILY_RANGES` one table, value-free refusals with existing codes | PS-8 edge cells | drop one range entry |
| 7 | TOCTOU / check-then-use | A raw dict skips the validator and reaches a draw with a bad family or range | `refuse_unlisted_generate_families` and the range checker run from `compile_plan` and `run_config_only_checks`, as today | PS-8 raw-dict cell through `compile_plan` | call the range check from the validator only |
| 8 | Weak test | Digests captured on one machine only; a short digest that hides rare-row drift; GOF that passes by luck | Nine-cell required CI job; 2,000,000 rows per case; GOF at alpha 0.001 on 200,000 rows; every PS red on base or a named mutant | PS-4, PS-12, the mutation column | each listed mutation |
| 9 | Refactor drift | Moving `uniform` to `random_raw` moves its bits; moving `_BIT_DIGESTS` drops a case | S1 commit 1 moves the digest table unchanged; commit 2 switches the source; the `uniform` constant must not change | PS-9 | `raw >> 12` for uniform |
| 10 | Frozen contract | Catalog shape, JSON schema, reason registry, Arrow type of existing columns | Additive families only; no new codes; `uniform` stays float64 and bit-identical | catalog and registry sentries, PS-9, PS-11 | change `uniform`'s Arrow type |

Recurring-defect catalog check: "value in error text" (F14, existing value-free summaries),
"second registry" (none: the family table, range table and digest table are tied by PS-11),
"route divergence" (one stream class, PS-6), "check on one entry only" (PS-8 raw-dict cell).

## 10. Non-goals

- Matching numpy's own values for the same seed.
- Truncated distributions by resampling (clip only, as in E1).
- Unbounded Zipf, and families beyond the six (gamma, weibull, binomial, and others).
- `fitted` parameters from source data.
- A Rust native sampler (option D). A later speed row may add one; it must reproduce the PS-2
  digests bit for bit.
- Windows as a tested platform. Expected by construction; the Windows lane is release work.
- Non-default floating-point environments (rounding modes other than round-to-nearest, or a
  library that changes them at run time).
- 32-bit and big-endian platforms.
- CLI docs and `.decoy` language listings of the new families. The engine re-pin checklist moves
  them when the CLI pins the release that carries S3.
- Any change to the null mask, the `"np"` family, or the seed protocol version.

## Frozen contracts

| Surface | Change | Class |
|---|---|---|
| `distribution` families | six refusals become accepted families | additive |
| `GenerateTypeOptions` catalog and `closed_key_schema` | family table grows; `required_when` grows | additive |
| Arrow type of `distribution` | int64 for poisson and zipf; float64 otherwise | additive (new families only) |
| `uniform` output | unchanged bits (PS-9) | none |
| Reason registry | no new codes | none |
| RNG families (`GEN_FAMILIES`) | unchanged | none |
| CI required checks | + `portable-sampling` | process |
| Seed protocol (`SEED_PROTOCOL_VERSION`, `derive`) | unchanged | none |

## Reuse inventory

Searched first; each row is what the slices use instead of new code.

| Need | Reused | Source |
|---|---|---|
| per-column seed | `GenDeriveContext.for_column(...).base_int("dist")` | `generators/derivation.py:219` |
| bit stream | `PCG64.random_raw`, `SeedSequence.spawn` (NEP 19 stable) | numpy |
| family keys, catalog, JSON schema | `CONDITIONAL_REQUIRED`, `option_problems`, `closed_key_schema` | `config/_generate_options.py:262` |
| family gate for raw dicts | `generate_family_problems`, `refuse_unlisted_generate_families` | `config/_generate_options.py:222`, `:580` |
| range-check shape | `high_bound`, `clip_bound` checkers that read sibling extras | `config/_generate_type_checks.py:93` |
| streamed and resident wiring | `ParametricStream`, `NullMaskedStream`, `_column_streams` dispatch | `generation/kinds/_parametric.py`, `generation/_column_streams.py:403` |
| cross-arch digest pattern | `_BIT_DIGESTS` at 2,000,000 rows | `tests/unit/generation/kinds/test_gen_types_e1_draws.py:298` |
| route parity harness | `run_resident`, `run_streamed`, `partition_from_cuts`, `fingerprints` | `tests/parity/_fr0_support.py` |
| locked-band CI install | `lock-env` action with `lock_version.sh --check`; per-minor matrix as in `faker-output-lock` | `.github/actions/lock-env/action.yml`, `.github/workflows/ci.yml:83` |
| aarch64 fallback | QEMU `linux/arm64` with a pinned manylinux image | `.github/workflows/native-companion-release.yml:117` |
| GOF references | scipy `stats` CDFs and `kstest`, mpmath (test-only, already in `uv.lock`) | `uv.lock` |
| `log`, `exp` algorithms | fdlibm `e_log.c`, `e_exp.c` (as Java `StrictMath`) | section 2 |
| normal quantile, gamma, Poisson, log-factorial | AS241, Marsaglia-Tsang, PTRS, numpy `random_loggam` | section 2 |

## Enumerations

### Exit paths

- Config refusal from `option_problems` (`config/_generate_options.py:490`): a foreign key (`generate_option_unknown`), a missing key
  (`missing`), a range edge (`generate_option_range`), a float bound on an int family
  (`generate_option_type`).
- Compile refusal from `refuse_unlisted_generate_families` (`config/_generate_options.py:580`) for a family still deferred (only
  until S3 lands).
- No run-time refusal is added. A sampler never raises on valid config: every input that could
  give `inf`, `nan` or an empty table is refused at config time.

### Families and branches each test must cover

- normal: AS241 central branch (`|q| <= 0.425`), middle tail, far tail.
- lognormal: same three branches through `exp`.
- exponential: one branch.
- zipf: `s < 1`, `s > 1`, `n = 1`, `n = 1,000,000`.
- poisson: table branch (mean < 10), PTRS branch (mean >= 10), mean at 9.999 and 10, mean 1e9.
- beta: shape below 1 (boost), shape above 1, mixed (`beta(0.5, 5)`).
- uniform: unchanged.

### Routes

All three use the one stream class:

- resident: `parametric_values` (`generation/kinds/_parametric.py:85`);
- streamed: `ParametricStream` from the dispatch at `generation/_column_streams.py:403`;
- pinned: `compile_pinned_plan` (`generation/_pinned_compile.py:282`) then `execute_pinned`
  (`generation/_pinned_execute.py:202`).

### Fields

- New config keys read by samplers: `mean`, `std`, `mu`, `sigma`, `alpha`, `beta`, `s`, `n`
  (plus the existing `family`, `low`, `high`, `min`, `max`).
- `null_probability` keeps its own `"np"` mask (`generation/synthesize.py:533`) and is not read by
  any sampler.

### Output surfaces

- The generated column values (Arrow float64 or int64) on every target format.
- The `GenerateTypeOptions` catalog and the `closed_key_schema` JSON schema.
- `docs/capability-matrix.md` and `docs/determinism.md`.
- No new log line, reason code, run-card field or report field.

### FK shapes

N/A: a `distribution` column is never an FK child, and a child that references one reads the
parent's emitted values as today. No FK path changes.

## 12. Open questions

None block the build. Two items have a recommended default and go to the owner only as an FYI:

1. Normal tails are bounded at about 8.21 standard deviations, and exponential values at about
   36.7 times the mean, because each value comes from one 52-bit uniform. Recommended: accept and
   document. A wider tail would need two uniforms per value and a slower path.
2. The `portable-sampling` job runs nine cells. Recommended: run it on PRs that touch
   `generation/kinds/`, `config/_generate_type_checks.py`, `config/_generate_options.py` or the
   job itself, and nightly on main, instead of on every PR.
