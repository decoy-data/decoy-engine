"""Plan check: a code_set corpus locator or name must not carry credentials.

A corpus_source or code_set name that holds URL userinfo, or a query or fragment on a URL, would
be copied verbatim into the plan YAML and every file the CLI writes from it. The check refuses it
at validate and compile, before the plan exists, with the one locator recognizer
(`scan_locator`). It reads every `corpus_source` and `code_set` string under the
tables, with or without the `customer:` prefix. The message names the config position, never the
value.
"""

from collections.abc import Iterator
from typing import Any

from decoy_engine import reasons
from decoy_engine._config_text import ConfigPosition, Problem, config_position, config_refusal
from decoy_engine._error_base import raise_bare
from decoy_engine._safe_text._locator import scan_locator
from decoy_engine.plan._errors import PlanCompileError, refusal_error

_FIELDS = ("corpus_source", "code_set")
_HINT = (
    "A code_set corpus_source or code_set name must not carry credentials (URL userinfo, or a "
    "query or fragment on a URL). Keep the secret out of the locator and give the file access "
    "through the environment or a credentials file"
)
_PREFIX = "customer:"
# A code_set value is a corpus name, never a locator (a path goes in corpus_source). The shipped
# names and the customer labels in the docs hold ASCII letters, digits and these characters only.
_NAME_EXTRA = "_-."


def _is_label(text: str) -> bool:
    """True when `text` holds only ASCII letters, digits and `_-.`: one allowlist, so a new
    spelling of a URL mark needs no new rule."""
    return all(ch.isascii() and (ch.isalnum() or ch in _NAME_EXTRA) for ch in text)


def _values(node: Any) -> Iterator[tuple[str, str]]:
    """Every `(field, text)` pair of a corpus field under `node`, at any depth."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key in _FIELDS and isinstance(value, str):
                yield key, value
            else:
                yield from _values(value)
    elif isinstance(node, list):
        for item in node:
            yield from _values(item)


def _refusal_at(at: ConfigPosition) -> PlanCompileError:
    return refusal_error(
        reasons.plan.CODE_SET_CORPUS_SOURCE_CREDENTIALS,
        config_refusal(at, Problem.NOT_ALLOWED, hint=_HINT),
    )


def _credentials_refusal(field: str) -> PlanCompileError:
    """The one refusal for a credential-bearing field; it names the field, never the value."""
    if field == "code_set":
        return _refusal_at(config_position("provider_config", "code_set"))
    return _refusal_at(config_position("provider_config", "corpus_source"))


def check_code_set_corpus_locators(config: dict[str, Any]) -> None:
    """Refuse a credential-bearing corpus_source or code_set before plan construction.

    Config-only; runs in both compile branches and in `run_config_only_checks`.

    Raises:
        PlanCompileError: `code_set_corpus_source_credentials`.
    """
    for field, text in _values(config.get("tables")):
        text = text.removeprefix(_PREFIX)
        if scan_locator(text).carries_credentials or (field == "code_set" and not _is_label(text)):
            raise_bare(_credentials_refusal(field))
