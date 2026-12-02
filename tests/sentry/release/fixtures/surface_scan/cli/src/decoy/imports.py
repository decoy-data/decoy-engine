"""Fixture: a plain from-import of an engine name."""

from decoy_engine.vault import VaultWriter


def writer() -> object:
    return VaultWriter
