"""code_set strategy (SP-09 / P5.S.code_set.1/2/3-corpus_source).

Replaces a code column value with a different code drawn from a named corpus
(ICD-10, HCPCS, NDC, MCC, or a customer-supplied file). The strategy is
registered in ``execution._strategies`` as of SP-09b and reachable through
the pandas execution adapter. Two modes:

  Mask mode (mode="mask")
    Deterministically picks a replacement code via HMAC-SHA256 of the input
    value. The candidate set is the full corpus MINUS the input code so that
    output is always different from input (domain-exclusion idiom, same
    principle as FPE in transforms/fpe.py). Candidate rows are sorted by code
    (ascending) at load time; HMAC modulo candidate_count selects one. HC-1
    slice 2 perf: the candidate set is never materialized -- precomputed
    indices (``_codeset_index``) locate the input's "hole" in O(1).

  Gen mode (mode="gen")
    Picks one row via ``derive_index`` keyed on the full mask key, the column
    namespace and the source value's bytes (``faker_key_bytes``), never the row
    position. The HKDF+HMAC primitive (``determinism._derive``) makes gen-mode
    columns namespace-bound: two namespaces sharing a key draw decorrelated
    codes. One value gives one code in any row, order, subset or table that
    shares key, namespace and corpus; distinct values vary. Few distinct values
    give few distinct codes. Covered by SEED_PROTOCOL_VERSION (SP-09c).

chapter_preserve (code_set.2)
  When True, restricts the candidate set to corpus rows whose ``chapter``
  value matches the input's chapter. For ICD-10 the chapter is the first
  letter (I21 -> chapter "I"). Fail-closed in two cases:
  - If the input's chapter bucket has only one code (the input itself),
    raises PlanCompileError (sole-member-bucket) because silently returning
    the input would violate the output != input guarantee.
  - If the input's chapter is not present in the corpus at all, raises
    PlanCompileError (code_set_chapter_absent) rather than falling back to
    full-corpus selection, which would silently break the chapter_preserve
    invariant by returning a code from a different chapter.

corpus_source (code_set.3)
  "shipped" (default): loads from ``decoy_engine/codesets/<name>.parquet``.
  "customer:<path>": loads the Parquet file at the given absolute path.
  Customer corpus must have a ``code`` column (string) and, when
  chapter_preserve=True, a ``chapter`` column. A missing ``code`` column or
  an empty corpus raises PlanCompileError (execution-time, pre-mutation,
  fail-closed).

Pattern: HMAC-SHA256-keyed modular selection (RFC 2104,
https://datatracker.ietf.org/doc/html/rfc2104). The same HMAC primitive
used by date_shift, fpe, and joint_mask (SP-08). Gen mode uses
numpy.default_rng for seeded determinism (same as joint_mask SP-08).

SP-06 keyed-access cross-version caveat (inherited from corpus loader):
  Candidate rows are sorted ascending by ``code`` at load time. The HMAC
  digest is reduced modulo candidate_count to select a position in that
  sorted order. This is deterministic WITHIN a corpus version. If rows are
  added or removed (corpus update), candidate_count changes and the same
  input maps to a different output code. Do not assume cross-version output
  stability. See decoy_engine.reference_tables._types.ReferenceTable.keyed_row
  for the general cross-version caveat inherited by this pattern.

Deferred (items remaining after SP-09b handler registration):
  - LOINC, CIP, NUCC, UPC/EAN corpora (P5.S.code_set.3 remainder).
  - CPT/MedDRA bring-your-own documentation.
  - HIPAA pack wiring (P5.PACK.hipaa_tighten, SP-11).

Provenance + scale (HC-1 slice 1, 2026-07-17)
  Every corpus load is validated and cached once per cache key (module-level
  ``_shipped_cache`` for bundled corpora, keyed on resolved path; a bounded
  LRU ``_customer_cache`` for operator-supplied corpora, keyed on resolved
  path + mtime + ctime + size so a file replaced at the same path
  invalidates automatically instead of serving stale rows -- see
  ``_codeset_loader.py``'s module docstring), including a memoized
  ``code -> chapter`` dict built at that same load point -- ``_get_chapter``
  is an O(1) lookup instead of the pre-HC-1 O(n) scan, which is what makes an
  ICD-10-CM-scale (~70k row) corpus viable. Each load also reads the corpus's Parquet
  key/value metadata into a typed ``CodeSetProvenance`` record (see
  ``transforms/_codeset_provenance.py``): a SHIPPED corpus missing required
  provenance fields (source, source_version, effective_date, license) fails
  closed (``code_set_corpus_missing_provenance``, job-fatal); a CUSTOMER
  corpus without provenance only warns (it may legitimately have none), but
  a partial stamp on a customer corpus still fails closed -- see
  ``_validate_provenance``. Provenance is surfaced as evidence ONLY, via
  ``describe_loaded_corpus`` (``ExecutionResult.quality_metrics
  ['code_set_corpora']``, counts + identifiers only, no raw codes); it is
  deliberately never written into the Plan YAML -- a code corpus is data,
  not reproducible plan config (Codex P1 PROVENANCE IS EVIDENCE, NOT PLAN
  STATE remediation).

Pinned-record masking/evidence parity (Codex round-6 P2 MASKING/EVIDENCE
VERSION DIVERGENCE remediation, 2026-07-17)
  The customer cache invalidates on (path, mtime_ns, ctime_ns, size), which is
  exactly right for "don't serve stale rows forever" but means two
  INDEPENDENT cache lookups made moments apart -- one to stamp evidence, one
  per value to mask -- can each resolve a DIFFERENT ``_CorpusRecord`` if the
  file is replaced on disk in between. ``resolve_corpus_record`` is the one
  place a caller that needs BOTH resolves the record; ``describe_loaded_
  corpus`` and ``apply_code_set`` both accept that SAME resolved record via an
  optional parameter so a caller (``CodeSetHandler.run``, the out-of-core
  per-table code_set path) pins it once and threads it through, closing the
  divergence surface entirely rather than re-deriving "are these the same
  version" after the fact. Callers that only need one or the other (tests,
  external code) keep working unchanged -- omitting the parameter resolves
  fresh, exactly as before.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from decoy_engine import fileaccess, reasons
from decoy_engine._config_text import Problem, config_position, config_refusal
from decoy_engine._error_base import raise_bare
from decoy_engine.determinism import derive, derive_index
from decoy_engine.generation.pool import faker_key_bytes
from decoy_engine.internal.crypto import hmac_hex
from decoy_engine.plan._errors import PlanCompileError, refusal_error
from decoy_engine.transforms._codeset_config import CodeSetConfig as CodeSetConfig
from decoy_engine.transforms._codeset_config_checks import (
    check_mode as check_mode,
)
from decoy_engine.transforms._codeset_config_checks import (  # noqa: F401 -- re-exported
    validate_code_set_config,
)
from decoy_engine.transforms._codeset_index import hole_candidate_count, hole_resolve
from decoy_engine.transforms._codeset_loader import (
    _SHIPPED_CORPORA,
    CorpusVerifyReport,  # noqa: F401 -- re-exported public API (see below)
    _check_source_version_pin,
    _CorpusRecord,
    _get_corpus_record,
    load_corpus_provenance,  # noqa: F401 -- re-exported public API (see below)
    verify_corpus,  # noqa: F401 -- re-exported public API (see below)
)
from decoy_engine.transforms._codeset_loader import load_corpus as load_corpus
from decoy_engine.transforms._codeset_provenance import CODESET_REGISTRY
from decoy_engine.transforms.corpus._checks import provenance_summary

# Stable salt for HMAC-keyed row derivation. Same purpose as
# reference_tables._KEYED_ACCESS_SALT: determinism, not secrecy.
# RFC 2104: HMAC(key, msg) -- here key = salt, msg = str(input_value).
_KEYED_SALT = b"decoy.code_set.keyed_access.v1"

# `load_corpus` / `load_corpus_provenance` / `verify_corpus` /
# `CorpusVerifyReport` / `_get_corpus_record` and the `_SHIPPED_CORPORA` name
# set live in `transforms/_codeset_loader.py` (split out to keep this module
# under its LOC cap; see that module's docstring). Imported above and
# used/re-exported here unchanged -- `from decoy_engine.transforms.code_set
# import load_corpus` keeps working exactly as before the split.


# ── Corpus loading ────────────────────────────────────────────────────────────
#
# The file-I/O / caching / provenance-validation machinery
# (``_CorpusRecord``, ``_shipped_cache``, ``_customer_cache``, ``_get_corpus_record``,
# ``load_corpus``, ``load_corpus_provenance``) lives in ``transforms/_codeset_loader.py`` and is
# imported above. What stays here is the one CONFIG-aware wrapper below
# (it needs ``CodeSetConfig``, which would create a circular import if the
# loader depended on it) plus ``_resolve_corpus_path``, which it shares with
# the execution-time apply path.
#
# Codex P1 PROVENANCE IS EVIDENCE, NOT PLAN STATE remediation: this module
# used to also export ``corpus_provenance_for_manifest``, a best-effort
# lookup ``plan/_serialize.py`` called to stamp ``code_set_provenance`` onto
# the Plan YAML. That made the plan artifact non-deterministic (a
# swapped/absent corpus silently changed or dropped the block) and the field
# never round-tripped. Deleted; provenance is surfaced ONLY as execution
# evidence, via ``describe_loaded_corpus`` below
# (``ExecutionResult.quality_metrics['code_set_corpora']``), from the corpus
# actually loaded at run time.


def resolve_corpus_record(config: CodeSetConfig) -> _CorpusRecord:
    """Resolve *config* to its ``_CorpusRecord``, ONE cache lookup.

    Codex round-6 P2 MASKING/EVIDENCE VERSION DIVERGENCE remediation: a
    caller that needs BOTH the evidence summary and per-value masking for the
    same run must call this exactly once and thread the returned record into
    ``describe_loaded_corpus(config, record=...)`` and ``apply_code_set(...,
    corpus_record=...)`` so both draw from the SAME corpus version even if
    the underlying customer file is replaced mid-run -- see the module
    docstring's "Pinned-record masking/evidence parity" section.

    HC-2 D2a: passes ``config.corpus_source_version`` through as the expected
    pin, so the ONE resolve this function performs is also the ONE place the
    version-mismatch check runs for this config -- both the evidence stamp
    and every subsequent masked value (via the pinned record) share the
    already-verified corpus.
    """
    corpus_name, override_path = _resolve_corpus_path(config)
    return _get_corpus_record(
        corpus_name,
        override_path,
        is_shipped=override_path is None,
        expected_source_version=config.corpus_source_version,
    )


def describe_loaded_corpus(
    config: CodeSetConfig, *, record: _CorpusRecord | None = None
) -> dict[str, Any]:
    """Return a quality-evidence summary for the corpus *config* resolves to.

    Counts and identifiers only -- NO raw codes -- following the
    SubsetManifest no-raw-data contract. Used by
    ``execution._strategies._code_set.CodeSetHandler`` to stamp
    ``ExecutionResult.quality_metrics['code_set_corpora']`` once per column
    (HC-1 slice 1's evidence-surfacing requirement). Loads (and validates /
    fail-closes) the corpus exactly like :func:`apply_code_set`; shares the
    module cache, so this costs no extra I/O once the column starts masking.

    ``record``, when given, is used AS-IS instead of resolving a fresh one
    (Codex round-6 P2 remediation) -- pass the SAME record returned by
    :func:`resolve_corpus_record` that a subsequent :func:`apply_code_set`
    call also pins, so evidence and masking can never disagree about which
    corpus version was used. Omit it to resolve fresh, as before.
    """
    if record is None:
        record = resolve_corpus_record(config)
    empty = {
        "source": "",
        "source_version": "",
        "effective_date": "",
        "license": "",
        "is_seed": False,
    }
    summary = provenance_summary(record.provenance) or empty
    # A shipped name is a registry key; any other label is configured text, so it goes through
    # the one locator recognizer like every other displayed locator.
    label = config.code_set
    if label not in _SHIPPED_CORPORA:
        label = fileaccess.shown(label, "code_set.code_set")
    return {"code_set": label, **summary, "row_count": len(record.rows)}


def _resolve_corpus_path(config: CodeSetConfig) -> tuple[str, Path | None]:
    """Return (corpus_name, optional_override_path) from config."""
    source = config.corpus_source
    if source == "shipped" or not source:
        return config.code_set, None
    if source.startswith("customer:"):
        raw = source[len("customer:") :]
        return config.code_set, Path(raw)
    # Unknown source prefix -- treat as shipped (validated at config time).
    return config.code_set, None


# ── Chapter derivation ────────────────────────────────────────────────────────


def _get_chapter(code: str, chapter_index: dict[str, str] | None) -> str | None:
    """Look up the chapter for a code via the memoized code->chapter dict.

    Falls back to the first character of the code when the code is not in
    the corpus (unknown input). Returns None when the corpus has no chapter
    column at all (``chapter_index`` is None).

    HC-1 slice 1: O(1) dict lookup, replacing the pre-HC-1 O(n) linear scan
    over every corpus row per call (see ``SelectionIndexes.chapter_index``).
    """
    if chapter_index is None:
        return None

    if code in chapter_index:
        return chapter_index[code]

    # Input code not in corpus: derive chapter from first character.
    return code[0] if code else None


# ── Core apply function ───────────────────────────────────────────────────────


def apply_code_set(
    value: str,
    config: CodeSetConfig,
    *,
    mode: str = "mask",
    job_seed: bytes,
    value_bytes: bytes | None = None,
    namespace: str | None = None,
    corpus_record: _CorpusRecord | None = None,
) -> str:
    """Apply the code_set strategy to a single value.

    Does not mutate ``config``. Returns a real corpus code.

    Validation of the corpus (schema, non-empty) is performed here before any
    selection, so invalid corpora fail closed. This is execution-time,
    pre-mutation: the function does not modify any external state before the
    checks complete.

    Args:
        value: The input code to mask (mask mode) or an ignored hint (gen mode).
        config: Parsed :class:`CodeSetConfig`.
        mode: "mask" (keyed HMAC, output != input) or "gen" (derive_index-keyed).
        job_seed: The full mask key. Same key + namespace + value -> same output.
        value_bytes: Gen mode only (ignored in mask mode): the source value's
            ``faker_key_bytes``. A typed caller must pass the bytes of the
            original scalar. Omitted, a direct text call keys on that text.
        namespace: Column namespace string. Required for gen mode (raises
            PlanCompileError if None); not used by mask mode.
        corpus_record: Codex round-6 P2 remediation -- when given, this exact
            ``_CorpusRecord`` is used instead of resolving one from the cache.
            Pass the record :func:`resolve_corpus_record` returned so a caller
            that masks many values off one pinned load (e.g.
            ``CodeSetHandler.run``) cannot have a later value pick up a
            DIFFERENT corpus version than an earlier one (or than the
            evidence stamp) if the underlying file is replaced mid-run.
            Omit it to resolve fresh, as before.

    Returns:
        A real corpus code string.

    Raises:
        PlanCompileError: Corpus not loadable, missing required columns,
            or empty; sole-member chapter bucket (chapter_preserve); missing
            chapter column when chapter_preserve=True; input chapter absent
            from corpus when chapter_preserve=True; namespace is None in gen
            mode; loaded corpus's source_version does not match
            config.corpus_source_version when the latter is set (HC-2 D2a).
        ValueError: Unsupported mode.
    """
    try:
        check_mode(mode)
        if corpus_record is None:
            record = resolve_corpus_record(config)
        else:
            record = corpus_record
            # Defense-in-depth (Codex HIGH): a caller that resolved this record
            # under one config and now applies it under a DIFFERENT pinned config
            # would otherwise skip verification entirely (the resolve-time pin
            # check ran against the OTHER config). Re-verify the pin against the
            # record we are about to mask with, so the pin is enforced wherever a
            # pinned config is used, not only on the self-resolving path.
            corpus_name, override_path = _resolve_corpus_path(config)
            _check_source_version_pin(
                corpus_name, override_path, record, config.corpus_source_version
            )
        rows = record.rows
        if value_bytes is None:
            gen_bytes = faker_key_bytes(value, surrogatepass=True) if mode == "gen" else b""
        else:
            gen_bytes = value_bytes

        if config.chapter_preserve:
            return _apply_chapter_preserve(
                value,
                record,
                mode=mode,
                job_seed=job_seed,
                value_bytes=gen_bytes,
                namespace=namespace,
            )

        if mode == "mask":
            return _pick_mask(value, record, mask_key=job_seed, namespace=namespace)
        if mode == "gen":
            if namespace is None:
                raise PlanCompileError(
                    code=reasons.plan.CODE_SET_GEN_REQUIRES_NAMESPACE,
                    path="namespace",
                    message=(
                        "code_set gen mode requires a column namespace. "
                        "Set namespace on the ColumnSeed or pass namespace= to apply_code_set."
                    ),
                )
            return _pick_gen(rows, job_seed=job_seed, namespace=namespace, value_bytes=gen_bytes)
        raise ValueError("code_set: unsupported mode. Use 'mask' or 'gen'.")
    except BaseException:
        del job_seed
        raise


def _apply_chapter_preserve(
    value: str,
    record: _CorpusRecord,
    *,
    mode: str,
    job_seed: bytes,
    value_bytes: bytes,
    namespace: str | None = None,
) -> str:
    """Apply code_set with chapter_preserve=True.

    Fail-closed PlanCompileError when: the corpus has no 'chapter' column; the
    input's chapter is absent from the corpus (code_set_chapter_absent --
    falling back to another chapter would silently break the invariant); the
    chapter bucket holds only the input code (code_set_sole_member_bucket); or
    mode is "gen" with namespace None (code_set_gen_requires_namespace).
    """
    try:
        rows = record.rows
        if not rows or "chapter" not in rows[0]:
            raise PlanCompileError(
                code=reasons.plan.CODE_SET_CHAPTER_COLUMN_MISSING,
                path="provider_config.chapter_preserve",
                message=(
                    "chapter_preserve=True requires the corpus to have a 'chapter' column. "
                    "The loaded corpus does not have a 'chapter' column."
                ),
            )

        # Input's chapter, O(1) via the memoized chapter_index (HC-1 slice 1).
        input_chapter = _get_chapter(value, record.selection.chapter_index)
        if input_chapter is None:
            # Unknown chapter: derive from first char of code.
            input_chapter = value[0] if value else ""

        # Bucket = rows in the same chapter. HC-1 slice 2: O(1) via the
        # precomputed chapter_buckets, replacing the old per-value O(corpus) filter.
        buckets = record.selection.chapter_buckets
        bucket = buckets.get(input_chapter, []) if buckets else []

        if not bucket:
            # Fail closed: the input's chapter is absent. Falling back to
            # full-corpus selection would return a code from a different chapter,
            # silently breaking the invariant (same posture as sole-member below).
            raise_bare(
                refusal_error(
                    reasons.plan.CODE_SET_CHAPTER_ABSENT,
                    config_refusal(
                        config_position("provider_config", "chapter_preserve"),
                        Problem.NOT_FOUND,
                        hint=(
                            "The chapter derived from the input is not present in the corpus, "
                            "so the chapter cannot be preserved. Use a larger corpus that "
                            "covers this chapter, or disable chapter_preserve for this field"
                        ),
                    ),
                )
            )

        # Candidate set: bucket MINUS the input code (output != input guarantee).
        # bucket_code_index locates the hole in O(1); since input_chapter came from
        # the SAME chapter_index, a corpus-member `value` always lands in THIS bucket.
        bkci = record.selection.bucket_code_index
        position = bkci.get(value) if bkci else None
        candidate_count = hole_candidate_count(len(bucket), position)

        if candidate_count == 0:
            raise_bare(
                refusal_error(
                    reasons.plan.CODE_SET_SOLE_MEMBER_BUCKET,
                    config_refusal(
                        config_position("provider_config", "chapter_preserve"),
                        Problem.NOT_ALLOWED,
                        hint=(
                            "The input's chapter has only one code in the corpus, so the "
                            "output cannot differ from the input. Use a larger corpus or "
                            "disable chapter_preserve for this field"
                        ),
                    ),
                )
            )

        if mode == "mask":
            return _pick_from_seq(
                value, bucket, position, candidate_count, mask_key=job_seed, namespace=namespace
            )
        # Gen mode: draw from the bucket minus the input, keeping the
        # chapter_preserve gen path symmetric with mask (input is not a gen hint).
        if namespace is None:
            raise PlanCompileError(
                code=reasons.plan.CODE_SET_GEN_REQUIRES_NAMESPACE,
                path="namespace",
                message=(
                    "code_set gen mode requires a column namespace. "
                    "Set namespace on the ColumnSeed or pass namespace= to apply_code_set."
                ),
            )
        return _pick_gen(
            bucket,
            job_seed=job_seed,
            namespace=namespace,
            value_bytes=value_bytes,
            position=position,
            candidate_count=candidate_count,
        )
    except BaseException:
        del job_seed
        raise


def _pick_mask(value: str, record: _CorpusRecord, *, mask_key: bytes, namespace: str | None) -> str:
    """HMAC-keyed selection from the corpus, excluding the input value.

    code_index locates the input's hole in O(1), then _pick_from_seq picks
    from the corpus minus that hole (output != input, domain-exclusion idiom).
    SP-06 caveat: candidate_count changes if corpus rows are added/removed.
    """
    try:
        rows = record.rows
        position = record.selection.code_index.get(value)
        candidate_count = hole_candidate_count(len(rows), position)
        if candidate_count == 0:
            # Only one code in corpus and it equals the input -- cannot differ.
            raise_bare(
                refusal_error(
                    reasons.plan.CODE_SET_SINGLE_ROW_CORPUS,
                    config_refusal(
                        config_position("provider_config", "code_set"),
                        Problem.NOT_ALLOWED,
                        hint=(
                            "The corpus has only one code and it equals the input. Mask mode "
                            "requires at least two distinct codes in the corpus"
                        ),
                    ),
                )
            )
        return _pick_from_seq(
            value, rows, position, candidate_count, mask_key=mask_key, namespace=namespace
        )
    except BaseException:
        del mask_key
        raise


def _pick_from_seq(
    key_value: str,
    seq: list[dict[str, Any]],
    position: int | None,
    candidate_count: int,
    *,
    mask_key: bytes,
    namespace: str | None,
) -> str:
    """Pick one row from seq, excluding the row at ``position``, using
    HMAC(key, key_value) % candidate_count.

    ``seq`` sorted by code (guaranteed by _read_corpus_record). ``position``/
    ``candidate_count`` drive the "index with hole" selection (see
    ``_codeset_index``) that reproduces `[r for r in seq if code != value][idx]`
    without materializing the filtered list. HMAC primitive: RFC 2104. DE-02:
    the HMAC key is SECRET-derived (`derive(mask_key, namespace, _KEYED_SALT)`),
    so the remap is not globally reversible (Codex BLOCKER 1); `mask_key ==
    job_seed` on the no-secret path keeps it deterministic.
    """
    try:
        hex_digest = hmac_hex(derive(mask_key, namespace or "code_set", _KEYED_SALT), key_value)
        if hex_digest is None:
            raise ValueError("hmac_hex returned None for a non-None key_value")
        # First 8 hex chars -> 32-bit int, modulo candidate count.
        idx = int(hex_digest[:8], 16) % candidate_count
        return str(seq[hole_resolve(idx, position)]["code"])
    except BaseException:
        del mask_key
        raise


def _pick_gen(
    rows: list[dict[str, Any]],
    *,
    job_seed: bytes,
    namespace: str,
    value_bytes: bytes,
    position: int | None = None,
    candidate_count: int | None = None,
) -> str:
    """Pick one row via ``derive_index`` keyed on the full key, namespace and value bytes.

    Callers validate namespace first (validate-then-call keeps the hot path
    free of repeated None checks). Deterministic: same job_seed + namespace +
    value_bytes + corpus -> same code. Decorrelated: different namespaces sharing
    a job_seed produce independent sequences (HKDF binds namespace into the key
    material, SP-09c). ``position``/``candidate_count``, when given, exclude the
    row at ``position`` (chapter_preserve gen exclusion, same hole_resolve math
    as mask); omitted, draws from the full pool.
    """
    try:
        pool_size = len(rows) if candidate_count is None else candidate_count
        idx = derive_index(job_seed, namespace, value_bytes, pool_size=pool_size)
        return str(rows[hole_resolve(idx, position)]["code"])
    except BaseException:
        del job_seed
        raise


# Public, immutable view of the shipped corpus names for callers outside `transforms/`.
SHIPPED_CODE_SETS: tuple[str, ...] = tuple(sorted(_SHIPPED_CORPORA))


def code_set_catalog() -> dict[str, str]:
    """Shipped code set name to its one-line description, in name order.

    Reads ``CODESET_REGISTRY`` only (no corpus file) and builds a new dict per
    call, so callers cannot change the registry through the result.
    """
    return {name: CODESET_REGISTRY[name].description for name in SHIPPED_CODE_SETS}
