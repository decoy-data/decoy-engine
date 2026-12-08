"""W7: `register_secret_provider` stays at its home module after the root binding is removed."""

from __future__ import annotations

from decoy_engine.secret_providers import API_VERSION, register_secret_provider


class _StubProvider:
    api_version = API_VERSION
    scheme = "w7stub"


def test_provider_registered_through_the_home_import_resolves(registry) -> None:
    stub = _StubProvider()
    register_secret_provider(stub)  # type: ignore[arg-type]
    assert registry.get(stub.scheme) is stub
