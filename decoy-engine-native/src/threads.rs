//! One native thread budget and the single long-lived Rayon pool built from it.
//!
//! Its purpose is to bound how many Rust worker threads a native masking job may spin up, so the
//! kernel never creates more threads than the process capacity and cannot contend unbounded with
//! the rest of the process (including later DuckDB work). The shared pool is built once, sized to
//! the host's available parallelism (see `shared_native_pool`); the per-call `native_threads`
//! budget, resolved by `NativeThreadBudget::resolve`, limits how many work ranges a call splits
//! into, not the pool size. The batch loops (`batch/ranges.rs`, `fpe.rs`) run two or more ranges on
//! the shared pool; a call with zero or one range runs serially and never builds it.
//!
//! Ownership + lifetime (Phase-0 Codex requirement): a `NativeThreadPool` owns exactly ONE
//! long-lived `rayon::ThreadPool`, constructed once from a `NativeThreadBudget` and reused for
//! the pool's whole lifetime. It is NEVER constructed per 50k batch. When several native jobs
//! run concurrently they MUST share one pool (or otherwise bound their aggregate thread count
//! against a single budget) rather than each building their own; a per-job pool would multiply
//! the approved thread count by the number of in-flight jobs and defeat the bound. This module
//! owns the type and the single shared instance, `shared_native_pool`.
//!
//! Platform lane (OUT OF SCOPE here): precedence between the platform's per-worker thread
//! budget and this engine-level argument, and recording the resolved value in the job report,
//! are a separate platform-side lane. `resolve` deliberately takes only the caller's requested
//! value and the host's available parallelism; it does not read any platform budget.

use std::sync::OnceLock;

use crate::derive::DeriveError;

/// Absolute ceiling on a requested native thread count, independent of host topology.
///
/// An absolute ceiling (rather than a multiple of `host_available`) keeps the "excessive"
/// rejection deterministic across machines: a value is rejected identically whether the test
/// runs on a 4-core CI box or a 64-core host, so the coded error is reproducible. 1024 is far
/// above any single-org box's real core count (the product's own scope note caps at a
/// conservative single host), while still refusing a pathological value that would try to spawn
/// an effectively unbounded number of OS threads.
const MAX_NATIVE_THREADS: i64 = 1024;

/// Default native-mask thread knee: none. The ceiling is the absolute thread cap, so with the env
/// override unset a request is limited only by the host's usable cores.
///
/// The old default of 4 came from one 2026-09-21 sweep on an 8-core box (t4 beat t8 at 100M rows)
/// and left every larger host at 4 threads; the Dell measured 150 ns/row at 4 threads against 64
/// at 26. Small batches no longer pay for spawn cost because `balanced_row_ranges` keeps a floor of
/// rows per range. [`NATIVE_MASK_THREAD_KNEE_ENV`] still caps a host where more threads lose.
const DEFAULT_NATIVE_MASK_THREAD_KNEE: usize = MAX_NATIVE_THREADS as usize;

/// Env var that overrides [`DEFAULT_NATIVE_MASK_THREAD_KNEE`] for other host classes.
const NATIVE_MASK_THREAD_KNEE_ENV: &str = "DECOY_NATIVE_MASK_THREAD_KNEE";

/// The knee resolved from the environment, parsed at most once per process.
///
/// A `OnceLock` so the process-wide cap is read exactly once and cannot drift mid-run: every
/// `resolve` after the first reuses the cached outcome. An invalid override caches (and re-returns)
/// the coded error rather than falling back silently, mirroring how [`shared_native_pool`] caches a
/// build failure.
static NATIVE_MASK_THREAD_KNEE: OnceLock<Result<usize, DeriveError>> = OnceLock::new();

