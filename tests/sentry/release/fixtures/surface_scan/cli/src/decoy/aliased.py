"""Fixture: an engine type reached through a private module alias."""

import decoy_engine.plan._types as _types


def seed() -> object:
    return _types.ColumnSeed
