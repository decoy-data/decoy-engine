"""Entry point for the Decoy acceptance test-flight suite.

Runs the multi-job suite that proves engine Phase-5 strategies compose,
post-run distribution is intact, and relationships hold. Intended as a
deliberate pre-merge gate, not a per-commit hook.

Usage:
    python scripts/test_flight.py
    python scripts/test_flight.py --job a_healthcare_claims

Exit code:
    0 -- all jobs passed.
    1 -- one or more jobs failed.

Alternative entry for pytest-style sub-selection:
    pytest testflight -m testflight
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Ensure the repo root is on sys.path so `testflight` and `decoy_engine`
# packages are importable when the script is invoked directly.
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
if str(_REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT / "src"))

from testflight._fingerprint import (  # noqa: E402
    check_data_digests,
    check_fingerprints,
    coverage_problems,
    load_golden,
    load_golden_data,
    missing_data_jobs,
    write_golden,
)
from testflight._report import render_report  # noqa: E402
from testflight._runner import JOBS_DIR, discover_jobs, run_job, run_suite  # noqa: E402


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="test_flight.py",
        description="Decoy acceptance test-flight suite runner.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Alternative: pytest testflight -m testflight",
    )
    parser.add_argument(
        "--job",
        metavar="NAME",
        help="Run a single job by name (default: all discovered jobs).",
    )
    parser.add_argument(
        "--dump-fixtures",
        action="store_true",
        help=(
            "[DEFERRED] Dump built fixture frames to Parquet in testflight/_artifacts/fixtures/. "
            "Deferred: requires a dry-run path that bypasses pipeline execution; "
            "the fixture builders are already callable directly via fixture.build_X(seed=N)."
        ),
    )
    parser.add_argument(
        "--mutate",
        action="store_true",
        help=(
            "[DEFERRED] Run anti-vacuity mutation controls from test_testflight_teeth.py "
            "as a standalone script step. Deferred: the teeth are already executed by "
            "'pytest testflight -m testflight' and are the canonical gate; a separate "
            "mutation runner would duplicate that gate without adding coverage."
        ),
    )
    parser.add_argument(
        "--update-fingerprints",
        action="store_true",
        help=(
            "Record the TH-2.2 cross-process determinism fingerprint of this run's "
            "job outputs as the new golden (testflight/golden_fingerprints.json), "
            "instead of checking against the existing golden. A deliberate, "
            "reviewable action -- run this after confirming the current output is "
            "correct (e.g. after an intentional fixture or engine change)."
        ),
    )
    parser.add_argument(
        "--accept-data-change",
        metavar="JOB",
        action="append",
        default=[],
        help=(
            "With --update-fingerprints only: let a moved data-only digest of this "
            "recorded job through. May be repeated. Every other job's data-only "
            "digest must still match. For a deliberate value change."
        ),
    )
    return parser.parse_args()


def main() -> int:
    """Run the test-flight suite and return an exit code."""
    args = _parse_args()

    if args.dump_fixtures:
        print(
            "NOTE: --dump-fixtures is deferred. "
            "Fixture frames can be built directly via fixture.build_X(seed=N). "
            "Continuing with normal suite run."
        )
    if args.mutate:
        print(
            "NOTE: --mutate is deferred. "
            "Anti-vacuity teeth run under 'pytest testflight -m testflight'. "
            "Continuing with normal suite run."
        )

    accepted: list[str] = sorted(set(args.accept_data_change))
    if accepted and not args.update_fingerprints:
        print("ERROR: --accept-data-change is valid only with --update-fingerprints.")
        return 1
    if args.job is not None and args.update_fingerprints:
        # The write step needs the full suite; a single-job run would write nothing.
        print(
            "ERROR: --job cannot be combined with --update-fingerprints: "
            "a re-record needs the full suite."
        )
        return 1

    single_job_mode = args.job is not None
    if single_job_mode:
        # Single job mode: no suite-level guard (guard needs all manifests).
        manifests = discover_jobs()
        matching = [m for m in manifests if m.parent.name == args.job]
        if not matching:
            print(f"ERROR: Job '{args.job}' not found. Available jobs:")
            for m in manifests:
                print(f"  {m.parent.name}")
            return 1
        results = [run_job(matching[0])]
    else:
        # Full suite mode (includes suite-level strategy-coverage guard).
        results = run_suite()

    if not results:
        print("No jobs discovered. Add a manifest.yaml under testflight/jobs/.")
        return 0

    report = render_report(results)
    print(report)

    # Write report to testflight/_artifacts/report.md so CI can archive it.
    artifacts_dir = _REPO_ROOT / "testflight" / "_artifacts"
    artifacts_dir.mkdir(exist_ok=True)
    from testflight._report import write_report

    write_report(report, artifacts_dir / "report.md")

    all_passed = all(r.passed for r in results)

    # TH-2.2 / P1-5a: cross-process determinism fingerprint check. Full-suite
    # mode only -- a single-job run (--job) already skips the coverage guard
    # for the same reason (a partial run cannot speak for the whole golden
    # set); see docs/acceptance-test-flight.md merge checklist.
    if not single_job_mode:
        current = {
            r.job_name: r.fingerprint
            for r in results
            if r.job_name != "[suite-guard]" and r.fingerprint
        }
        current_data = {
            r.job_name: r.data_digest
            for r in results
            if r.job_name != "[suite-guard]" and r.data_digest
        }
        if args.update_fingerprints:
            # A re-record may move the combined digest (type-only change) but never a
            # value: the suite must pass, every recorded job must have a fresh digest,
            # and every recorded data-only digest must still match.
            golden = load_golden()
            golden_data = load_golden_data()
            refusals: list[str] = []
            if not all_passed:
                refusals.append("the suite did not pass, so nothing was fingerprinted fully.")
            refusals += coverage_problems(golden, golden_data, current, current_data)
            for job in accepted:
                if job not in golden_data:
                    refusals.append(
                        f"{job}: --accept-data-change names a job with no data-only digest on record."
                    )
                elif current_data.get(job) == golden_data[job]:
                    refusals.append(
                        f"{job}: --accept-data-change names a job whose data-only digest did not move."
                    )
            if accepted:
                # An accepting write touches only the named jobs, so a job the golden
                # does not hold yet cannot ride along: record it in a run of its own.
                refusals += [
                    f"{job}: new job, not on record. Record it without --accept-data-change."
                    for job in sorted(set(current) - set(golden))
                ]
            refusals += check_data_digests(
                {j: d for j, d in current_data.items() if j not in accepted}, golden_data
            )
            # A first data digest has nothing to compare, so it may only be recorded
            # for a job whose combined digest still equals the stored one.
            refusals += [
                f"{job}: no data-only digest on record and the combined digest moved, "
                f"so a value change cannot be ruled out."
                for job in missing_data_jobs(golden, golden_data, current)
                if current[job] != golden[job]
            ]
            if refusals:
                print("\nFINGERPRINTS: re-record refused:")
                for p in refusals:
                    print(f"  - {p}")
                return 1
            for job in accepted:
                print(f"FINGERPRINTS: data-only change accepted for {job} (--accept-data-change).")
            if accepted:
                # Behavior 7: only the named jobs' two digests change.
                write_golden(
                    {**golden, **{j: current[j] for j in accepted}},
                    {**golden_data, **{j: current_data[j] for j in accepted}},
                )
                print(
                    f"\nFINGERPRINTS: recorded {len(accepted)} accepted job(s); "
                    f"all other entries unchanged."
                )
            else:
                for job in missing_data_jobs(golden, golden_data, current):
                    print(f"FINGERPRINTS: first data-only digest recorded for {job} (no prior).")
                write_golden(current, current_data)
                print(
                    f"\nFINGERPRINTS: recorded {len(current)} job fingerprint(s) as the "
                    f"new golden (testflight/golden_fingerprints.json)."
                )
        else:
            golden = load_golden()
            if not golden:
                print(
                    "\nFINGERPRINTS: no golden_fingerprints.json on record yet. "
                    "Run with --update-fingerprints to record one deliberately. "
                    "Not treated as a failure (bootstrap case)."
                )
            else:
                golden_data = load_golden_data()
                problems = (
                    check_fingerprints(current, golden)
                    + check_data_digests(current_data, golden_data)
                    + [
                        f"{j}: no data-only digest on record. Run --update-fingerprints "
                        f"to record it deliberately."
                        for j in missing_data_jobs(golden, golden_data, current)
                    ]
                )
                if problems:
                    print("\nFINGERPRINTS: cross-process determinism drift detected:")
                    for p in problems:
                        print(f"  - {p}")
                    all_passed = False
                else:
                    print(f"\nFINGERPRINTS: {len(current)}/{len(current)} match golden.")

    return 0 if all_passed else 1


if __name__ == "__main__":
    sys.exit(main())
