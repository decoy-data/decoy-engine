"""Cases shared by the `email_mask` tests."""

from __future__ import annotations

from typing import Any


class _Str(str):
    pass


GOOD_OPTIONS = [{"keep": "domain"}, {"keep": "domain_class"}]

# (provider_config, the fault `keep_problem` names)
BAD_OPTIONS: list[tuple[Any, str]] = [
    ({"keep": True}, "keep_invalid"),
    ({"keep": 1}, "keep_invalid"),
    ({"keep": "Domain"}, "keep_invalid"),
    ({"keep": "DOMAIN_CLASS"}, "keep_invalid"),
    ({"keep": "domain "}, "keep_invalid"),
    ({"keep": ""}, "keep_invalid"),
    ({"keep": None}, "keep_invalid"),
    ({}, "keep_invalid"),
    ({"keep": ["domain"]}, "keep_invalid"),
    ({"keep": {"domain": 1}}, "keep_invalid"),
    ({"keep": _Str("domain")}, "keep_invalid"),
    ({"keep": "domain", "extra": 1}, "option_unknown"),
    ({"other": "domain"}, "option_unknown"),
    (None, "keep_invalid"),
    ("domain", "keep_invalid"),
    (["keep"], "keep_invalid"),
]
