"""Which sentry keys can follow a move, and how each key splits into its parts.

``tests/sentry/_ratchet.py`` loads this file by path, like ``_integrity.py``, so an extracted
base checker uses its own copy. A sentry id in ``IDENTITY`` has keys that name a site in source
(a file, a qualname, a bound); the ratchet may pair a lost and a grown key of that sentry as one
move. An id in ``NO_INFERENCE`` has keys that are not sites, so a new key is always growth.
An id in neither (a new sentry, a typo) is treated as ``NO_INFERENCE`` at run time.

``fields`` is one letter per ``::`` part: P prefix, F file, Q qualname, N qualname or the literal
``None`` (a module-level site), B bound part, M dotted module. ``D`` alone means
``dotted.module.func``. ``root`` is the directory the file part is relative to. A shape with no Q
or N part is a file-level key and moves only with git's rename record.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Identity:
    fields: str
    root: str
    prefixes: frozenset[str] = frozenset()


_E = "src/decoy_engine/"
IDENTITY: dict[str, Identity] = {
    "f29-producer-inventory": Identity("FQBB", _E),
    "f29-consumer-inventory": Identity("FQB", _E),
    "secret-material-census": Identity("FQB", "src/"),
    "module-size": Identity("F", ""),
    "public-import-boundary": Identity("F", _E),
    "exception-hierarchy": Identity("MQ", "src/"),
    "file-access-entry-seams": Identity("D", "src/"),
    "post-scan-route-exempt": Identity("D", "src/"),
    "locator-waivers": Identity("FQB", _E),
    "log-interpolation": Identity("FQB", _E),
    "pandas-imports": Identity("FNB", "src/"),
    "runtime-inference": Identity("FNB", "src/"),
    "eval-sites": Identity("F", _E),
    "declared-type-empty-mapping": Identity("F", _E),
    "physical-seam-connected": Identity("F", _E),
    "wave-b-e0-test-files": Identity("F", ""),
    "handler-row-guard-exempt": Identity("F", _E + "execution/"),
    "private-file-sinks": Identity("PFQBB", "src/", frozenset({"entry"})),
    "gcs-call-kwargs": Identity("FQBB", "src/"),
    "serial-resources": Identity("FQ", ""),
    "reason-policy-single-source": Identity("FQ", ""),
    "reason-unchecked-helpers": Identity("FQ", _E),
    "exception-context": Identity("FQB", "src/"),
    "table-kind-truth-tests": Identity("F", _E),
    "post-scan-pass-through": Identity("FQBB", "src/"),
    "post-scan-commit": Identity("FQBB", "src/"),
    "win32-import-surface": Identity("FB", "src/"),
    "platform-census": Identity("F", "src/"),
    "dir-fd-readers": Identity("F", "src/"),
    "physical-seam-scoped": Identity("FB", ""),
    "canonical-json-choke-point": Identity("FQ", _E),
    "ner-mismatch-single-site": Identity("FQ", _E),
    "validation-route-allowlist": Identity("FQ", _E),
    "snapshot-parse-single-owner": Identity("FQ", _E),
    "parquet-intermediate-writers": Identity("FQ", "src/"),
    "metadata-carrier-allow": Identity("FQ", "src/"),
    "date-shift-window-reader": Identity("FN", _E),
    "group-by-single-reader": Identity("FQ", _E),
    "deterministic-default-readers": Identity("F", _E),
    "faker-keyed-pick-one-predicate": Identity("F", _E + "execution/"),
    "lossless-int-columns": Identity("BFQ", _E),
    "column-shape-classifier": Identity("BF", _E),
    "bucketize-width-contract": Identity("F", _E),
    "output-assembly-one-path": Identity("FQ", _E),
    "output-assembly-exact-path": Identity("FQ", _E),
    "config-refusal-text": Identity("FQB", _E),
    "engine-exception-text-copies": Identity("PFQBB", _E, frozenset({"audit", "extra"})),
    "compile-once": Identity("FQB", _E),
    "locator-grammar": Identity("FQB", _E),
    "cell-text-names": Identity("FQB", _E),
    "source-read-boundary": Identity("FQB", _E),
    "swallowed-broad-except": Identity("F", ""),
    "date-arithmetic-exempt": Identity("FQ", _E),
    "nested-site-walker": Identity("FQ", _E),
}

NO_INFERENCE: dict[str, str] = {
    "f29-reason-baseline": "a reason code, not a site",
    "phase-containment": "a bare name with no location part",
    "validate-no-mutation": "empty baseline",
    "wave-b-string-target-exempt": "no def to compare; the GA stub work owns it",
    "validation-name-messages": "re-keys per site through REKEY_PER_SITE",
    "package-fanout": "git does not report directory renames",
    "import-layers": "an edge, not a site",
    "post-scan-blocking": "empty baseline",
    "post-scan-key-core": "empty baseline",
    "post-scan-reason-identity": "empty baseline",
    "post-scan-gate-applies": "empty baseline",
    "post-scan-model-predicate": "empty baseline",
    "post-scan-readability": "empty baseline",
    "post-scan-route-coverage": "empty baseline",
    "strategy-docs-agree": "the key is documentation text",
    "ci-write-scopes": "workflow permissions need review on a rename",
    "signature-exemptions": "empty baseline",
    "faker-pool-size-one-resolver": "empty baseline",
    "faker-native-allowlist-total": "a provider name with no location part",
    "sentry-limits": "guard keys (GUARD_KEYS), never a move",
    "root-surface": "a bare root name with no location part",
    "root-closure-exclusions": "a dotted class name; a move re-keys it by review",
    "kernel-less-families": "a bare family name with no location part",
    "config-rejection-codes": "a bare reason-code name with no location part",
    "type-roundtrip-drift": "a matrix cell id, not a site",
    "output-type-census": "a census row id, not a site",
    "closed-sources": "a function key with a body hash, not a site that moves; an edit is a new key",
    "reason-summary-literals": "empty baseline",
    "hygiene": "a file and a marker id, not a site in source",
    "old-org-refs": "a file with a hit count; a renamed record needs a reviewed row",
}