/// Parse a raw `DECOY_NATIVE_MASK_THREAD_KNEE` value into an effective knee.
///
/// Pure (no env read) so the semantics are exhaustively testable without a process-global race:
/// - `None` (var absent) -> [`DEFAULT_NATIVE_MASK_THREAD_KNEE`],
/// - a decimal integer in `1..=MAX_NATIVE_THREADS` -> that value,
/// - anything else (unparseable, `< 1`, `> MAX_NATIVE_THREADS`) -> a coded
///   `native_mask_thread_knee_invalid` [`DeriveError`], never a silent fallback.
fn parse_native_mask_thread_knee(raw: Option<&str>) -> Result<usize, DeriveError> {
    match raw {
        None => Ok(DEFAULT_NATIVE_MASK_THREAD_KNEE),
        Some(text) => match text.trim().parse::<i64>() {
            Ok(v) if (1..=MAX_NATIVE_THREADS).contains(&v) => Ok(v as usize),
            _ => Err(DeriveError::new(
                "native_mask_thread_knee_invalid",
                "DECOY_NATIVE_MASK_THREAD_KNEE must be an integer in 1..=1024",
            )),
        },
    }
}

/// Map a raw [`std::env::var`] outcome to an effective knee.
///
/// Pure (takes the outcome, does not read the env) so every `VarError` arm is testable, including
/// the non-UTF-8 one that has no `&str` form. The fail-closed contract is that a value that is SET
/// but unusable never falls back to the default:
/// - `Ok(v)` -> [`parse_native_mask_thread_knee`]`(Some(&v))`,
/// - `Err(NotPresent)` (var absent) -> [`parse_native_mask_thread_knee`]`(None)` (the default),
/// - `Err(NotUnicode(_))` (set but not UTF-8) -> the coded `native_mask_thread_knee_invalid` error,
///   NOT the default (a set-but-garbage override is a misconfiguration, not an absent one).
fn knee_from_env_result(var: Result<String, std::env::VarError>) -> Result<usize, DeriveError> {
    match var {
        Ok(value) => parse_native_mask_thread_knee(Some(&value)),
        Err(std::env::VarError::NotPresent) => parse_native_mask_thread_knee(None),
        Err(std::env::VarError::NotUnicode(_)) => Err(DeriveError::new(
            "native_mask_thread_knee_invalid",
            "DECOY_NATIVE_MASK_THREAD_KNEE must be an integer in 1..=1024",
        )),
    }
}

/// The effective native-mask thread knee for this process, parsed once from the environment.
///
/// Reads [`NATIVE_MASK_THREAD_KNEE_ENV`] on the first call and caches the outcome (value or coded
/// error) for the process lifetime. See [`knee_from_env_result`] for the fail-closed semantics.
fn native_mask_thread_knee() -> Result<usize, DeriveError> {
    NATIVE_MASK_THREAD_KNEE
        .get_or_init(|| knee_from_env_result(std::env::var(NATIVE_MASK_THREAD_KNEE_ENV)))
        .clone()
}

/// A validated native thread budget: an approved worker-thread count that is always `>= 1`.
///
/// Construct with [`NativeThreadBudget::resolve`]; the invariant (`threads >= 1`, `threads <=
/// MAX_NATIVE_THREADS`) holds for every value that exists, so the one-thread deterministic mode
/// is always representable and downstream code never has to defend against zero.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct NativeThreadBudget {
    threads: usize,
}

