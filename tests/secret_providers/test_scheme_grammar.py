"""83-E1: the scheme grammar table and the reserved placeholder names (AT-83-13)."""

from __future__ import annotations

import pytest

from decoy_engine.keyprovider import MaskSecretError
from decoy_engine.secret_providers import (
    API_VERSION,
    SecretProviderRegistry,
    SecretProviderUnknown,
    parse_ref,
    register_secret_provider,
)
from decoy_engine.secret_providers import _types as types_mod
from decoy_engine.secret_providers._types import (
    RESERVED_SCHEMES,
    SCHEME_GRAMMARS,
    store_schemes,
)

_VAULT_REF = "vault://kv/app/db?version=3&field=key&encoding=base64"


class _Provider:
    api_version = API_VERSION

    def __init__(self, scheme: str) -> None:
        self.scheme = scheme


@pytest.mark.parametrize("name", ["param", "store"])
def test_registry_refuses_the_reserved_placeholder_names(name: str) -> None:
    registry = SecretProviderRegistry()
    with pytest.raises(ValueError, match="reserved"):
        registry.register(_Provider(name))  # type: ignore[arg-type]
    assert registry.schemes() == ()


@pytest.mark.parametrize("name", ["param", "store"])
def test_constructor_and_default_registry_refuse_the_reserved_names(name: str, registry) -> None:
    with pytest.raises(ValueError, match="reserved"):
        SecretProviderRegistry((_Provider(name),))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="reserved"):
        register_secret_provider(_Provider(name))  # type: ignore[arg-type]
    with pytest.raises(SecretProviderUnknown):
        registry.get(name)


@pytest.mark.parametrize("name", ["params", "storefront", "aws-sm", "gcp-sm", "azure-kv", "vault"])
def test_other_names_register_as_before(name: str) -> None:
    registry = SecretProviderRegistry((_Provider(name),))  # type: ignore[arg-type]
    assert registry.schemes() == (name,)


def test_reserved_set_is_exactly_the_two_placeholder_names() -> None:
    assert frozenset({"param", "store"}) == RESERVED_SCHEMES


def test_a_reserved_name_still_parses_so_the_registry_owns_the_refusal() -> None:
    assert parse_ref("store:held").scheme == "store"
    assert parse_ref("param:client_key").scheme == "param"
    registry = SecretProviderRegistry()
    for name in RESERVED_SCHEMES:
        with pytest.raises(SecretProviderUnknown):
            registry.get(name)


def test_grammar_table_names_every_builtin_scheme_with_its_kind() -> None:
    assert {s: g.kind for s, g in SCHEME_GRAMMARS.items()} == {
        "env": "local",
        "file": "local",
        "vault": "store",
    }
    assert store_schemes() == ("vault",)
    assert not set(SCHEME_GRAMMARS) & RESERVED_SCHEMES
    assert all(key == row.scheme for key, row in SCHEME_GRAMMARS.items())


def test_grammar_table_is_read_only() -> None:
    with pytest.raises(TypeError):
        SCHEME_GRAMMARS["x"] = SCHEME_GRAMMARS["env"]  # type: ignore[index]


def test_the_vault_reference_is_parsed_by_its_table_entry() -> None:
    ref = parse_ref(_VAULT_REF)
    assert (ref.scheme, ref.locator, ref.version, ref.field) == (
        "vault",
        "kv/app/db",
        "3",
        "key",
    )
    # The same text without the pinned query is not a valid reference: the table entry, not a
    # scheme-name test in the dispatch, picks the parser.
    with pytest.raises(MaskSecretError):
        parse_ref("vault://kv/app/db")


def test_an_added_table_row_is_used_by_the_parser(monkeypatch: pytest.MonkeyPatch) -> None:
    """A new store needs one table row and no edit to the dispatch."""
    row = types_mod.SchemeGrammar(
        scheme="demo-sm",
        kind="store",
        parse=lambda text: types_mod.SecretRef(scheme="demo-sm", locator="x"),
    )
    monkeypatch.setattr(
        types_mod, "SCHEME_GRAMMARS", {**SCHEME_GRAMMARS, "demo-sm": row}, raising=True
    )
    assert parse_ref("demo-sm://anything").locator == "x"
    assert types_mod.store_schemes() == ("demo-sm", "vault")
