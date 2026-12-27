"""Safe Harbor (HIPAA 45 CFR 164.514(b)(2)) invariant for the test-flight suite.

Extracted from _invariants.py (module-split note in that file's docstring).

TH-2.3 / P1-6 hardens two things:

  - Prefix-at-any-length leak scan. The old check only scanned values of
    EXACTLY length 5 (a full ZIP5). With this suite's row counts (<=20,000),
    geo_generalize's own cascade resolves most NON-restricted rows to the
    3-char zip3 level: the zip3 cascade level's effective-count shortcut
    (``max(20000, count) >= k_threshold``) trivially passes for any
    k_threshold <= 20,000 (see
    decoy_engine.transforms.geo_generalize._cascade_one_row), so full ZIP5
    almost never survives in this fixture's output regardless of whether
    Safe Harbor logic is correct. A restricted-skip regression would
    therefore leak a bare 3-char prefix or a zip+4-shaped value
    ("03601-1234") that the old length==5 check could never see. The new
    check flags ANY string of length >= 3 whose first 3 characters are a
    restricted prefix.
  - Independent suppression count. Cross-checks the actual output values
    (counting the literal "" suppression marker geo_generalize writes --
    decoy_engine.transforms.geo_generalize._SUPPRESS_VALUE) against BOTH the
    planted count and the engine's own self-reported rows_suppressed
    detail, rather than trusting the self-reported detail alone (the engine
    grading its own homework).
"""

from __future__ import annotations

from typing import Any

from ._spec import SafeHarborSpec

# ZIP3 prefixes that must never be written: 20,000 people or fewer in the 2020 Census (first
# row), on the earlier list from 2000 Census data (second row), or without a census count.
# Written out here and not read from the engine, so the check does not depend on what it checks.
RESTRICTED_ZIP3_PREFIXES: frozenset[str] = frozenset(
    [
        "036",
        "059",
        "102",
        "202",
        "203",
        "204",
        "205",
        "369",
        "556",
        "692",
        "753",
        "772",
        "821",
        "823",
        "878",
        "879",
        "884",
        "893",
        "063",
        "790",
        "830",
        "831",
        "890",
        "000",
        "001",
        "002",
        "003",
        "004",
        "005",
        "008",
        "055",
        "090",
        "091",
        "092",
        "093",
        "094",
        "095",
        "096",
        "097",
        "098",
        "099",
        "192",
        "213",
        "269",
        "311",
        "332",
        "340",
        "343",
        "345",
        "348",
        "353",
        "375",
        "399",
        "419",
        "428",
        "429",
        "459",
        "509",
        "517",
        "518",
        "519",
        "529",
        "533",
        "536",
        "552",
        "555",
        "568",
        "569",
        "578",
        "579",
        "589",
        "621",
        "632",
        "642",
        "643",
        "649",
        "659",
        "663",
        "682",
        "694",
        "695",
        "696",
        "697",
        "698",
        "699",
        "702",
        "709",
        "715",
        "732",
        "733",
        "742",
        "771",
        "817",
        "818",
        "819",
        "839",
        "842",
        "848",
        "849",
        "854",
        "858",
        "861",
        "862",
        "866",
        "867",
        "868",
        "869",
        "872",
        "876",
        "885",
        "886",
        "887",
        "888",
        "889",
        "892",
        "896",
        "899",
        "901",
        "909",
        "929",
        "938",
        "942",
        "962",
        "963",
        "964",
        "965",
        "966",
        "969",
        "987",
    ]
)


def next_unrestricted_zip3(prefix: str) -> str:
    """`prefix`, or the next higher prefix that may be written. Draws no random number."""
    while prefix in RESTRICTED_ZIP3_PREFIXES:
        prefix = f"{int(prefix) + 1:03d}"
    return prefix


