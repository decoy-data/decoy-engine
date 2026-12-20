"""The `deterministic` resolver: one answer for a raw column and for its validated form."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from decoy_engine.config import ColumnConfig, PipelineConfig
from decoy_engine.contracts.value_keyed import (
    COMPOSITE_DOMAIN_POOL_DEFAULT,
    COMPOSITE_EMAIL_FORMAT_DEFAULT,
    composite_default_namespace,
    composite_member_names,
    default_namespace,
    own_scope_namespace,
    pool_scope_fields,
    resolve_deterministic,
)
from decoy_engine.secret_providers import secret_requirements_for_config

KIND_FIRST_NAME = "kind/person_first_name/default/10000/default"


def _config(column: dict[str, Any]) -> dict[str, Any]:
    return {"tables": [{"name": "people", "columns": [column]}]}


def _faker(**extra: Any) -> dict[str, Any]:
    return {"name": "first_name", "strategy": "faker", "provider": "person_first_name", **extra}


@pytest.mark.parametrize(
    "column",
    [
        {},
        {"deterministic": None},
        {"strategy": "hash"},
        {"strategy": "nested"},
    ],
)
def test_omitted_or_null_flag_is_false_unless_always_value_keyed(column: dict[str, Any]) -> None:
    assert resolve_deterministic(column) is False


@pytest.mark.parametrize(
    "column",
    [
        {"strategy": "faker"},
        {"strategy": "faker", "deterministic": None},
        {"strategy": "faker", "cardinality_mode": "reuse"},
        {"strategy": "faker", "cardinality_mode": "unique"},
        {"strategy": "faker", "cardinality_mode": "match_source_cardinality"},
        {"strategy": "faker", "cardinality_mode": "scale_source_cardinality"},
        {"strategy": "categorical"},
    ],
)
def test_a_faker_outside_a_group_and_a_categorical_are_value_keyed_in_every_mode(
    column: dict[str, Any],
) -> None:
    assert resolve_deterministic(column) is True


def test_a_composite_member_is_value_keyed_like_any_faker() -> None:
    """The group keys on its whole source tuple, so omission reads true for a member too. The
    `composite` argument stays in the signature and no longer changes the answer."""
    column = {"name": "first_name", "strategy": "faker"}
    assert resolve_deterministic(column, {"first_name", "last_name"}) is True
    assert resolve_deterministic(column, {"last_name"}) is True


def test_a_written_false_beats_the_default_only_where_a_position_draw_is_left() -> None:
    assert resolve_deterministic({"strategy": "hash", "deterministic": False}) is False
    # Validation refuses the faker spelling and a categorical reads it as true.
    assert resolve_deterministic({"strategy": "faker", "deterministic": False}) is True
    assert resolve_deterministic({"strategy": "categorical", "deterministic": False}) is True
    # A member written false still reads true here; validation refuses it separately.
    column = {"name": "a", "strategy": "faker", "deterministic": False}
    assert resolve_deterministic(column, {"a", "b"}) is True


def test_composite_members_include_a_column_only_a_peer_names() -> None:
    columns = [
        {"name": "a", "coherent_with": ["b"]},
        {"name": "b"},
        {"name": "c"},
    ]
    assert composite_member_names(columns) == {"a", "b"}


@pytest.mark.parametrize("value", [True, False, "true", "false", "yes", "no", "on", "off", 1, 0])
def test_every_schema_valid_spelling_reads_as_the_model_reads_it(value: Any) -> None:
    validated = ColumnConfig.model_validate(
        {"name": "c", "strategy": "faker", "deterministic": value}
    )
    assert resolve_deterministic({"deterministic": value}) is validated.deterministic


@pytest.mark.parametrize("value", ["maybe", 2, "", [1]])
def test_a_value_the_schema_refuses_reads_as_its_truthiness(value: Any) -> None:
    assert resolve_deterministic({"deterministic": value}) is bool(value)


def test_validation_keeps_a_plain_bool_and_refuses_null() -> None:
    omitted = ColumnConfig.model_validate({"name": "c", "strategy": "faker"})
    assert omitted.deterministic is False  # the column model alone does not know its table
    assert omitted.model_dump()["deterministic"] is False
    with pytest.raises(ValidationError):
        ColumnConfig.model_validate({"name": "c", "strategy": "faker", "deterministic": None})


def test_allow_collisions_is_not_folded_into_the_stored_flag() -> None:
    column = ColumnConfig.model_validate(
        {"name": "c", "strategy": "faker", "namespace": "n", "allow_collisions": True}
    )
    assert resolve_deterministic({"allow_collisions": True}) is False
    assert column.deterministic is False


@pytest.mark.parametrize(
    ("column", "keyed"),
    [
        (_faker(), True),
        (_faker(deterministic=None), True),
        (_faker(cardinality_mode="unique"), True),
        (_faker(deterministic=False), True),
        (_faker(deterministic="false"), True),
        (_faker(deterministic=True, namespace="n"), True),
        (_faker(deterministic="true", namespace="n"), True),
        (_faker(allow_collisions=True, namespace="n"), True),
        (_faker(deterministic=False, allow_collisions=True, namespace="n"), True),
    ],
)
def test_the_raw_secret_walk_follows_the_resolver(column: dict[str, Any], keyed: bool) -> None:
    assert bool(secret_requirements_for_config(_config(column))) is keyed


@pytest.mark.parametrize(
    ("given", "sparse"),
    [({}, {}), ({"deterministic": False}, {"deterministic": False})],
    ids=["omitted", "explicit-false"],
)
def test_dumps_keep_an_omitted_flag_out_of_the_sparse_dump(
    given: dict[str, Any], sparse: dict[str, Any]
) -> None:
    column = ColumnConfig.model_validate({"name": "c", "strategy": "faker", **given})
    dumped = column.model_dump(exclude_unset=True)
    assert {k: v for k, v in dumped.items() if k == "deterministic"} == sparse
    assert column.model_dump()["deterministic"] is False
    assert ("deterministic" in column.model_fields_set) is bool(given)


@pytest.mark.parametrize("spelling", ["false", "no", "off", "0", "true", "yes"])
def test_raw_and_validated_requirements_agree_for_string_spellings(spelling: str) -> None:
    for flag in ("deterministic", "allow_collisions"):
        # A masking faker cannot write a false flag, so a strategy that can stands in for it.
        raw = _config({"name": "c", "strategy": "redact", "namespace": "n", flag: spelling})
        full = {
            "version": 2,
            "global_settings": {},
            "sources": {
                "people": {"type": "file", "format": "csv", "has_header": True, "path": "in.csv"}
            },
            **raw,
            "targets": {"people": {"type": "file", "format": "csv", "path": "out.csv"}},
        }
        validated = PipelineConfig.model_validate(full).model_dump()
        assert secret_requirements_for_config(raw) == secret_requirements_for_config(validated), (
            flag,
            spelling,
        )


def test_validation_stamps_the_default_and_the_namespace() -> None:
    full = {
        "version": 2,
        "global_settings": {},
        "sources": {
            "people": {"type": "file", "format": "csv", "has_header": True, "path": "in.csv"}
        },
        "tables": [
            {"name": "people", "columns": [_faker(), _faker(name="c2", cardinality_mode="unique")]}
        ],
        "targets": {"people": {"type": "file", "format": "csv", "path": "out.csv"}},
    }
    first, second = PipelineConfig.model_validate(full).model_dump()["tables"][0]["columns"]
    assert (first["deterministic"], first["namespace"]) == (True, KIND_FIRST_NAME)
    assert (second["deterministic"], second["namespace"]) == (True, KIND_FIRST_NAME)


@pytest.mark.parametrize(
    ("table", "column", "expected"),
    [
        ("people", "first_name", "people.first_name"),
        ("sales.eu", "name", "sales\\.eu.name"),
        ("sales", "eu.name", "sales.eu\\.name"),
        ("a\\", "b", "a\\\\.b"),
        ("a", "\\.b", "a.\\\\\\.b"),
    ],
)
def test_default_namespace_escapes_dots_and_backslashes(
    table: str, column: str, expected: str
) -> None:
    """A plain name keeps `<table>.<column>`; a dot or backslash inside a name is escaped."""
    assert own_scope_namespace(table, column) == expected


def test_default_namespace_is_injective_over_dotted_names() -> None:
    """Table `sales.eu` + column `name` and table `sales` + column `eu.name` get two namespaces."""
    names = ["a", "a.b", "a\\", "b", "b.c", "c", "\\", "."]
    seen: dict[str, tuple[str, str]] = {}
    for table in names:
        for column in names:
            namespace = own_scope_namespace(table, column)
            assert seen.setdefault(namespace, (table, column)) == (table, column)


def test_stamp_writes_only_the_own_scope_and_ignores_bindings() -> None:
    """The stamp decides nothing: a namespaces block or a relationship never reaches the dump."""
    full = {
        "version": 2,
        "global_settings": {},
        "sources": {
            name: {"type": "file", "format": "csv", "has_header": True, "path": f"{name}.csv"}
            for name in ("people", "staff")
        },
        "tables": [
            {"name": "people", "columns": [_faker()]},
            {"name": "staff", "columns": [_faker()]},
        ],
        "targets": {
            name: {"type": "file", "format": "csv", "path": f"{name}_out.csv"}
            for name in ("people", "staff")
        },
        "namespaces": {"person_name": {"declared_by": ["people.first_name"]}},
        "relationships": [
            {
                "parent": {"table": "people", "columns": ["first_name"]},
                "children": [{"table": "staff", "columns": ["first_name"]}],
                "orphan_policy": "preserve",
                "namespace": "other",
            }
        ],
    }
    tables = PipelineConfig.model_validate(full).model_dump()["tables"]
    assert [t["columns"][0]["namespace"] for t in tables] == [KIND_FIRST_NAME, KIND_FIRST_NAME]


def test_the_stamp_takes_tables_only() -> None:
    import inspect

    from decoy_engine.contracts.value_keyed import stamp_value_keyed_faker

    assert list(inspect.signature(stamp_value_keyed_faker).parameters) == ["tables"]


def _kind(**column: Any) -> str:
    return default_namespace("people", {"name": "c", "provider": "person_first_name", **column})


def test_the_kind_scope_names_provider_locale_size_and_config_digest() -> None:
    assert _kind() == KIND_FIRST_NAME
    assert _kind(pool_size=500) == "kind/person_first_name/default/500/default"
    assert _kind(provider_config={"pool_size": 500}) == _kind(pool_size=500)
    assert _kind(provider_config={"locale": "en_GB"}).startswith("kind/person_first_name/en_GB/")
    assert _kind(provider_config={"pool_size": None}) == KIND_FIRST_NAME


def test_the_kind_scope_digest_is_the_first_16_hex_of_sha256_over_canonical_json() -> None:
    import hashlib

    digest = hashlib.sha256(b'{"gender":"f"}').hexdigest()[:16]
    assert _kind(provider_config={"gender": "f"}).endswith(f"/10000/{digest}")


def test_the_kind_scope_ignores_the_column_table_and_name() -> None:
    first = default_namespace("people", {"name": "a", "provider": "address_city"})
    second = default_namespace("staff", {"name": "b", "provider": "address_city"})
    assert first == second == "kind/address_city/default/10000/default"


def test_different_pool_settings_do_not_share_a_scope() -> None:
    scopes = {
        _kind(),
        _kind(pool_size=500),
        _kind(provider_config={"locale": "en_GB"}),
        _kind(provider_config={"gender": "f"}),
        _kind(provider_config={"gender": "m"}),
        default_namespace("people", {"name": "c", "provider": "address_city"}),
    }
    assert len(scopes) == 6


def test_the_original_string_entry_point_keeps_the_own_scope_form() -> None:
    """KEY-ONE E3 exported `default_namespace(table, column_name)`; a caller still passes a name."""
    assert default_namespace("customers", "id") == "customers.id"
    assert default_namespace("sales.eu", "name") == default_namespace("sales.eu", {"name": "name"})
    assert default_namespace("sales.eu", "name") != default_namespace("sales", "eu.name")


def test_a_column_with_no_provider_keeps_its_own_scope() -> None:
    assert default_namespace("people", {"name": "c"}) == "people.c"


def test_pool_scope_fields_split_the_config_the_way_the_pool_build_does() -> None:
    scope = pool_scope_fields(
        {
            "provider": "person_first_name",
            "pool_size": 7,
            "provider_config": {"pool_size": 9, "locale": "en_GB", "gender": "f"},
        }
    )
    assert scope is not None
    assert (scope.provider, scope.locale, scope.build_config, scope.pool_size) == (
        "person_first_name",
        "en_GB",
        {"gender": "f"},
        7,
    )


_CANARY = "canary-sk_live_4242"


@pytest.mark.parametrize("bad", [_CANARY, [_CANARY], {"k": _CANARY}, float("inf")])
def test_a_non_numeric_pool_size_is_refused_without_the_submitted_text(bad: Any) -> None:
    full = {
        "version": 2,
        "global_settings": {},
        "sources": {
            "people": {"type": "file", "format": "csv", "has_header": True, "path": "in.csv"}
        },
        "tables": [{"name": "people", "columns": [_faker(provider_config={"pool_size": bad})]}],
        "targets": {"people": {"type": "file", "format": "csv", "path": "out.csv"}},
    }
    with pytest.raises(Exception) as info:
        PipelineConfig.model_validate(full)
    shown = str(info.value) + repr(info.value)
    assert _CANARY not in shown
    assert "pool_size" in shown


def _group(provider: str = "composite_name_email", **config: Any) -> dict[str, Any]:
    return {
        "name": "first_name",
        "strategy": "faker",
        "provider": provider,
        "provider_config": config,
    }


def _bundle(
    *roles: tuple[str, dict[str, Any] | None], names: tuple[str, ...] = ("a", "b", "c")
) -> dict[str, Any]:
    items = [
        {"column": name, "provider": provider, **({"config": cfg} if cfg is not None else {})}
        for name, (provider, cfg) in zip(names, roles, strict=False)
    ]
    return _group("composite_custom", bundle=items)


class TestCompositeDefaultNamespace:
    def test_a_fixed_provider_has_its_kind_scope(self) -> None:
        assert (
            composite_default_namespace(_group())
            == "kind/composite_name_email/default/10000/default"
        )

    def test_no_provider_has_no_default(self) -> None:
        assert composite_default_namespace({"name": "a", "strategy": "faker"}) is None

    def test_pool_overrides_the_handler_ignores_do_not_move_the_scope(self) -> None:
        plain = composite_default_namespace(_group())
        assert composite_default_namespace(_group(pool_size=50, locale="en_GB")) == plain

    @pytest.mark.parametrize("provider", ["composite_name_email", "composite_person"])
    def test_a_written_default_is_the_omitted_scope(self, provider: str) -> None:
        plain = composite_default_namespace(_group(provider))
        assert plain == f"kind/{provider}/default/10000/default"
        for written in (
            {"email_format": COMPOSITE_EMAIL_FORMAT_DEFAULT},
            {"domain_pool": list(COMPOSITE_DOMAIN_POOL_DEFAULT)},
            {"domain_pool": COMPOSITE_DOMAIN_POOL_DEFAULT},
            {"domain_pool": None},
        ):
            assert composite_default_namespace(_group(provider, **written)) == plain
        assert (
            composite_default_namespace(_group(provider, email_format="{last}@{domain}")) != plain
        )

    def test_a_setting_the_draw_reads_moves_the_scope(self) -> None:
        plain = composite_default_namespace(_group())
        assert composite_default_namespace(_group(domain_pool=["a.test"])) != plain
        assert composite_default_namespace(_group("composite_person")) != plain

    def test_a_custom_bundle_is_its_ordered_roles_without_column_names(self) -> None:
        roles = (("person_first_name", None), ("person_last_name", {"x": 1}))
        one = composite_default_namespace(_bundle(*roles, names=("a", "b")))
        two = composite_default_namespace(_bundle(*roles, names=("zip", "city")))
        assert one == two
        assert one is not None and one.startswith("kind/composite_custom/default/10000/")
        assert "zip" not in one and "city" not in one

    def test_a_changed_role_provider_config_or_order_moves_the_scope(self) -> None:
        base = (("person_first_name", None), ("person_last_name", None))
        scope = composite_default_namespace(_bundle(*base))
        other_provider = (("person_first_name", None), ("person_email", None))
        other_config = (("person_first_name", None), ("person_last_name", {"x": 1}))
        swapped = (base[1], base[0])
        for roles in (other_provider, other_config, swapped):
            assert composite_default_namespace(_bundle(*roles)) != scope

    def test_a_malformed_bundle_projects_without_its_value(self) -> None:
        canary = "Zq-secret-canary-91"
        scope = composite_default_namespace(_group("composite_custom", bundle=[canary, 7]))
        assert scope is not None and canary not in scope
        assert composite_default_namespace(_group("composite_custom", bundle=canary)) is not None

    def test_an_unencodable_config_projects_without_its_value(self) -> None:
        scope = composite_default_namespace(_group(domain_pool={object()}))
        assert scope is not None and "object" not in scope
