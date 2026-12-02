"""Fixture: a dynamic exception lookup."""

import importlib


def denied() -> object:
    module = importlib.import_module("decoy_engine.fileaccess")
    return getattr(module, "FileAccessDenied")  # noqa: B009
