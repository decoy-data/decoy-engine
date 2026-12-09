"""Model-pack loader with security + fallback behaviour (ML2.1).

Implements the ``decoy-model-pack/v1`` loading contract:
  - Validates manifest format, feature-schema version, and SHA-256 of weights
    before calling joblib.load -- the SHA check guards against tampered files.
  - Rejects: missing pack, corrupt pack, wrong-feature-schema pack, signature
    mismatch.
  - Falls back to deterministic detection (regex baseline) on missing or
    corrupt pack with a WARNING log (not a crash).
  - Admin can disable ML entirely via the ``DECOY_ML_DISABLED`` env var;
    engine returns deterministic output unchanged.

Security note on joblib:
    joblib.load is called ONLY after the SHA-256 of the weights file is
    verified against the manifest.  The pack is expected to be a locally
    generated, trusted artifact (§B.5: on-prem only; no cloud inference).
    Verification before loading is the established mitigation for the
    pickle-deserialization risk; see also the warning in trainer.py.

Source: ml2.1-model-pack-loading.md; ml-benchmarking-and-privacy.md §B.7.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
from pathlib import Path
from typing import Any

from decoy_engine import fileaccess
from decoy_engine._config_text import (
    Expected,
    Member,
    Problem,
    Refusal,
    config_refusal,
    config_root_position,
    read_config,
)
from decoy_engine._error_base import raise_bare
from decoy_engine._opaque import OpaqueBox
from decoy_engine._safe_text import SafeText
from decoy_engine.errors import DecoyError
from decoy_engine.fileaccess import (
    DirHandle,
    FileAccess,
    FileAccessDenied,
    FileAccessUnavailable,
    FileRequest,
    FileRole,
)
from decoy_engine.internal.env_flags import env_flag
from decoy_engine.profiling.model_pack.provenance import (
    SIGNING_KEY_ENV,
    load_signing_key_from_env,
    verify_manifest,
)
from decoy_engine.profiling.model_pack.types import (
    FEATURE_SCHEMA_VERSION,
    PACK_FORMAT,
    ModelPackManifest,
)
from decoy_engine.safe_output import safe_error_type

_log = logging.getLogger(__name__)

_REQUIRE_SIGNATURE_ENV = "DECOY_PACK_REQUIRE_SIGNATURE"
_ML_DISABLED_ENV = "DECOY_ML_DISABLED"


class ModelPackLoadError(DecoyError, ValueError):
    """Raised when a pack fails any validation check.

    `cause` says why the pack is unusable and is set where the error is raised, never parsed
    from the message: `disabled` (DECOY_ML_DISABLED), `import` (a runtime library will not
    import) or `pack` (the pack itself is missing, altered or unreadable; the default).
    """

    def __init__(self, message: str, *, cause: str = "pack") -> None:
        super().__init__(message)
        self.cause = cause

    def __reduce__(self) -> tuple[Any, ...]:
        return (_rebuild_load_error, (str(self.args[0]) if self.args else "", self.cause))


def _rebuild_load_error(message: str, cause: str) -> ModelPackLoadError:
    return ModelPackLoadError(message, cause=cause)


def _refuse(refusal: Refusal, *, cause: str = "pack") -> ModelPackLoadError:
    return ModelPackLoadError(refusal.text, cause=cause)


def _require_signature_enabled() -> bool:
    """Parse ``DECOY_PACK_REQUIRE_SIGNATURE`` into a bool, failing CLOSED.

    A security flag whose purpose is fail-closed posture must not silently fail *open* on a
    plausible misconfiguration (M1). The one flag parser accepts the engine's spellings and
    raises ``EnvFlagError`` on any other value, so an ambiguous security flag is treated as
    "require + you typo'd it", never as "off". The error text never holds the value.
    """
    return env_flag(_REQUIRE_SIGNATURE_ENV, os.environ.get(_REQUIRE_SIGNATURE_ENV))


class ModelPackLoader:
    """Validates and loads a ``decoy-model-pack/v1`` from a directory.

    Parameters
    ----------
    pack_dir:
        Path to the directory containing ``manifest.json`` and
        ``model.joblib``.

    Examples
    --------
    >>> # trusted=True vouches for the first-party default pack; an untrusted
    >>> # (caller-supplied) pack requires a verified signature (DE-04 Option C).
    >>> loader = ModelPackLoader(Path("docs/v2/ml/packs/lgbm-v1"), trusted=True)
    >>> pack = loader.load()   # raises ModelPackLoadError on any problem
    >>> pack["clf"].predict_proba(...)
    """

    def __init__(
        self,
        pack_dir: Path | DirHandle,
        *,
        trusted: bool = False,
        file_access: FileAccess | None = None,
    ) -> None:
        """Construct a loader for the pack at *pack_dir*.

        ``trusted`` marks the pack as the first-party default artifact (shipped
        inside the wheel, SHA-256 verified, provenance-pinned) rather than one
        arriving across an untrusted boundary. It governs DE-04 signature
        enforcement (see :meth:`_check_signature`): an untrusted pack ALWAYS
        requires a verifiable signature before deserialisation, while the trusted
        default is governed only by the opt-in ``DECOY_PACK_REQUIRE_SIGNATURE``
        flag. Defaults to ``False`` (fail-closed): a caller that hands the loader
        an arbitrary path gets the strict posture unless it explicitly vouches
        for the bytes. ``classify_fields`` sets ``trusted=True`` only for its
        resolved default pack.
        """
        # A path is read through the policy, whatever `trusted` claims: the flag governs
        # signature enforcement, never file access. Only a directory handle the caller
        # already holds (the shipped default pack, opened by `classify_fields`) skips it.
        self._handle: DirHandle | None = None if isinstance(pack_dir, (str, Path)) else pack_dir
        self._policy = fileaccess.capture(file_access) if self._handle is None else None
        self._pack_dir = pack_dir if self._handle is None else self._handle.display
        # What a message or log line calls the pack: its path for the ambient CLI policy, its
        # config position for any other (a locator never crosses).
        self._label = self._handle.display if self._handle is not None else "pre_scan.model_pack"
        self._trusted = trusted

    def _open_dir(self) -> DirHandle:
        if self._handle is not None:
            return self._handle
        if self._policy is None:  # pragma: no cover - a held handle returned above
            raise FileAccessUnavailable(SafeText.const("no policy and no directory handle"))
        return self._policy.open_dir(
            FileRequest(
                FileRole.MODEL_PACK_ROOT, "read_dir", str(self._pack_dir), "pre_scan.model_pack"
            )
        )

    def _read_member(self, name: str) -> bytes | None:
        """The bytes of one pack file, or None when it is absent."""
        directory = self._open_dir()
        try:
            member = directory.open_file(name)
            try:
                return member.read_all()
            finally:
                member.close()
        except (FileNotFoundError, NotADirectoryError):
            return None
        finally:
            if self._handle is None:
                directory.close()

    # ── Public API ────────────────────────────────────────────────────────────

    @property
    def is_ml_disabled(self) -> bool:
        """True when ``DECOY_ML_DISABLED`` is set to an accepted true spelling.

        Raises:
            EnvFlagError: the variable holds a spelling outside the accepted set.
        """
        return env_flag(_ML_DISABLED_ENV, os.environ.get(_ML_DISABLED_ENV))

    def load(self) -> dict[str, Any]:
        """Load and validate the pack.  Returns the pack dict or raises.

        Returns
        -------
        dict[str, Any]
            Keys: ``"vec"`` (fitted DictVectorizer), ``"clf"``
            (CalibratedClassifierCV with LightGBM base), ``"classes"``
            (list of class-name strings), ``"manifest"``
            (ModelPackManifest).

        Raises
        ------
        ModelPackLoadError
            If any check fails: missing files, corrupt weights, wrong feature
            schema version, or SHA-256 mismatch.
        EnvFlagError
            If ``DECOY_ML_DISABLED`` or ``DECOY_PACK_REQUIRE_SIGNATURE`` holds a spelling
            outside the accepted flag set (the text never shows the value).
        """
        if self.is_ml_disabled:
            raise_bare(
                _refuse(
                    config_refusal(
                        config_root_position("pre_scan", "model_pack"),
                        Problem.NOT_ALLOWED,
                        hint=(
                            "ML is disabled via DECOY_ML_DISABLED; "
                            "engine uses deterministic fallback"
                        ),
                    ),
                    cause="disabled",
                )
            )

        manifest = self._load_manifest()
        self._check_format(manifest)
        self._check_feature_schema(manifest)
        model_bytes = self._read_weights()
        self._check_sha256(model_bytes, manifest)
        self._check_signature(manifest)

        pack_obj = self._deserialise(model_bytes)
        pack_obj["manifest"] = manifest
        return pack_obj

    def read_manifest(self) -> ModelPackManifest:
        """The pack's manifest alone (identity and version), without hashing or loading weights."""
        return self._load_manifest()

    def load_with_fallback(self) -> dict[str, Any] | None:
        """Try to load the pack; return ``None`` on any failure + log a warning.

        The caller (e.g. a Pre-scanner) should treat ``None`` as "use the
        deterministic regex baseline" -- the pack not loading must NEVER crash
        the host process (ml2.1-model-pack-loading.md Done-state requirement).
        """
        try:
            return self.load()
        except ModelPackLoadError:
            # No exception text: `load()` raises the full diagnostic to a caller that asks.
            _log.warning("Model pack unavailable; falling back to regex baseline.")
            return None
        except Exception as exc:
            if fileaccess.keeps_class(exc):
                raise
            _log.warning(
                "Unexpected error loading model pack; falling back to regex baseline: %s",
                safe_error_type(exc).value,
            )
            return None

    # ── Private helpers ───────────────────────────────────────────────────────

    def _load_manifest(self) -> ModelPackManifest:
        at_manifest = config_root_position("pre_scan", "model_pack", Member("manifest.json"))
        # Read inside `read_config` like the weights: an OS failure on the first read (an
        # unreadable directory) carries the locator in its text.
        data = read_config(
            lambda: self._read_member("manifest.json"),
            at_manifest,
            _refuse,
            passes=(FileAccessDenied,),
        )
        if data is None:
            raise_bare(
                _refuse(
                    config_refusal(
                        at_manifest,
                        Problem.NOT_FOUND,
                        expected=Expected.FILE,
                        hint="The pack directory must contain manifest.json and model.joblib",
                    )
                )
            )
        return read_config(
            lambda: ModelPackManifest.from_dict(json.loads(data.decode("utf-8"))),
            at_manifest,
            _refuse,
        )

    def _check_format(self, manifest: ModelPackManifest) -> None:
        if manifest.format_version != PACK_FORMAT:
            raise_bare(
                _refuse(
                    config_refusal(
                        config_root_position(
                            "pre_scan", "model_pack", Member("manifest.json"), "format_version"
                        ),
                        Problem.MISMATCH,
                        hint="The pack format is not the format this engine reads",
                    )
                )
            )

    def _check_feature_schema(self, manifest: ModelPackManifest) -> None:
        if manifest.feature_schema_version != FEATURE_SCHEMA_VERSION:
            raise_bare(
                _refuse(
                    config_refusal(
                        config_root_position(
                            "pre_scan",
                            "model_pack",
                            Member("manifest.json"),
                            "feature_schema_version",
                        ),
                        Problem.MISMATCH,
                        hint=(
                            "The feature schema is not the schema this engine produces. "
                            "Re-train the pack against the current feature schema before loading"
                        ),
                    )
                )
            )

    def _read_weights(self) -> bytes:
        at_weights = config_root_position("pre_scan", "model_pack", Member("model.joblib"))
        weights = read_config(
            lambda: self._read_member("model.joblib"),
            at_weights,
            _refuse,
            passes=(FileAccessDenied,),
        )
        if weights is None:
            raise_bare(
                _refuse(config_refusal(at_weights, Problem.NOT_FOUND, expected=Expected.FILE))
            )
        return weights

    def _check_sha256(self, model_bytes: bytes, manifest: ModelPackManifest) -> None:
        if not manifest.sha256:
            raise_bare(
                _refuse(
                    config_refusal(
                        config_root_position(
                            "pre_scan", "model_pack", Member("manifest.json"), "sha256"
                        ),
                        Problem.EMPTY,
                        hint="This pack was not properly signed",
                    )
                )
            )
        actual = hashlib.sha256(model_bytes).hexdigest()
        if actual != manifest.sha256:
            raise_bare(
                _refuse(
                    config_refusal(
                        config_root_position("pre_scan", "model_pack", Member("model.joblib")),
                        Problem.MISMATCH,
                        expected=Expected.SHA256,
                        hint=(
                            "The weights do not hash to the manifest sha256 field. "
                            "The weights file may have been tampered with or corrupted"
                        ),
                    )
                )
            )

    def _check_signature(self, manifest: ModelPackManifest) -> None:
        """Verify the HMAC-SHA256 provenance signature (ML3.2 / DE-04).

        The key is read from the ``DECOY_PACK_SIGNING_KEY`` env var (hex bytes),
        derived out-of-band from the instance master key at deploy time.

        DE-04 model (Option C): ``joblib.load`` executes arbitrary code, so a
        pack that crosses an UNTRUSTED boundary must be refused before
        deserialisation unless its provenance is cryptographically verified. A
        signature is therefore REQUIRED whenever either holds:
          - the pack is untrusted (``self._trusted`` is False -- e.g. a
            caller-supplied ``pack_dir``), OR
          - ``DECOY_PACK_REQUIRE_SIGNATURE`` is enabled (opt-in hard lockdown,
            which also covers the trusted default; ``1``/``true``/``yes``/``on``,
            any case; see :func:`_require_signature_enabled`).

        The trusted first-party default pack (shipped in the wheel, already
        SHA-256 verified, provenance-pinned) is otherwise governed only by that
        opt-in flag, so it keeps loading out of the box while an
        externally-supplied pack must carry a verifiable signature or be refused.

        Behaviour, given ``require_sig = untrusted or flag``:
          - Key configured + valid HMAC        -> pass (verified; trust irrelevant).
          - Key configured + HMAC mismatch      -> ModelPackLoadError (tampered).
          - Key configured + no HMAC stored     -> ModelPackLoadError (unsigned).
          - No key + require_sig                -> ModelPackLoadError (refused).
          - No key + not require_sig (trusted)  -> warn once; accepted.

        Note on raising vs falling back (L2): this method RAISES; callers using
        :meth:`load_with_fallback` will catch that and degrade to the regex
        baseline (no unverified ML runs, but the job is not aborted). Callers
        that need a hard stop on a require-signature failure must use
        :meth:`load` directly.

        Note on signature scope (L1): the HMAC binds the typed manifest fields
        only (everything ``ModelPackManifest`` knows about, incl. ``sha256`` and
        ``eval_report_hash``); any extra non-dataclass keys in manifest.json are
        outside signature scope but are never read by the loader, and the
        weights are independently SHA-256 checked.
        """
        # Boxed (`_opaque`): this frame raises below while the key is live, and a traceback keeps
        # it; the key is unboxed only inside the call that consumes it.
        key_box = OpaqueBox(load_signing_key_from_env())
        # Fail CLOSED on a set-but-unparseable key: an operator who configured
        # DECOY_PACK_SIGNING_KEY intended enforcement, so a typo'd/invalid value
        # must not silently collapse to "no key" (which would let a tampered
        # signed pack through on the trusted default). Mirrors the fail-closed
        # posture of _require_signature_enabled on an ambiguous flag.
        if key_box.open()[0] is None and os.environ.get(SIGNING_KEY_ENV, "").strip():
            raise_bare(
                _refuse(
                    config_refusal(
                        config_root_position("pre_scan", "model_pack", "signing_key"),
                        Problem.UNPARSEABLE,
                        hint=(
                            "DECOY_PACK_SIGNING_KEY is set but is not a valid signing key; "
                            "refusing to load (fail-closed). Fix the key value "
                            "(64 hex chars / 32 bytes) or unset it"
                        ),
                    )
                )
            )
        signed = bool(manifest.manifest_hmac)
        # A signature is required for any untrusted pack, OR whenever the opt-in
        # hard-lockdown flag is set (which also tightens the trusted default).
        require_sig = _require_signature_enabled() or not self._trusted

        if key_box.open()[0] is not None:
            # A key is configured: enforce the signature regardless of trust.
            if not signed:
                raise_bare(
                    _refuse(
                        config_refusal(
                            config_root_position("pre_scan", "model_pack", "signature"),
                            Problem.MISSING,
                            hint=(
                                "The pack is unsigned (manifest_hmac is empty) but "
                                "DECOY_PACK_SIGNING_KEY is configured. "
                                "Sign the pack with sign_manifest() before deploying"
                            ),
                        )
                    )
                )
            if not verify_manifest(manifest, key_box.open()[0]):
                raise_bare(
                    _refuse(
                        config_refusal(
                            config_root_position("pre_scan", "model_pack", "signature"),
                            Problem.MISMATCH,
                            hint=(
                                "The pack signature verification FAILED. The manifest may have been "
                                "tampered with. Re-sign with the current key or investigate "
                                "the discrepancy"
                            ),
                        )
                    )
                )
            _log.debug("Pack %s signature verified (ML3.2).", self._label)
            return

        # No key configured.
        if require_sig:
            # A refusal across the untrusted boundary is a security event, not a
            # routine fallback: log it distinctly at ERROR even though
            # load_with_fallback will downgrade the raise to the regex baseline.
            if not self._trusted:
                _log.error(
                    "SECURITY: refusing to deserialise untrusted model pack %s "
                    "without a verified signature (DE-04).",
                    self._label,
                )
            at_signature = config_root_position("pre_scan", "model_pack", "signature")
            if not self._trusted:
                raise_bare(
                    _refuse(
                        config_refusal(
                            at_signature,
                            Problem.MISSING,
                            hint=(
                                "Refusing to load the pack: it crosses an untrusted boundary "
                                "(not the first-party default pack), so its provenance MUST "
                                "be verified, but no DECOY_PACK_SIGNING_KEY is configured "
                                "(DE-04). Sign the pack (sign_manifest / sign_pack) and set "
                                "DECOY_PACK_SIGNING_KEY to the key derived from the instance "
                                "master key (derive_pack_signing_key)"
                            ),
                        )
                    )
                )
            raise_bare(
                _refuse(
                    config_refusal(
                        at_signature,
                        Problem.MISSING,
                        hint=(
                            "Refusing to load the pack: DECOY_PACK_REQUIRE_SIGNATURE is "
                            "enabled, but no DECOY_PACK_SIGNING_KEY is configured (DE-04). "
                            "Sign the pack (sign_manifest / sign_pack) and set "
                            "DECOY_PACK_SIGNING_KEY to the key derived from the instance "
                            "master key (derive_pack_signing_key)"
                        ),
                    )
                )
            )

        # Trusted default pack, hard-lockdown not enabled: accept but flag.
        if signed:
            _log.warning(
                "Pack %s has a manifest_hmac signature but DECOY_PACK_SIGNING_KEY "
                "is not configured; signature verification skipped.",
                self._label,
            )
        else:
            _log.warning(
                "Pack %s is unsigned (manifest_hmac empty) and no "
                "DECOY_PACK_SIGNING_KEY is configured. "
                "Provenance cannot be verified (ML3.2).",
                self._label,
            )

    def _deserialise(self, model_bytes: bytes) -> dict[str, Any]:
        # SHA-256 verified above before reaching this point.
        # joblib.load of a trusted, locally generated, hash-verified artifact.
        at_weights = config_root_position("pre_scan", "model_pack", Member("model.joblib"))
        library_missing = False
        try:
            import io

            import joblib
        except ImportError:
            library_missing = True
        if library_missing:
            raise_bare(
                _refuse(
                    config_refusal(
                        config_root_position("pre_scan", "model_pack", "joblib"),
                        Problem.NOT_FOUND,
                        hint="joblib is a base dependency and failed to import. Reinstall decoy-engine",
                    ),
                    cause="import",
                )
            )
        # An import failure while unpickling (a runtime library the pack needs) is its own
        # cause; any other failure is the pack itself.
        import_failed = False
        try:
            return read_config(
                lambda: dict(joblib.load(io.BytesIO(model_bytes))),
                at_weights,
                _refuse,
                passes=(ImportError,),
            )
        except ImportError:
            import_failed = True
        raise_bare(
            _refuse(
                config_refusal(
                    at_weights,
                    Problem.UNREADABLE,
                    hint="The weights could not be deserialised",
                ),
                cause="import" if import_failed else "pack",
            )
        )