impl NativeThreadBudget {
    /// Resolve a caller-supplied request into a validated, clamped budget.
    ///
    /// `requested` is the raw engine argument (a Python `int` or `None` at the PyO3 boundary):
    /// - `None` resolves to the deterministic default of **1 thread** (before the clamp below).
    ///   One thread is the default (rather than `host_available`) so the out-of-the-box native
    ///   path stays byte-identical to sequential execution and to the one-thread mode the parity
    ///   gate pins as ground truth; a caller opts into parallelism explicitly by passing a count.
    /// - `Some(v)` with `v >= 1` and `v <= MAX_NATIVE_THREADS` is the validated request.
    ///
    /// The validated request is then clamped down (never up) to the smaller of the real host
    /// parallelism and the [thread knee](DEFAULT_NATIVE_MASK_THREAD_KNEE) (none unless the env sets one):
    /// `effective = min(requested_or_default, host_available, knee)`. This is the ONE engine-side
    /// enforcement point so no caller can exceed the knee, and it is shared by `derive_batch`
    /// (hash) and `derive_index_batch` (faker/index) alike. Because a native masking job derives
    /// each row independently and arbitrates errors by lowest row index, thread count never
    /// affects output bytes, so this clamp is parity-neutral by construction: it changes speed,
    /// never results.
    ///
    /// Rejections carry a coded, value-free [`DeriveError`] (the redacted-error contract: the
    /// offending value is never echoed into the detail string):
    /// - `native_threads_zero` for `0`,
    /// - `native_threads_negative` for any negative value,
    /// - `native_threads_excessive` for a value above `MAX_NATIVE_THREADS`,
    /// - `native_mask_thread_knee_invalid` if the `DECOY_NATIVE_MASK_THREAD_KNEE` override is set
    ///   to an invalid value (see [`parse_native_mask_thread_knee`]).
    pub fn resolve(
        requested: Option<i64>,
        host_available: usize,
    ) -> Result<NativeThreadBudget, DeriveError> {
        // Request-validation-first is a STRUCTURAL guarantee, not just an error-precedence one:
        // `native_mask_thread_knee` is passed as a function and only invoked once the request is
        // known valid, so an invalid request never reads the env or initializes the knee OnceLock.
        Self::resolve_from_knee(requested, host_available, native_mask_thread_knee)
    }

    /// [`resolve`](Self::resolve) against this process's `available_parallelism`.
    ///
    /// The one place the kernels read the host parallelism for a per-call budget.
    pub fn resolve_on_host(requested: Option<i64>) -> Result<NativeThreadBudget, DeriveError> {
        let host_available = std::thread::available_parallelism()
            .map(|n| n.get())
            .unwrap_or(1);
        Self::resolve(requested, host_available)
    }

    /// [`resolve`](Self::resolve) with the knee supplied as an already-resolved value.
    ///
    /// A test-only helper so the clamp arithmetic is unit-testable against a chosen knee without
    /// the process-global `OnceLock` (env-independent, hence hermetic). Production always resolves
    /// the knee from the environment via [`resolve`].
    #[cfg(test)]
    fn resolve_with_knee(
        requested: Option<i64>,
        host_available: usize,
        knee: usize,
    ) -> Result<NativeThreadBudget, DeriveError> {
        Self::resolve_from_knee(requested, host_available, || Ok(knee))
    }

    /// The shared body of [`resolve`] and [`resolve_with_knee`]: validate the request FIRST, and
    /// only then call `knee` to resolve the effective knee, then clamp.
    ///
    /// `knee` is a closure, not a value, so it is not evaluated until after `validate_requested`
    /// succeeds. That is what makes "validate first" structural: [`resolve`] passes
    /// [`native_mask_thread_knee`] itself, so a bad request short-circuits before the env or the
    /// OnceLock is ever touched; [`resolve_with_knee`] passes `|| Ok(knee)` for hermetic tests.
    fn resolve_from_knee<F>(
        requested: Option<i64>,
        host_available: usize,
        knee: F,
    ) -> Result<NativeThreadBudget, DeriveError>
    where
        F: FnOnce() -> Result<usize, DeriveError>,
    {
        let requested_or_default = Self::validate_requested(requested)?;
        let knee = knee()?;
        Ok(NativeThreadBudget {
            threads: Self::clamp(requested_or_default, host_available, knee),
        })
    }

