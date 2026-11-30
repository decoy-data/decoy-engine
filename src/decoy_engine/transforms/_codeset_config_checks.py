"""Config-time validation for the code_set strategy.

Split out of ``transforms/code_set.py`` (HC-2) to keep that module under its
LOC cap: ``validate_code_set_config``'s gate list grew as HC-2 added the
reserved-licensed-name refusal and the corpus_source_version type check, and
``code_set.py`` already owns strategy-level concepts (config dataclass, apply,
chapter derivation) that do not belong in a validation module.

Operates on a RAW config dict, not a ``CodeSetConfig`` -- so it has no
dependency on ``code_set.py`` and cannot create an import cycle. Called at
config parse time (fast, no I/O). Corpus loading and deeper schema checks
happen in ``_codeset_loader._read_corpus_record`` at apply time, pre-mutation,
so invalid corpora fail closed before any data is changed.

Re-exported from ``transforms/code_set.py`` so
``from decoy_engine.transforms.code_set import validate_code_set_config`` keeps
working unchanged.
"""

from __future__ import annotations

from typing import Any, NoReturn

from decoy_engine import reasons
from decoy_engine._config_text import (
    Expected,
    Problem,
    config_position,
    config_refusal,
    is_corpus_label,
)
from decoy_engine._error_base import raise_bare
from decoy_engine.plan import refusal_error
from decoy_engine.transforms._codeset_loader import _SHIPPED_CORPORA, SHIPPED_CORPUS_NAMES
from decoy_engine.transforms._codeset_provenance import RESERVED_LICENSED_NAMES

# The shipped corpus names a refusal lists. Engine-owned and constant, so it is safe text.


def validate_code_set_config(cfg: dict[str, Any]) -> None:
    """Validate a code_set config dict; raise PlanCompileError on any failure.

    Checks:
      - ``code_set`` is present, non-empty, and a string.
      - ``corpus_source_version`` (when present) is a scalar release id
        (str or an unquoted-YAML number), not a bool/list/dict.
      - The name is not a reserved licensed corpus (e.g. "cpt") requested
        with ``corpus_source`` "shipped" (or absent) -- those are upload-only
        (HC-2 D2b). Checked BEFORE the shipped-corpus lookup below so the
        error is the specific licensing one, not the generic "not found"
        (reserved names are deliberately absent from ``_SHIPPED_CORPORA``).
      - When ``corpus_source`` is not a ``customer:`` prefix (i.e. a shipped
        load), the name must be a known shipped corpus.

    A refusal names the field and the problem, never the supplied value: the name can be a
    URL or path.

    Args:
        cfg: Raw config dict.

    Raises:
        PlanCompileError: Any validation failure.
    """
    at_name = config_position("provider_config", "code_set")
    name = cfg.get("code_set")
    # `not isinstance(name, str)` guards a free-form provider_config that supplies a non-string
    # (e.g. `code_set: [icd10]`): the membership tests below would otherwise raise a raw
    # `TypeError: unhashable type` instead of a coded compile error.
    if not name:
        raise_bare(
            refusal_error(
                reasons.plan.CODE_SET_NAME_MISSING,
                config_refusal(
                    at_name,
                    Problem.MISSING,
                    expected=Expected.NAME,
                    hint="Example: icd10, hcpcs, ndc, mcc, or a customer corpus name",
                ),
            )
        )
    if not isinstance(name, str):
        raise_bare(
            refusal_error(
                reasons.plan.CODE_SET_NAME_MISSING,
                config_refusal(at_name, Problem.WRONG_TYPE, expected=Expected.STRING, got=name),
            )
        )

    # A corpus_source_version pin must be a scalar release id (str, or an
    # unquoted-YAML number). A bool/list/dict is not a version; reject it with
    # a coded error rather than let `... or None` silently DISABLE the pin
    # (a `false` pin failing open is a silent wrong-corpus risk -- Codex HIGH).
    version = cfg.get("corpus_source_version")
    # bool checked first: bool is a subclass of int, so `False` would otherwise
    # pass the `isinstance(..., (str, int))` allow-list.
    if isinstance(version, bool) or (version is not None and not isinstance(version, (str, int))):
        raise_bare(
            refusal_error(
                reasons.plan.CODE_SET_CORPUS_SOURCE_VERSION_INVALID,
                config_refusal(
                    config_position("provider_config", "corpus_source_version"),
                    Problem.WRONG_TYPE,
                    expected=Expected.RELEASE_ID,
                    got=version,
                    hint="Quote the release, e.g. corpus_source_version: '2024'",
                ),
            )
        )

    source = str(cfg.get("corpus_source", "shipped"))
    # Match `_resolve_corpus_path`'s routing exactly: ANY source that is not a
    # `customer:` prefix loads a shipped corpus. Keying only on `== "shipped"`
    # let malformed sources ("Shipped", " shipped ", None) skip the reserved-
    # name + not-found gates at compile while still resolving as shipped at
    # apply time (Codex/Dennis MEDIUM). Kept in sync deliberately.
    is_shipped_source = not source.startswith("customer:")

    if name.strip().lower() in RESERVED_LICENSED_NAMES and is_shipped_source:
        raise_bare(
            refusal_error(
                reasons.plan.CODE_SET_RESERVED_LICENSED_NAME,
                config_refusal(
                    at_name,
                    Problem.NOT_ALLOWED,
                    hint=(
                        "This is a licensed code set the engine never ships "
                        "(AMA CPT license or proprietary grouper). It is upload-only: "
                        "set corpus_source: customer:<path> to your own licensed copy"
                    ),
                ),
            )
        )

    if is_shipped_source and name not in _SHIPPED_CORPORA:
        _refuse_unknown_shipped_name(at_name)


