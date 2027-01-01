"""The skip for tests that need a hard memory cap on the isolated child."""

import pytest

from decoy_engine.fileaccess import host_is_darwin

needs_hard_cap = pytest.mark.skipif(
    host_is_darwin(), reason="macOS refuses a hard memory cap on the isolated child"
)