    /// Validate a raw request into `requested_or_default` (`None -> 1`), or a coded error.
    ///
    /// Rejections carry a value-free [`DeriveError`] (the redacted-error contract): `0 ->
    /// native_threads_zero`, negative `-> native_threads_negative`, `> MAX_NATIVE_THREADS ->
    /// native_threads_excessive`.
    fn validate_requested(requested: Option<i64>) -> Result<usize, DeriveError> {
        match requested {
            None => Ok(1),
            Some(0) => Err(DeriveError::new(
                "native_threads_zero",
                "native thread count must be at least 1",
            )),
            Some(v) if v < 0 => Err(DeriveError::new(
                "native_threads_negative",
                "native thread count must be positive",
            )),
            Some(v) if v > MAX_NATIVE_THREADS => Err(DeriveError::new(
                "native_threads_excessive",
                "native thread count exceeds the maximum allowed",
            )),
            // `v` is now in `1..=MAX_NATIVE_THREADS`, which fits `usize` on every supported target
            // (usize is at least 32-bit; 1024 fits trivially).
            Some(v) => Ok(v as usize),
        }
    }

    /// `min(requested_or_default, host_available, knee)`, floored at 1.
    ///
    /// Both `host_available` and `knee` are `.max(1)`ed so the `threads >= 1` invariant holds even
    /// for a degenerate `0` argument (a `0` knee would otherwise reach `rayon::num_threads(0)`,
    /// which spawns an UNBOUNDED pool). `requested_or_default` is already `>= 1`.
    fn clamp(requested_or_default: usize, host_available: usize, knee: usize) -> usize {
        requested_or_default
            .min(host_available.max(1))
            .min(knee.max(1))
    }

    /// The process-capacity budget: `host_available` clamped to `1..=MAX_NATIVE_THREADS`.
    ///
    /// This sizes the single shared pool ([`shared_native_pool`]), and is deliberately distinct
    /// from [`resolve`](Self::resolve)'s `None` default of 1: the shared pool is the whole
    /// process's parallel capacity (so a large job can actually use the cores), while a per-job
    /// `native_threads` request stays opt-in. Lowering this to a platform-worker budget is the
    /// carried-forward platform-precedence lane.
    pub fn for_host(host_available: usize) -> NativeThreadBudget {
        let threads = host_available.clamp(1, MAX_NATIVE_THREADS as usize);
        NativeThreadBudget { threads }
    }

    /// The approved worker-thread count. Always `>= 1`.
    pub fn threads(&self) -> usize {
        self.threads
    }
}

/// Owns the single long-lived Rayon thread pool built from a [`NativeThreadBudget`].
///
/// Built ONCE (see the module doc on ownership + lifetime) and reused; never rebuilt per batch.
/// The batch loops run two or more work ranges on it through `install`; zero or one range runs
/// serially without building it.
pub struct NativeThreadPool {
    pool: rayon::ThreadPool,
}

impl NativeThreadPool {
    /// Build the pool with exactly `budget.threads()` worker threads.
    ///
    /// `pub(crate)` on purpose: the ONLY production path to a pool is [`shared_native_pool`],
    /// which builds one shared instance. Keeping the constructor crate-internal makes it
    /// structurally impossible for a caller to build a per-batch or per-job pool
    /// that would multiply the native-thread count across concurrent jobs.
    ///
    /// Returns a coded `native_thread_pool_build` [`DeriveError`] if Rayon cannot build the pool
    /// (e.g. the OS refuses the thread allocation), so a pool-construction failure surfaces on
    /// the same coded-error path as budget validation rather than panicking.
    pub(crate) fn new(budget: &NativeThreadBudget) -> Result<NativeThreadPool, DeriveError> {
        let pool = rayon::ThreadPoolBuilder::new()
            .num_threads(budget.threads())
            .build()
            .map_err(|e| {
                DeriveError::new(
                    "native_thread_pool_build",
                    format!("failed to build the native thread pool: {e}"),
                )
            })?;
        Ok(NativeThreadPool { pool })
    }

    /// The number of worker threads the owned pool actually holds.
    pub fn current_num_threads(&self) -> usize {
        self.pool.current_num_threads()
    }

