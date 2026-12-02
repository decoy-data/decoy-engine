"""Fixture: an unrelated enum that shares a name with an engine enum."""

import enum


class Phase(enum.Enum):
    START = "start"
