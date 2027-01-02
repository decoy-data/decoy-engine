"""The exception-family tables the reason adapter classifies by.

Plain strings and reason codes only: the adapter resolves them to classes at failure time, so this
module imports no engine exception family.
"""

from __future__ import annotations

from collections.abc import Mapping

from decoy_engine import reasons
from decoy_engine.reasons import ReasonCode

# (module, class, namespace of its ``.code``) for every engine family that carries a code.
# Each module is the class's DEFINING module (``cls.__module__``), never a re-export: a live
# exception guarantees only its defining module is imported, and `_loaded_families` reads
# ``sys.modules`` without importing. A guard test enforces this for both tables.
_CODED: tuple[tuple[str, str, str], ...] = (
    ("decoy_engine.reasons._refusal", "CodedRefusal", "decoy"),
    ("decoy_engine.errors", "PipelineValidationError", "config"),
    ("decoy_engine.errors", "ValidationError", "config"),
    ("decoy_engine.relationships._namespace", "NamespaceConfigError", "config"),
    ("decoy_engine.subset._errors", "SubsetConfigError", "config"),
    ("decoy_engine._canonical._json", "CanonicalJsonError", "config"),
    ("decoy_engine.plan._errors", "PlanCompileError", "plan"),
    ("decoy_engine.contracts._declared_base", "DeclaredCastContractError", "plan"),
    ("decoy_engine.execution._errors", "DeclaredCastRouteError", "route"),
    ("decoy_engine.execution._errors", "DeclaredCastValueError", "runtime"),
    ("decoy_engine.execution._errors", "QuarantineError", "runtime"),
    ("decoy_engine.errors", "ParquetFixedListNullError", "runtime"),
    ("decoy_engine.io.bounded_reader", "SourceDateUnrepresentableError", "runtime"),
    ("decoy_engine.io.bounded_reader", "SourceDateTypeUnsupportedError", "runtime"),
    ("decoy_engine.contracts.calendar_range", "FittedRangeError", "plan"),
    ("decoy_engine.errors", "FixedWidthBytePositionsError", "runtime"),
    ("decoy_engine.errors", "FixedWidthOutsideColumnsError", "runtime"),
    ("decoy_engine.errors", "FixedWidthRecordOverlongError", "runtime"),
    ("decoy_engine.errors", "FixedWidthParseError", "runtime"),
    ("decoy_engine.plan.validate._consolidator", "PlanCheckError", "plan"),
    ("decoy_engine.generation.statistical._spec", "StatisticalSpecError", "plan"),
    ("decoy_engine.generation.composite._errors", "CompositeError", "plan"),
    ("decoy_engine._reference_date", "PinnedModeError", "plan"),
    ("decoy_engine.generation._window_admission", "GenerationAdmissionError", "plan"),
    ("decoy_engine.generation._window_admission", "GenerationWindowError", "runtime"),
    ("decoy_engine.generation._budget_ledger", "GenerationBudgetError", "runtime"),
    ("decoy_engine.execution._errors", "ExecutionError", "runtime"),
    ("decoy_engine.generation.pool._errors", "GenerationError", "runtime"),
    ("decoy_engine.generation.pool._errors", "PoolCapacityError", "runtime"),
    ("decoy_engine.execution._transforms", "TransformError", "runtime"),
    ("decoy_engine.determinism._derive", "DeterminismError", "runtime"),
    ("decoy_engine.transforms.windowed_date", "WindowedDateError", "runtime"),
    ("decoy_engine.transforms.date_preserve", "DateRangeError", "runtime"),
    ("decoy_engine.errors", "FpeUnencryptableError", "runtime"),
    ("decoy_engine.errors", "ValidatorStateError", "runtime"),
    ("decoy_engine.errors", "FpeChecksumError", "runtime"),
    ("decoy_engine.errors", "MaskKeyDerivationError", "runtime"),
    ("decoy_engine.errors", "MaskKeyRequiredError", "runtime"),
    ("decoy_engine.errors", "EnvFlagError", "config"),
    ("decoy_engine.errors", "PKDuplicatesError", "runtime"),
    ("decoy_engine.transforms.windowed_date", "WindowedDateRowNumberError", "runtime"),
    ("decoy_engine.keyprovider", "MaskSecretError", "runtime"),
    ("decoy_engine.support._probe", "ProbeError", "runtime"),
    ("decoy_engine.vault._format", "VaultError", "runtime"),
    ("decoy_engine.execution._mixed_admission", "MixedDeclineError", "runtime"),
    ("decoy_engine.execution._unified_slice", "UnifiedSliceInvariantError", "runtime"),
    ("decoy_engine.execution.native._chunk_schema", "NativeChunkSchemaDriftError", "runtime"),
    ("decoy_engine.execution.native._companion_status", "NativeCompanionCheckError", "runtime"),
    ("decoy_engine.execution.native._crypto_ext", "CryptoExtensionUnavailableError", "runtime"),
    ("decoy_engine.execution.native._crypto_ext", "FpeConfigError", "runtime"),
    ("decoy_engine.execution.native.protocol.providers_base", "DrawSiteProtocolError", "runtime"),
    ("decoy_engine.execution.native._pool_quality", "PoolQualityError", "runtime"),
    ("decoy_engine.io.bounded_reader", "BoundedReadError", "runtime"),
    ("decoy_engine.fileaccess._protected_dir", "ProtectedDirAclFailed", "runtime"),
    ("decoy_engine.fileaccess._protected_dir", "ProtectedDirUnsafe", "runtime"),
    ("decoy_engine.fileaccess._protected_dir", "ScratchRootUnusable", "runtime"),
    ("decoy_engine.records._errors", "RecordError", "runtime"),
    ("decoy_engine.subset._errors", "SubsetError", "subset"),
    ("decoy_engine.subset._errors", "SubsetInternalError", "runtime"),
    ("decoy_engine.providers_v2._errors", "ProviderError", "provider"),
    ("decoy_engine.providers_v2.identifiers._errors", "IdentifierError", "provider"),
    ("decoy_engine.detection.ner", "NerModelNameError", "config"),
    ("decoy_engine.detection.ner", "NerUnavailableError", "provider"),
    ("decoy_engine.detection._model_status", "ModelUnavailableError", "provider"),
    ("decoy_engine.quality.carriers", "CarrierError", "quality"),
    ("decoy_engine.quality.dp", "DpError", "quality"),
    ("decoy_engine.quality.dp_budget", "DpBudgetError", "quality"),
    ("decoy_engine.quality.dp_record._record", "ProvenanceError", "quality"),
    ("decoy_engine.quality.snapshot", "DistributionSnapshotError", "quality"),
    ("decoy_engine.verification.postmask._blocked", "PostScanBlockedError", "post_scan"),
    ("decoy_engine.connectors._postgres_session", "PostgresSnapshotError", "connector"),
    ("decoy_engine.profile._cloud_readers", "SampleWindowExceeded", "connector"),
    ("decoy_engine.connectors._clients", "StoredContentEncoding", "connector"),
    ("decoy_engine.execution.physical._shadow_diff_codes", "ShadowDifference", "physical"),
    ("decoy_engine.publication._types", "PublicationRefused", "decoy"),
    ("decoy_engine.publication._types", "PublicationFailed", "decoy"),
    ("decoy_engine.delivery.resume._plan", "ResumeRefusedError", "decoy"),
    ("decoy_engine.validation.starter_review", "ReviewInputError", "config"),
    ("decoy_engine.validation.starter_review", "ReviewUnknownColumnError", "pre_scan"),
    ("decoy_engine.validation.starter_review", "ReviewDuplicateError", "pre_scan"),
    ("decoy_engine.validation.starter_review", "ReviewStaleError", "pre_scan"),
    ("decoy_engine.validation.starter_review", "ReviewEmptyTableError", "pre_scan"),
    ("decoy_engine.validation.finding_review", "ReviewDismissRefusedError", "post_scan"),
    ("decoy_engine.validation.finding_review", "ReviewConflictError", "post_scan"),
    ("decoy_engine.validation.finding_review", "ReviewIntegrityOffError", "post_scan"),
    ("decoy_engine.profiling.bound_baseline", "BaselineBindingError", "pre_scan"),
    ("decoy_engine.profiling.pre_scan._check", "PreScanBlockedError", "pre_scan"),
    ("decoy_engine.profiling.pre_scan._check", "PreScanFailedError", "pre_scan"),
    ("decoy_engine.profiling.pre_scan._check", "PreScanWarning", "pre_scan"),
)
# File-access failures with one meaning each, by class name (this module imports no family). The
# publication lock map reads the same table, so a reason change is one edit (F22 reasons).
FILE_ACCESS_FIXED: Mapping[str, ReasonCode] = {
    "FileAccessDenied": reasons.decoy.FILE_ACCESS_DENIED,
    "LockUnavailable": reasons.decoy.PUBLICATION_LOCK_UNAVAILABLE,
    "LockTimeout": reasons.decoy.PUBLICATION_LOCK_TIMEOUT,
}
# Engine exceptions that carry no code but have one fixed meaning: (module, class, reason).
_FIXED: tuple[tuple[str, str, ReasonCode], ...] = (
    ("builtins", "MemoryError", reasons.decoy.PROCESS_OUT_OF_MEMORY),
    ("decoy_engine.errors", "EmptyParentPoolError", reasons.config.FK_EMPTY_PARENT_POOL),
    ("decoy_engine.errors", "UnknownFKColumnError", reasons.config.FK_UNKNOWN_COLUMN),
    ("decoy_engine.errors", "ConfigError", reasons.config.UNTAGGED),
    (
        "decoy_engine._field_names",
        "DuplicateFieldNamesError",
        reasons.runtime.DUPLICATE_SOURCE_FIELD_NAMES,
    ),
    ("decoy_engine.config._errors", "PipelineConfigError", reasons.config.UNTAGGED),
    ("decoy_engine.errors", "RowErrorsFailedError", reasons.decoy.ROW_ERRORS_FAILED),
    ("decoy_engine.errors", "ValidatorFailedError", reasons.decoy.VERIFICATION_FAILED),
    ("decoy_engine.execution._isolated_commit", "CommitError", reasons.decoy.PUBLICATION_FAILED),
    ("decoy_engine.sdk", "TransientError", reasons.decoy.CONNECTOR_TRANSIENT_FAILURE),
    ("decoy_engine.sdk", "PermanentError", reasons.decoy.CONNECTOR_PERMANENT_FAILURE),
    *(("decoy_engine.fileaccess._types", n, r) for n, r in FILE_ACCESS_FIXED.items()),
    (
        "decoy_engine.profiling._key_loading",
        "KeyCheckMemoryError",
        reasons.post_scan.CHECK_OUT_OF_MEMORY,
    ),
    ("decoy_engine.profiling.scan_set", "ScanSourceError", reasons.runtime.SCAN_SOURCE_FAILED),
    ("decoy_engine.profiling.scan_set_read", "ScanSetReadError", reasons.config.UNTAGGED),
    ("decoy_engine.internal.cell_text", "UnreadableCellError", reasons.runtime.CELL_UNREADABLE),
    (
        "decoy_engine.internal.exact_values._ints",
        "NotRepresentableError",
        reasons.runtime.MASKED_OUTPUT_NOT_CONVERTIBLE,
    ),
    (
        "decoy_engine.internal.cell_identity",
        "DistinctBudgetError",
        reasons.quality.HIGH_CARDINALITY_DISTINCT_LIMIT_EXCEEDED,
    ),
    # F22 errno-only file-access errors: one meaning each, whoever raised them.
    (
        "decoy_engine.fileaccess._types",
        "CommitUncertain",
        reasons.decoy.PUBLICATION_COMMIT_UNCERTAIN,
    ),
    # A bounded read over its cap; the publisher maps its own reads to a refusal first.
    ("decoy_engine.fileaccess._types", "LeafTooLarge", reasons.decoy.PUBLICATION_FAILED),
    # A target that cannot hard-link or ignores chmod (DL1): a delivery claim fails at open.
    ("decoy_engine.fileaccess._types", "LinkUnsupported", reasons.decoy.PUBLICATION_FAILED),
    ("decoy_engine.publication._current", "PointerUnreadable", reasons.decoy.PUBLICATION_FAILED),
    (
        "decoy_engine.verification.postmask._route_guard",
        "PostScanRouteError",
        reasons.route.POST_SCAN_MODELS_UNSUPPORTED,
    ),
    (
        "decoy_engine.internal.cell_atoms",
        "CellNotComparableError",
        reasons.post_scan.CHECK_ERROR,
    ),
)