def check_safe_harbor(
    job_name: str,
    spec: list[SafeHarborSpec],
    result: Any,
) -> None:
    """Assert Safe Harbor suppression: no restricted-prefix leak, counts agree.

    For each SafeHarborSpec:
    - Assert no output value STARTS WITH a restricted ZIP3 prefix at any
      length >= 3 (TH-2.3 / P1-6): catches a full ZIP5, a bare zip3, and a
      zip+4 shape alike.
    - Assert an INDEPENDENT count of actual suppressed values ("" -- the
      literal value geo_generalize writes for a suppressed row) in the
      output column equals planted_restricted_zip3_count.
    - Cross-check that independent count against the engine's own
      geo_generalize_cascade QualityWarning detail (rows_suppressed); a
      disagreement between the two means the engine's bookkeeping does not
      match its own output data.
    - Assert expected_suppressions matches both counts.

    Args:
        job_name: Job name for error messages.
        spec: List of SafeHarborSpec from the manifest invariants.
        result: ExecutionResult carrying masked outputs and quality_metrics warnings.

    Raises:
        AssertionError: If a restricted prefix leaks, counts disagree, or
            counts mismatch the planted/expected values.
    """
    geo_warnings = [w for w in result.warnings if w.code == "geo_generalize_cascade"]

    for sh in spec:
        tbl = result.outputs.get(sh.table)
        assert tbl is not None, (
            f"[{job_name}] safe_harbor: table '{sh.table}' not in result.outputs."
        )
        out_values: list[Any] = tbl.column(sh.column).to_pylist()

        # 1. No value at ANY length >= 3 starts with a restricted prefix.
        leaked = [
            v
            for v in out_values
            if isinstance(v, str) and len(v) >= 3 and v[:3] in RESTRICTED_ZIP3_PREFIXES
        ]
        assert len(leaked) == 0, (
            f"[{job_name}] safe_harbor: {sh.table}.{sh.column}: "
            f"{len(leaked)} restricted-prefix value(s) leaked into output (checked "
            f"at any length >= 3, not only full ZIP5): {leaked[:5]}. "
            f"geo_generalize should have generalized past zip3 or suppressed all "
            f"restricted-prefix rows."
        )

        # 2. Independent suppression count computed from the actual output
        #    data, NOT the engine's self-reported rows_suppressed detail.
        independent_suppressed = sum(1 for v in out_values if isinstance(v, str) and v == "")
        assert independent_suppressed == sh.planted_restricted_zip3_count, (
            f"[{job_name}] safe_harbor: {sh.table}.{sh.column}: "
            f"independent output-value suppressed count={independent_suppressed} != "
            f"planted_restricted_zip3_count={sh.planted_restricted_zip3_count}. "
            f"Counted directly from output values (v == ''), not from engine "
            f"self-reported bookkeeping."
        )

        # 3. Engine self-report cross-check.
        col_warnings = [w for w in geo_warnings if w.column == sh.column]
        assert col_warnings, (
            f"[{job_name}] safe_harbor: {sh.table}.{sh.column}: "
            f"no geo_generalize_cascade QualityWarning found for column '{sh.column}'. "
            f"Expected at least {sh.planted_restricted_zip3_count} suppressed rows. "
            f"Available warnings: {[w.code for w in result.warnings]}"
        )
        self_reported_suppressed = int(col_warnings[0].detail.get("rows_suppressed", 0))

        assert self_reported_suppressed == independent_suppressed, (
            f"[{job_name}] safe_harbor: {sh.table}.{sh.column}: "
            f"engine self-reported suppressed_count={self_reported_suppressed} != "
            f"independent output-value count={independent_suppressed}. "
            f"The rows_suppressed detail disagrees with the actual output data "
            f"(TH-2.3: the engine's own bookkeeping is not trusted alone)."
        )
        assert self_reported_suppressed == sh.expected_suppressions, (
            f"[{job_name}] safe_harbor: {sh.table}.{sh.column}: "
            f"suppressed_count={self_reported_suppressed} != "
            f"expected_suppressions={sh.expected_suppressions}."
        )