    /// Run `op` inside the owned pool. The batch loops use this to run their parallel work ranges.
    pub fn install<Op, R>(&self, op: Op) -> R
    where
        Op: FnOnce() -> R + Send,
        R: Send,
    {
        self.pool.install(op)
    }
}

/// The one process-wide native thread pool, built once and shared by every native job.
static SHARED_POOL: OnceLock<Result<NativeThreadPool, DeriveError>> = OnceLock::new();

/// Return the single shared native thread pool, building it on first call.
///
/// This is the ONLY production path to a `NativeThreadPool` (its constructor is crate-internal),
/// so the aggregate native-thread count is bounded across concurrent jobs by construction: there
/// is exactly one pool, sized once to the host's available parallelism (the process capacity).
/// The batch loops drive two or more parallel ranges by calling [`NativeThreadPool::install`] on
/// this instance (zero or one range runs serially without building it); a per-job `native_threads` budget caps the work WITHIN the shared pool, it never
/// sizes a separate pool.
///
/// Sizing note: rayon pools are fixed-size at build, so the first call fixes the size for the
/// process lifetime. Sizing to host cores here (not the first job's per-job argument) avoids a
/// small first job pinning the whole process to one thread. Lowering this to a platform-worker
/// budget is the carried-forward platform-precedence lane. A build failure is cached and
/// returned as the coded `native_thread_pool_build` error on every call (rather than retried),
/// so the failure is deterministic.
pub fn shared_native_pool() -> Result<&'static NativeThreadPool, DeriveError> {
    SHARED_POOL
        .get_or_init(|| {
            let host = std::thread::available_parallelism()
                .map(|n| n.get())
                .unwrap_or(1);
            NativeThreadPool::new(&NativeThreadBudget::for_host(host))
        })
        .as_ref()
        .map_err(|e| e.clone())
}

#[cfg(test)]
mod tests {
    use super::*;

    // The clamp-arithmetic tests below use `resolve_with_knee` with an explicit knee so they are
    // hermetic against a set `DECOY_NATIVE_MASK_THREAD_KNEE`; the real `resolve` -> env -> OnceLock
    // path is owned by the parse tests + `knee_env_*` + `resolve_wires_the_env_knee_end_to_end`.
    // A fixed knee of 4 so the clamp arithmetic stays pinned whatever the production default is.
    const TEST_KNEE: usize = 4;

    #[test]
    fn none_resolves_to_deterministic_default_of_one() {
        let budget = NativeThreadBudget::resolve_with_knee(None, 8, TEST_KNEE).expect("None valid");
        assert_eq!(budget.threads(), 1);
    }

    #[test]
    fn one_thread_mode_is_supported() {
        let budget =
            NativeThreadBudget::resolve_with_knee(Some(1), 8, TEST_KNEE).expect("1 is valid");
        assert_eq!(budget.threads(), 1);
    }

    #[test]
    fn valid_values_below_the_clamps_resolve_unchanged() {
        // With the default knee (4) and a roomy host, a request at or below the knee is granted
        // as-is; only requests above a clamp get lowered (covered by the clamp tests below).
        for v in [1_i64, 2, 4] {
            let budget = NativeThreadBudget::resolve_with_knee(Some(v), 8, TEST_KNEE)
                .unwrap_or_else(|_| panic!("{v} should be valid"));
            assert_eq!(budget.threads(), v as usize);
        }
    }

    #[test]
    fn resolve_clamps_a_request_above_the_knee_down_to_the_knee() {
        // With a knee of 4, a request of 8 on an 8-core host is granted 4.
        let budget = NativeThreadBudget::resolve_with_knee(Some(8), 8, TEST_KNEE)
            .expect("8 is a valid request");
        assert_eq!(budget.threads(), TEST_KNEE);
        // The absolute-max request is likewise clamped to the knee, not granted verbatim.
        let budget = NativeThreadBudget::resolve_with_knee(Some(MAX_NATIVE_THREADS), 64, TEST_KNEE)
            .expect("max is a valid request");
        assert_eq!(budget.threads(), TEST_KNEE);
    }