# Engine exceptions that carry a registered reason identity of their own: (module, class). The
# identity is read from the trusted ``.identity`` attribute and must be a registered ``ReasonCode``;
# the exception's ``.code`` (a frozen wire token for a conformance vector) is never classified.
_IDENTIFIED: tuple[tuple[str, str], ...] = (
    ("decoy_engine.signed_evidence._errors", "SignedEvidenceError"),
)


def coded_namespace(cls: type) -> str | None:
    """The namespace the coded table gives ``cls``: its own row, else the nearest base's, else None.

    Read by class identity strings (defining module and qualified name), as the adapter reads the
    table, so a family resolves its plain-string code by the same map and precedence."""
    rows = {(module, name): namespace for module, name, namespace in _CODED}
    for base in cls.__mro__:
        namespace = rows.get((base.__module__, base.__qualname__))
        if namespace is not None:
            return namespace
    return None


def resolve_coded_identity(family_namespace: str | None, code: object) -> tuple[str, str] | None:
    """The registered (namespace, wire) of ``code`` for a family whose table namespace is given.

    The one resolution rule of the checked families, read by the exception constructor and by the
    reason adapter alike, so a live exception, its pickle copy and a worker's result record agree.
    An exact ``ReasonCode`` registered in its own namespace is an explicit tag and is kept. A plain
    string (or a symbol that misses its own namespace) is looked up in the family's namespace.
    ``None`` when neither registers it."""
    if (
        type(code) is ReasonCode
        and type(code.namespace) is str
        and reasons.find(code.namespace, str.__str__(code)) is not None
    ):
        return code.namespace, str.__str__(code)
    if isinstance(code, str) and family_namespace is not None:
        wire = str.__str__(code)
        if reasons.find(family_namespace, wire) is not None:
            return family_namespace, wire
    return None