def _refuse_unknown_shipped_name(at_name: Any) -> NoReturn:
    """Refuse a name the shipped registry does not hold: `code_set_corpus_not_found`."""
    raise_bare(
        refusal_error(
            reasons.plan.CODE_SET_CORPUS_NOT_FOUND,
            config_refusal(
                at_name,
                Problem.NOT_FOUND,
                choices=SHIPPED_CORPUS_NAMES,
                hint="To use a custom corpus, set corpus_source: customer:<path>",
            ),
        )
    )


def check_code_set_label(name: str, corpus_source: str = "shipped") -> None:
    """Refuse a `code_set` value that holds anything but label characters.

    A `code_set` value names a corpus, so a URL mark (a token, userinfo) never belongs in it.
    `CodeSetConfig.__post_init__` calls this, so every construction path, `from_dict` and a
    direct one, is covered before any evidence can name the value. Value-free.

    A shipped-routed name is a registry key, so a name outside the registry is refused as
    unknown (`code_set_corpus_not_found`) before the character check, like every other
    shipped-corpus resolver. Only a customer label reaches the character check unknown.
    """
    if not is_corpus_label(name):
        if not corpus_source.startswith("customer:") and name not in _SHIPPED_CORPORA:
            _refuse_unknown_shipped_name(config_position("provider_config", "code_set"))
        raise_bare(
            refusal_error(
                reasons.plan.CODE_SET_CORPUS_SOURCE_CREDENTIALS,
                config_refusal(
                    config_position("provider_config", "code_set"),
                    Problem.NOT_ALLOWED,
                    hint=(
                        "A code_set name must hold only letters, digits and _ - . : and "
                        "spaces. Keep a path or URL, and any secret, out of the name"
                    ),
                ),
            )
        )


def check_mode(mode: object) -> None:
    """Refuse a mode other than ``mask`` or ``gen``. Value-free: the text never repeats it.

    The strategy handler calls this when it consumes the config, so a column with no
    non-null row (or no row a gate matches) is refused as well as one that dispatches.
    """
    if mode not in ("mask", "gen"):
        raise ValueError("code_set: unsupported mode. Use 'mask' or 'gen'.")