    #[test]
    fn resolve_grants_a_request_below_both_clamps_unchanged() {
        // requested 2 <= host 8 and <= knee 4 -> 2.
        let budget =
            NativeThreadBudget::resolve_with_knee(Some(2), 8, TEST_KNEE).expect("2 is valid");
        assert_eq!(budget.threads(), 2);
    }

    #[test]
    fn resolve_clamps_to_host_available_when_it_is_the_lowest() {
        // host_available 3 is below both the request (8) and the knee (4), so it wins.
        let budget =
            NativeThreadBudget::resolve_with_knee(Some(8), 3, TEST_KNEE).expect("8 is valid");
        assert_eq!(budget.threads(), 3);
    }

    #[test]
    fn resolve_wires_the_env_knee_end_to_end() {
        // The one test that drives the real `resolve` -> env -> OnceLock path. No test sets the
        // env var, so there is no knee: a request of 8 on an 8-core host is granted all 8, and a
        // request above the host is still cut to the host.
        let budget = NativeThreadBudget::resolve(Some(8), 8).expect("8 is a valid request");
        assert_eq!(budget.threads(), 8);
        let budget = NativeThreadBudget::resolve(Some(64), 26).expect("64 is a valid request");
        assert_eq!(budget.threads(), 26);
    }

    #[test]
    fn resolve_with_knee_lets_an_override_move_the_cap() {
        // A raised knee (8) grants a request of 8 that a knee of 4 would clamp to 4,
        // proving a knee changes the effective cap. Host must be >= 8 to see it.
        let raised = NativeThreadBudget::resolve_with_knee(Some(8), 8, 8).expect("valid");
        assert_eq!(raised.threads(), 8);
        let defaulted = NativeThreadBudget::resolve_with_knee(Some(8), 8, 4).expect("valid");
        assert_eq!(defaulted.threads(), 4);
        // The knee only lowers: a raised knee never grants above the request or the host.
        assert_eq!(
            NativeThreadBudget::resolve_with_knee(Some(2), 8, 8)
                .unwrap()
                .threads(),
            2
        );
        assert_eq!(
            NativeThreadBudget::resolve_with_knee(Some(16), 6, 8)
                .unwrap()
                .threads(),
            6
        );
    }

    #[test]
    fn resolve_with_knee_still_validates_the_request_before_clamping() {
        // The request-validation errors are unchanged and fire regardless of the knee.
        assert_eq!(
            NativeThreadBudget::resolve_with_knee(Some(0), 8, 8)
                .unwrap_err()
                .code,
            "native_threads_zero"
        );
        assert_eq!(
            NativeThreadBudget::resolve_with_knee(Some(-1), 8, 8)
                .unwrap_err()
                .code,
            "native_threads_negative"
        );
        assert_eq!(
            NativeThreadBudget::resolve_with_knee(Some(MAX_NATIVE_THREADS + 1), 8, 8)
                .unwrap_err()
                .code,
            "native_threads_excessive"
        );
    }

    #[test]
    fn resolve_with_knee_holds_the_at_least_one_invariant() {
        // A degenerate host_available of 0 cannot drop the budget below 1.
        assert_eq!(
            NativeThreadBudget::resolve_with_knee(None, 0, 4)
                .unwrap()
                .threads(),
            1
        );
        assert_eq!(
            NativeThreadBudget::resolve_with_knee(Some(8), 0, 4)
                .unwrap()
                .threads(),
            1
        );
        // A degenerate knee of 0 likewise cannot: without the `knee.max(1)` floor this would
        // return a 0-thread budget that reaches `rayon::num_threads(0)` and spawns an unbounded
        // pool. The parser guards knee >= 1 in production, but the clamp must not depend on that.
        assert!(
            NativeThreadBudget::resolve_with_knee(Some(8), 8, 0)
                .unwrap()
                .threads()
                >= 1
        );
    }

