"""Catalog of the ``config`` namespace: run parameters (PIPE-PARAMS).

Summaries double as the refusal text the CLI shows, so none names a parameter value, a location
or a secret reference. A message that names a parameter prints ``param:<name>`` itself.
"""

from __future__ import annotations

from decoy_engine.reasons import _catalog
from decoy_engine.reasons._types import UNRELEASED as UNRELEASED

__all__ = [
    "PARAM_COMMAND_UNSUPPORTED",
    "PARAM_DUPLICATE",
    "PARAM_FILE_MALFORMED",
    "PARAM_FILE_UNREADABLE",
    "PARAM_INVALID_VALUE",
    "PARAM_MISSING",
    "PARAM_POSITION_UNSUPPORTED",
    "PARAM_SECRET_REF_DEFAULT",
    "PARAM_UNDECLARED",
    "PARAM_UNUSED",
]

_d = _catalog.config("decoy.params")

PARAM_UNDECLARED = _d(
    "param.undeclared",
    "A parameter was given that the pipeline does not declare.",
    since=UNRELEASED,
)
PARAM_MISSING = _d(
    "param.missing",
    "A declared parameter has no value from the command line, the values file or a default.",
    since=UNRELEASED,
)
PARAM_UNUSED = _d(
    "param.unused",
    "A declared parameter is used at no position in the pipeline.",
    since=UNRELEASED,
)
PARAM_DUPLICATE = _d(
    "param.duplicate",
    "A parameter is declared twice, or is given twice from one source.",
    since=UNRELEASED,
)
PARAM_INVALID_VALUE = _d(
    "param.invalid_value",
    "A parameter value is not valid at the position it fills.",
    since=UNRELEASED,
)
PARAM_POSITION_UNSUPPORTED = _d(
    "param.position_unsupported",
    "A parameter reference is at a position that does not take one.",
    since=UNRELEASED,
)
PARAM_SECRET_REF_DEFAULT = _d(
    "param.secret_ref_default",
    "A parameter that supplies the mask secret reference must not have a default.",
    since=UNRELEASED,
)
PARAM_FILE_UNREADABLE = _d(
    "param.file_unreadable",
    "The parameter values file is missing or is not readable UTF-8 text.",
    since=UNRELEASED,
)
PARAM_FILE_MALFORMED = _d(
    "param.file_malformed",
    "A line of the parameter values file is not a NAME=VALUE pair.",
    since=UNRELEASED,
)
PARAM_COMMAND_UNSUPPORTED = _d(
    "param.command_unsupported",
    "This command cannot yet run a pipeline that declares parameters.",
    since=UNRELEASED,
)
