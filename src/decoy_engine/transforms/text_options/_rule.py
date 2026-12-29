"""The option rule of `text_redact` and `text_mask`: which keys and values the strategies run.

`text_redact` reads four keys of its options: `token`, `label_token`, `detectors` and `ner`.
`text_mask` reads eight. The key names are in `transforms.option_lists`; this module holds the value
rule and the `ner` rule the two share. The plan
checks (`plan/checks/_text_options.py`) and the handlers on every route ask this module, so a
config a check admits is one the handlers run, and a handler reached with any other config raises
instead of choosing a reading for it.

The model is closed-schema validation as JSON Schema and Pydantic do it (`type`, `enum`,
`additionalProperties: false` / `extra="forbid"` with strict types): each key has one accepted
type, a listed id comes from a fixed set, and a key outside the set is refused. A finding holds a
closed fault, engine-owned key names and an item index. It never holds the refused value or a key
the config wrote.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from typing import Any

from decoy_engine.detection.detectors import SPAN_DETECTOR_IDS
from decoy_engine.detection.ner import NER_ENTITY_MAP
from decoy_engine.transforms.option_lists import NER_OPTION_KEYS, STRATEGY_OPTION_KEYS

__all__ = [
    "NER_ENTITY_IDS",
    "NER_KEYS",
    "SUB_FLOOR_SPAN_POLICIES",
    "TEXT_MASK_OPTION_KEYS",
    "TEXT_REDACT_OPTION_KEYS",
    "UNMATCHED_SPAN_POLICIES",
    "OptionFault",
    "OptionFinding",
    "ner_option_finding",
    "text_mask_option_finding",
    "text_redact_option_finding",
]

# The names come from the one list, `transforms.option_lists`.
TEXT_REDACT_OPTION_KEYS: tuple[str, ...] = STRATEGY_OPTION_KEYS["text_redact"].keys
TEXT_MASK_OPTION_KEYS: tuple[str, ...] = STRATEGY_OPTION_KEYS["text_mask"].keys
NER_KEYS: tuple[str, ...] = NER_OPTION_KEYS.keys
UNMATCHED_SPAN_POLICIES: tuple[str, ...] = ("redact", "passthrough", "replace_with_token")
SUB_FLOOR_SPAN_POLICIES: tuple[str, ...] = ("redact", "synthetic")
# What an unset `sub_floor_span` means: the value that cannot be encrypted is never left readable.
SUB_FLOOR_SPAN_DEFAULT = "redact"
NER_ENTITY_IDS: frozenset[str] = frozenset(NER_ENTITY_MAP.values())


class OptionFault(Enum):
    NOT_A_MAPPING = "not_a_mapping"
    UNKNOWN_KEY = "unknown_key"
    WRONG_TYPE = "wrong_type"
    UNKNOWN_ID = "unknown_id"
    EMPTY = "empty"


@dataclass(frozen=True)
class OptionFinding:
    """Why an option is refused. `key` is one of the strategy's option keys, or None when the
    options are not a mapping or hold a key outside the set; `sub_key` is a member of `NER_KEYS`
    or None; `index` is the position of a refused list item or None."""

    fault: OptionFault
    key: str | None = None
    sub_key: str | None = None
    index: int | None = None


def _id_list(
    value: Any, allowed: frozenset[str], key: str, sub: str | None
) -> OptionFinding | None:
    if value is None:
        return None
    if type(value) not in (list, tuple):
        return OptionFinding(OptionFault.WRONG_TYPE, key, sub)
    for i, item in enumerate(value):
        if type(item) is not str:
            return OptionFinding(OptionFault.WRONG_TYPE, key, sub, i)
        if item not in allowed:
            return OptionFinding(OptionFault.UNKNOWN_ID, key, sub, i)
    return None


def _unknown_key(options: Mapping[Any, Any], keys: tuple[str, ...]) -> bool:
    return any(type(name) is not str or name not in keys for name in options)


def ner_option_finding(ner: Any) -> OptionFinding | None:
    """The first refused part of an `ner` option, or None. Null and a boolean are accepted; a
    mapping must be non-empty and hold only `model` and `entities`."""
    if ner is None or type(ner) is bool:
        return None
    if not isinstance(ner, Mapping):
        return OptionFinding(OptionFault.WRONG_TYPE, "ner")
    if not ner:
        return OptionFinding(OptionFault.EMPTY, "ner")
    if _unknown_key(ner, NER_KEYS):
        return OptionFinding(OptionFault.UNKNOWN_KEY, "ner")
    if ner.get("model") is not None and type(ner["model"]) is not str:
        return OptionFinding(OptionFault.WRONG_TYPE, "ner", "model")
    return _id_list(ner.get("entities"), NER_ENTITY_IDS, "ner", "entities")


def text_redact_option_finding(options: Any) -> OptionFinding | None:
    """The first refused option of a `text_redact` config, in key order, or None."""
    if options is None:
        return None
    if not isinstance(options, Mapping):
        return OptionFinding(OptionFault.NOT_A_MAPPING)
    if _unknown_key(options, TEXT_REDACT_OPTION_KEYS):
        return OptionFinding(OptionFault.UNKNOWN_KEY)
    if "token" in options and type(options["token"]) is not str:
        return OptionFinding(OptionFault.WRONG_TYPE, "token")
    if "label_token" in options and type(options["label_token"]) is not bool:
        return OptionFinding(OptionFault.WRONG_TYPE, "label_token")
    found = _id_list(options.get("detectors"), SPAN_DETECTOR_IDS, "detectors", None)
    return found if found is not None else ner_option_finding(options.get("ner"))


def text_mask_option_finding(options: Any) -> OptionFinding | None:
    """The first refused key, policy or `ner` part of a `text_mask` config, or None. The values of
    the other keys are checked by the strategy's own plan check. A null policy means absent."""
    if options is None:
        return None
    if not isinstance(options, Mapping):
        return OptionFinding(OptionFault.NOT_A_MAPPING)
    if _unknown_key(options, TEXT_MASK_OPTION_KEYS):
        return OptionFinding(OptionFault.UNKNOWN_KEY)
    if options.get("unmatched_span_policy") not in (None, *UNMATCHED_SPAN_POLICIES):
        return OptionFinding(OptionFault.UNKNOWN_ID, "unmatched_span_policy")
    if options.get("sub_floor_span") not in (None, *SUB_FLOOR_SPAN_POLICIES):
        return OptionFinding(OptionFault.UNKNOWN_ID, "sub_floor_span")
    return ner_option_finding(options.get("ner"))