    #[test]
    fn resolve_validates_the_request_before_resolving_the_knee() {
        // Structural guarantee: for an invalid request the knee closure is NEVER called, so no env
        // read or OnceLock init happens, and the request error surfaces. A `Cell` records whether
        // the closure ran.
        use std::cell::Cell;
        for (req, expected) in [
            (Some(0_i64), "native_threads_zero"),
            (Some(-1), "native_threads_negative"),
            (Some(MAX_NATIVE_THREADS + 1), "native_threads_excessive"),
        ] {
            let consulted = Cell::new(false);
            let err = NativeThreadBudget::resolve_from_knee(req, 8, || {
                consulted.set(true);
                Ok(4)
            })
            .unwrap_err();
            assert_eq!(err.code, expected, "request error must win over the knee");
            assert!(
                !consulted.get(),
                "knee must not be consulted when the request is invalid"
            );
        }
        // A VALID request DOES consult the knee, and a knee error then surfaces (proving the knee
        // is reached only after the request is known good).
        let consulted = Cell::new(false);
        let err = NativeThreadBudget::resolve_from_knee(Some(4), 8, || {
            consulted.set(true);
            Err(DeriveError::new(
                "native_mask_thread_knee_invalid",
                "bad knee",
            ))
        })
        .unwrap_err();
        assert!(consulted.get(), "a valid request must consult the knee");
        assert_eq!(err.code, "native_mask_thread_knee_invalid");
    }

    #[test]
    fn knee_env_parsing_has_defined_semantics() {
        // Absent -> the calibrated default.
        assert_eq!(
            parse_native_mask_thread_knee(None).unwrap(),
            DEFAULT_NATIVE_MASK_THREAD_KNEE
        );
        // A valid override in range -> that value (surrounding whitespace tolerated).
        assert_eq!(parse_native_mask_thread_knee(Some("8")).unwrap(), 8);
        assert_eq!(parse_native_mask_thread_knee(Some(" 2 ")).unwrap(), 2);
        assert_eq!(
            parse_native_mask_thread_knee(Some(&MAX_NATIVE_THREADS.to_string())).unwrap(),
            MAX_NATIVE_THREADS as usize
        );
        // Invalid / out-of-range -> a coded error, never a silent fallback to the default.
        for raw in ["0", "-1", "1025", "abc", "", "4.5", "0x4"] {
            let err = parse_native_mask_thread_knee(Some(raw))
                .expect_err("invalid override must be a coded error");
            assert_eq!(
                err.code, "native_mask_thread_knee_invalid",
                "override {raw:?} should be rejected"
            );
        }
    }

    #[test]
    fn knee_from_env_result_maps_present_and_absent_arms() {
        // Absent -> the default; a valid set value -> that value; a set-but-invalid value -> the
        // coded error (never the default).
        assert_eq!(
            knee_from_env_result(Err(std::env::VarError::NotPresent)).unwrap(),
            DEFAULT_NATIVE_MASK_THREAD_KNEE
        );
        assert_eq!(knee_from_env_result(Ok("8".to_string())).unwrap(), 8);
        assert_eq!(
            knee_from_env_result(Ok("0".to_string())).unwrap_err().code,
            "native_mask_thread_knee_invalid"
        );
    }

    #[cfg(unix)]
    #[test]
    fn knee_from_env_result_rejects_a_non_utf8_value() {
        // A set-but-non-UTF-8 override is a misconfiguration, not an absent one: it must fail
        // closed to the coded error rather than silently falling back to the default. `.ok()`
        // (the earlier bug) would have collapsed this into `None` == absent.
        use std::ffi::OsString;
        use std::os::unix::ffi::OsStringExt;
        let non_utf8 = OsString::from_vec(vec![0x66, 0x80, 0x80]); // 0x80 is not valid UTF-8
        let err = knee_from_env_result(Err(std::env::VarError::NotUnicode(non_utf8))).unwrap_err();
        assert_eq!(err.code, "native_mask_thread_knee_invalid");
    }

