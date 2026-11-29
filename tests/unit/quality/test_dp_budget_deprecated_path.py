"""The old `quality.dp_budget.OpenDpReleaseSession` path warns and still resolves.

The class lives in `quality.dp_session`. The old path is a deprecation shim that returns the
same class object and names the new path in its warning.
"""

from __future__ import annotations

import importlib

import pytest


def test_old_path_warns_and_returns_the_same_class() -> None:
    from decoy_engine.quality.dp_session import OpenDpReleaseSession as NewPathClass

    mod = importlib.import_module("decoy_engine.quality.dp_budget")
    with pytest.warns(DeprecationWarning, match=r"decoy_engine\.quality\.dp_session"):
        old = mod.OpenDpReleaseSession
    assert old is NewPathClass


def test_from_import_on_the_old_path_warns() -> None:
    with pytest.warns(DeprecationWarning, match=r"decoy_engine\.quality\.dp_session"):
        exec("from decoy_engine.quality.dp_budget import OpenDpReleaseSession")  # noqa: S102


def test_other_missing_names_still_raise_attribute_error() -> None:
    mod = importlib.import_module("decoy_engine.quality.dp_budget")
    with pytest.raises(AttributeError):
        mod.NotAThing  # noqa: B018


def test_new_path_does_not_warn() -> None:
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        from decoy_engine.quality.dp_session import OpenDpReleaseSession  # noqa: F401
