"""F31 AE1a2: ``SafeName`` and ``SafePath`` mint only for a listed calling function.

A listed function is named by ``module:qualname`` in ``MINT_CALLERS`` (or registered once by the
CLI). The check compares the live calling frame's code object with the code object the key
resolves to, so a same-named nested function, a method, a reloaded module or a copy in another
module is refused. Failing seeds are built at run time so no literal can match them.
"""

from __future__ import annotations

import importlib
import logging
import pickle
import subprocess
import sys
import textwrap
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from decoy_engine import _safe_text
from decoy_engine._safe_text import (
    WITHHELD,
    SafeName,
    SafePath,
    SafeText,
    _mint,
    register_mint_callers,
)

# The engine's own list is empty until a slice adds a reviewed function. Growing it needs a
# recorded owner exception (recurring defect 11); this pin may only go down.
_MINT_CALLERS_PIN = 0

_FIXTURE_MODULE = "decoy_engine.fixture_mint"
_FIXTURE_SRC = textwrap.dedent(
    """
    from decoy_engine._safe_text import SafeName, SafePath, SafeText


    def shown(name):
        return SafeName.identifier(name)


    def shown_path(path):
        return SafePath.local_display(path)


    def unlisted(name):
        return SafeName.identifier(name)


    def unlisted_path(path):
        return SafePath.local_display(path)


    def outer(name):
        def inner():
            return SafeName.identifier(name)
        return inner()


    def templated(name, path):
        return SafeText.literal_template(
            "{n} at {p} and {x}", names={"n": name, "x": name}, paths={"p": path}
        )


    class Reporter:
        def shown(self, name):
            return SafeName.identifier(name)

        def method(self, name):
            return SafeName.identifier(name)

        @staticmethod
        def static(name):
            return SafeName.identifier(name)

        @classmethod
        def klass(cls, name):
            return SafeName.identifier(name)
    """
)


def _canary() -> str:
    return "".join(["CANARY", "-", "4417"])


def _load(module: str = _FIXTURE_MODULE, source: str = _FIXTURE_SRC) -> dict[str, Any]:
    namespace: dict[str, Any] = {"__name__": module}
    exec(compile(source, f"<{module}>", "exec"), namespace)  # noqa: S102
    return namespace


@pytest.fixture
def listed(monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, Any]]:
    keys = {
        "shown",
        "shown_path",
        "templated",
        "outer",
        "Reporter.method",
        "Reporter.static",
        "Reporter.klass",
    }
    monkeypatch.setattr(_mint, "MINT_CALLERS", frozenset(f"{_FIXTURE_MODULE}:{k}" for k in keys))
    return _load()


@pytest.fixture
def production() -> Iterator[None]:
    previous = _safe_text._set_strict(False)
    yield
    _safe_text._set_strict(previous)


@pytest.fixture(autouse=True)
def _fresh_registry() -> Iterator[None]:
    _mint._reset_mint_registry_for_tests()
    yield
    _mint._reset_mint_registry_for_tests()


# C: a listed function mints, in every function shape that can be listed.
def test_a_listed_function_mints_a_name_and_a_path(listed: dict[str, Any]) -> None:
    name = listed["shown"]("orders")
    path = listed["shown_path"]("data/orders.csv")
    assert isinstance(name, SafeName) and str(name) == "orders"
    assert isinstance(path, SafePath) and str(path) == "data/orders.csv"


def test_a_listed_method_static_method_and_class_method_mint(listed: dict[str, Any]) -> None:
    reporter = listed["Reporter"]
    assert str(reporter().method("orders")) == "orders"
    assert str(reporter.static("orders")) == "orders"
    assert str(reporter.klass("orders")) == "orders"


def test_a_name_mint_never_prints_the_refused_value(listed: dict[str, Any]) -> None:
    canary = _canary()
    with pytest.raises(TypeError) as err:
        listed["unlisted"](canary)
    assert canary not in str(err.value)
    assert "fixture_mint" in str(err.value)  # the call site as a code location
    assert err.value.__context__ is None


def test_an_unlisted_function_is_withheld_in_production(
    listed: dict[str, Any], production: None, caplog: pytest.LogCaptureFixture
) -> None:
    canary = _canary()
    with caplog.at_level(logging.WARNING, logger="decoy_engine._safe_text"):
        assert listed["unlisted"](canary) is WITHHELD
    assert canary not in caplog.text


def test_an_unlisted_function_cannot_mint_a_path(listed: dict[str, Any]) -> None:
    canary = _canary()
    with pytest.raises(TypeError) as err:
        listed["unlisted_path"](f"data/{canary}.csv")
    assert canary not in str(err.value)


# A21: the key names one code object, not a function name.
def test_a_nested_function_of_a_listed_function_is_refused(listed: dict[str, Any]) -> None:
    with pytest.raises(TypeError):
        listed["outer"]("orders")


def test_an_unlisted_method_with_a_listed_function_name_is_refused(listed: dict[str, Any]) -> None:
    with pytest.raises(TypeError):
        listed["Reporter"]().shown("orders")