    #[test]
    fn knee_env_is_read_once_and_matches_the_default_when_unset() {
        // No test sets the real env var, so the cached process-wide knee is the default. This
        // exercises the `OnceLock` path itself (the clamp tests use `resolve_with_knee` to stay
        // race-free); the exhaustive env semantics are covered by the pure parser test above.
        assert_eq!(
            native_mask_thread_knee().expect("knee resolves"),
            DEFAULT_NATIVE_MASK_THREAD_KNEE
        );
    }

    #[test]
    fn threads_is_always_at_least_one() {
        assert!(
            NativeThreadBudget::resolve_with_knee(None, 1, TEST_KNEE)
                .unwrap()
                .threads()
                >= 1
        );
        assert!(
            NativeThreadBudget::resolve_with_knee(Some(1), 1, TEST_KNEE)
                .unwrap()
                .threads()
                >= 1
        );
    }

    #[test]
    fn zero_is_rejected_with_code() {
        let err = NativeThreadBudget::resolve_with_knee(Some(0), 8, TEST_KNEE).unwrap_err();
        assert_eq!(err.code, "native_threads_zero");
        // Redacted-error contract: the detail never echoes the offending value.
        assert!(!err.detail.contains('0'));
    }

    #[test]
    fn negative_is_rejected_with_code() {
        for v in [-1_i64, -8, i64::MIN] {
            let err = NativeThreadBudget::resolve_with_knee(Some(v), 8, TEST_KNEE).unwrap_err();
            assert_eq!(err.code, "native_threads_negative");
        }
    }

    #[test]
    fn excessive_is_rejected_with_code() {
        for v in [MAX_NATIVE_THREADS + 1, i64::MAX] {
            let err = NativeThreadBudget::resolve_with_knee(Some(v), 8, TEST_KNEE).unwrap_err();
            assert_eq!(err.code, "native_threads_excessive");
        }
    }

    #[test]
    fn pool_honors_the_thread_budget_it_is_given() {
        // `NativeThreadPool::new` is the unit here: build with a synthetic, un-clamped budget (a
        // knee/host high enough that the resolve-time clamp does not lower the request) and assert
        // the pool holds exactly that many workers.
        for v in [1_usize, 2, 4, 8] {
            let budget = NativeThreadBudget::resolve_with_knee(Some(v as i64), 16, 16).unwrap();
            let pool = NativeThreadPool::new(&budget).expect("pool builds");
            assert_eq!(pool.current_num_threads(), v);
        }
    }

    #[test]
    fn pool_install_runs_work_on_the_owned_pool() {
        let budget = NativeThreadBudget::resolve_with_knee(Some(2), 8, TEST_KNEE).unwrap();
        let pool = NativeThreadPool::new(&budget).unwrap();
        // Smoke: the owned pool executes a closure and reports its own thread count from inside.
        let inside = pool.install(rayon::current_num_threads);
        assert_eq!(inside, 2);
    }

    #[test]
    fn for_host_clamps_to_the_budget_range() {
        assert_eq!(NativeThreadBudget::for_host(0).threads(), 1);
        assert_eq!(NativeThreadBudget::for_host(4).threads(), 4);
        assert_eq!(
            NativeThreadBudget::for_host(usize::MAX).threads(),
            MAX_NATIVE_THREADS as usize
        );
    }

    #[test]
    fn shared_native_pool_is_one_instance_across_calls() {
        // The enforced single-owner: every call returns the same pool, so concurrent jobs share
        // one pool and the aggregate native-thread count is bounded by construction.
        let a = shared_native_pool().expect("shared pool builds");
        let b = shared_native_pool().expect("shared pool builds");
        assert!(
            std::ptr::eq(a, b),
            "shared_native_pool must return the same instance"
        );
        assert!(a.current_num_threads() >= 1);
    }
}