def test_the_same_function_in_another_module_is_refused(
    listed: dict[str, Any],
) -> None:
    other = _load("decoy_engine.other_fixture")
    with pytest.raises(TypeError):
        other["shown"]("orders")


def test_a_locals_key_resolves_to_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        _mint, "MINT_CALLERS", frozenset({f"{_FIXTURE_MODULE}:outer.<locals>.inner"})
    )
    with pytest.raises(TypeError):
        _load()["outer"]("orders")


# C (HIGH-1): the check never imports, so a broken module cannot stop another key.
def test_a_key_for_a_module_that_cannot_import_does_not_block_other_keys(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        _mint,
        "MINT_CALLERS",
        frozenset({"decoy_engine.never_imports:f", f"{_FIXTURE_MODULE}:shown"}),
    )
    assert str(_load()["shown"]("orders")) == "orders"
    assert "decoy_engine.never_imports" not in sys.modules


def test_a_function_saved_before_a_reload_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "mint_reload_fixture.py").write_text(_FIXTURE_SRC, encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setattr(_mint, "MINT_CALLERS", frozenset({"mint_reload_fixture:shown"}))
    module = importlib.import_module("mint_reload_fixture")
    try:
        saved = module.shown
        assert str(saved("orders")) == "orders"
        importlib.reload(module)
        with pytest.raises(TypeError):
            saved("orders")
        assert str(module.shown("orders")) == "orders"
    finally:
        sys.modules.pop("mint_reload_fixture", None)


# The name rule: SafeName adds an exact-str check on top of approve_name.
@pytest.mark.parametrize(
    "value",
    ["a/b", "a\\b", "x=y", "x;y", "user@host", "s3://b/k", "", "a" * 129, "tab\there", "nl\n"],
)
def test_a_value_shaped_like_a_path_or_secret_is_not_a_name(
    listed: dict[str, Any], value: str
) -> None:
    with pytest.raises(TypeError):
        listed["shown"](value)


@pytest.mark.parametrize("value", ["orders", "my table", "ordenes_año", "a" * 128])
def test_an_ordinary_name_prints(listed: dict[str, Any], value: str) -> None:
    assert str(listed["shown"](value)) == value


def test_a_str_subclass_and_a_non_str_are_withheld_without_running_their_code(
    listed: dict[str, Any],
) -> None:
    class Lying(str):
        def isprintable(self) -> bool:
            raise RuntimeError("subclass method ran")

    for value in (Lying("orders"), 12, None, b"orders"):
        with pytest.raises(TypeError):
            listed["shown"](value)


# L20: a template prints a minted slot and withholds an untyped one.
def test_a_template_prints_minted_slots_and_withholds_a_plain_str(
    listed: dict[str, Any], production: None
) -> None:
    name = listed["shown"]("orders")
    path = listed["shown_path"]("data/x.csv")
    made = listed["templated"](name, path)
    assert str(made) == "orders at data/x.csv and orders"
    plain = listed["templated"]("orders", "data/x.csv")
    assert str(plain) == "<withheld> at <withheld> and <withheld>"


def test_a_template_slot_with_the_wrong_minted_type_is_withheld(
    listed: dict[str, Any], production: None
) -> None:
    name = listed["shown"]("orders")
    path = listed["shown_path"]("data/x.csv")
    assert str(listed["templated"](path, name)) == "<withheld> at <withheld> and <withheld>"


def test_a_slot_named_in_both_mappings_is_withheld(
    listed: dict[str, Any], production: None
) -> None:
    name = listed["shown"]("orders")
    path = listed["shown_path"]("data/x.csv")
    made = SafeText.literal_template("at {n} done", names={"n": name}, paths={"n": path})
    assert str(made) == "at <withheld> done"


def test_a_template_slot_raises_under_strict(listed: dict[str, Any]) -> None:
    with pytest.raises(TypeError):
        listed["templated"]("orders", "data/x.csv")


def test_a_template_with_a_slot_conversion_or_attribute_is_withheld(production: None) -> None:
    for fmt in ("{n!r}", "{n:>10}", "{n.attr}", "{n[0]}", "{}"):
        assert SafeText.literal_template(fmt, names={"n": None}) is WITHHELD


# The minted types are values: immutable, silent in a repr, equal only to their own type.
def test_a_minted_value_is_immutable_and_silent_in_a_repr(listed: dict[str, Any]) -> None:
    name = listed["shown"]("orders")
    assert repr(name) == "SafeName(<text>)"
    with pytest.raises(AttributeError):
        name._text = "other"
    with pytest.raises(AttributeError):
        del name._text
    assert listed["shown_path"]("x.csv").__repr__() == "SafePath(<text>)"


def test_a_name_is_equal_only_to_a_name_with_the_same_text(listed: dict[str, Any]) -> None:
    name = listed["shown"]("orders")
    assert name == listed["shown"]("orders")
    assert hash(name) == hash("orders")
    assert name != listed["shown_path"]("orders")
    assert name != SafeText.const("orders")
    assert name.__eq__("orders") is NotImplemented


def test_a_direct_construction_is_refused(production: None) -> None:
    assert SafeName("orders") is WITHHELD
    assert SafePath("x.csv") is WITHHELD


def test_a_minted_value_round_trips_through_pickle(listed: dict[str, Any]) -> None:
    for made in (listed["shown"]("orders"), listed["shown_path"]("x.csv"), SafeText.const("fixed")):
        again = pickle.loads(pickle.dumps(made))  # noqa: S301
        assert type(again) is type(made) and again == made


# A18: registration. In-process for the rules, a subprocess for the real registrar module.
_KEY = f"decoy.cli.fixture:{'shown'}"


def test_registration_outside_the_registrar_is_refused() -> None:
    with pytest.raises(ValueError, match="registrar"):
        register_mint_callers({_KEY})


@pytest.fixture
def as_registrar(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_mint, "_CLI_REGISTRAR", __name__)


@pytest.mark.parametrize(
    "key",
    [
        "decoyx.y:f",
        "decoy:f",
        "decoy.cli.mod",
        "decoy.cli.mod:",
        "decoy.cli.mod:a b",
        "decoy.cli.mod:f()",
        "other.mod:f",
        "decoy.cli.mod:f\n",
        "decoy_engine:f",
        "",
    ],
)
def test_a_malformed_key_is_refused(as_registrar: None, key: str) -> None:
    with pytest.raises(ValueError, match="key"):
        register_mint_callers({key})
    assert _mint.registered_keys() == frozenset()


def test_a_bare_string_is_not_a_key_list(as_registrar: None) -> None:
    with pytest.raises(ValueError, match="key"):
        register_mint_callers(_KEY)


def test_the_first_registration_latches_the_set(as_registrar: None) -> None:
    register_mint_callers({_KEY, "decoy_engine.x.y:Klass.method"})
    register_mint_callers({"decoy_engine.x.y:Klass.method", _KEY})  # the same set: no-op
    with pytest.raises(ValueError, match="latched"):
        register_mint_callers({_KEY})
    with pytest.raises(ValueError, match="latched"):
        register_mint_callers({_KEY, "decoy.cli.other:g"})
    assert _mint.registered_keys() == {_KEY, "decoy_engine.x.y:Klass.method"}


def test_a_registered_key_mints_like_a_static_one(as_registrar: None) -> None:
    register_mint_callers({f"{_FIXTURE_MODULE.replace('decoy_engine', 'decoy.cli')}:shown"})
    namespace = _load("decoy.cli.fixture_mint")
    assert str(namespace["shown"]("orders")) == "orders"
    with pytest.raises(TypeError):
        namespace["unlisted"]("orders")


def test_the_engine_list_does_not_grow() -> None:
    assert len(_mint.MINT_CALLERS) <= _MINT_CALLERS_PIN


_REGISTRAR_SRC = textwrap.dedent(
    """
    from decoy_engine._safe_text import SafeName, register_mint_callers

    KEYS = {"decoy.cli._mint_callers:shown"}
    register_mint_callers(KEYS)


    def shown(name):
        return SafeName.identifier(name)


    def register_again():
        register_mint_callers(KEYS)


    def register_other():
        register_mint_callers({"decoy.cli._mint_callers:other"})
    """
)

_DRIVER = textwrap.dedent(
    """
    import sys
    sys.path.insert(0, sys.argv[1])
    import decoy
    assert decoy.__file__.startswith(sys.argv[1]), decoy.__file__
    from decoy.cli import _mint_callers as reg
    from decoy_engine._safe_text import SafeName, register_mint_callers
    from decoy_engine._safe_text import WITHHELD

    out = reg.shown("orders")
    assert isinstance(out, SafeName) and str(out) == "orders", out
    reg.register_again()
    try:
        reg.register_other()
    except ValueError as exc:
        assert "latched" in str(exc)
    else:
        raise SystemExit("a different set was accepted")
    try:
        register_mint_callers({"decoy.cli._mint_callers:shown"})
    except ValueError as exc:
        assert "registrar" in str(exc)
    else:
        raise SystemExit("a call outside the registrar was accepted")
    assert SafeName.identifier("orders") is WITHHELD  # __main__ is not listed
    print("OK")
    """
)


def test_the_real_registrar_module_registers_once_in_a_fresh_process(tmp_path: Path) -> None:
    assert _mint._CLI_REGISTRAR == "decoy.cli._mint_callers"
    fake = tmp_path / "pkg" / "decoy" / "cli"
    fake.mkdir(parents=True)
    (fake.parent / "__init__.py").write_text("", encoding="utf-8")
    (fake / "__init__.py").write_text("", encoding="utf-8")
    (fake / "_mint_callers.py").write_text(_REGISTRAR_SRC, encoding="utf-8")
    driver = tmp_path / "driver.py"
    driver.write_text(_DRIVER, encoding="utf-8")
    done = subprocess.run(  # noqa: S603
        [sys.executable, str(driver), str(tmp_path / "pkg")],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        cwd=tmp_path,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "OK"
