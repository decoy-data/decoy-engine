"""The compiled IBAN detector reads the same spans as the Python one."""

from __future__ import annotations

import itertools
import re
import string
import sys
import types

import pyarrow as pa
import pytest
from stdnum import iban, numdb

from decoy_engine.execution.native._kernels_scalar import splice_text_redact
from decoy_engine.execution.native._text_redact_kernel import (
    CATALOG_VERSION,
    SUPPORTED_IDS,
    load_text_redact_kernel,
)
from tests.native._c6c_ii_support import NEEDS_TR_KERNEL, oracle_text_redact, python_raw_candidates


def _registry() -> dict[str, str]:
    countries = ("".join(pair) for pair in itertools.product(string.ascii_uppercase, repeat=2))
    found = {cc: numdb.get("iban").info(cc)[0][1].get("bban") for cc in countries}
    return {cc: bban for cc, bban in found.items() if bban}


def _number(country: str, structure: str) -> str:
    alphabet = {"n": "1234567890", "a": "ABCDEFGHIJ", "c": "A1B2C3D4E5"}
    parts = re.findall(r"([0-9]+)!([nac])", structure)
    bban = "".join((alphabet[kind] * 40)[: int(count)] for count, kind in parts)
    return country + iban.calc_check_digits(country + "00" + bban) + bban


def _cells() -> list[str]:
    gaps = ["", " ", "  ", "\t", "\n", "\r\n", "\x0b", " " * 30, " " * 31, "-"]
    before = ["", "IBAN ", "iban", "7", "x_"]
    after = ["", " Rent", "eur", "EUR", "1", " 1234 5678", "\n"]
    cells = []
    for index, (country, structure) in enumerate(sorted(_registry().items())):
        number = _number(country, structure)
        for step, gap in enumerate(gaps):
            grouped = gap.join(number[i : i + 4] for i in range(0, len(number), 4))
            grouped = grouped.lower() if (index + step) % 3 == 0 else grouped
            pre, post = before[(index + step) % 5], after[(index * 3 + step) % 7]
            cells.append(f"{pre}{grouped}{post}")
        cells.append(number + number.lower())
        cells.append(f"{number} {number[:-1]} 212-555-0199 {number}@x.io")
    overlapping = "lu37" + "0" * 14 + "de36" + "0" * 18
    cells += [overlapping, "lu24" + "0" * 14 + overlapping, overlapping.replace("de36", "de37")]
    zeros = "de36" + "0" * 18
    cells += [gap.join(zeros) for gap in gaps] + ["de3\n6" + "0" * 18, "d\ne36" + "0" * 18]
    cells += [zeros + number.lower(), "a b 1 2 " * 40]
    cells += ["DE6437040044053201 y", "DE86ABCD00440532013000", "DE89" * 40, "de89 " * 40]
    return cells


@NEEDS_TR_KERNEL
def test_the_compiled_structures_are_the_registry_of_stdnum() -> None:
    from decoy_engine_native import _kernel as compiled

    assert dict(compiled.text_redact_iban_structures()) == _registry(), (
        "the IBAN registry of the installed python-stdnum differs from STRUCTURES in "
        "decoy-engine-native/src/text_redact/iban.rs. After a python-stdnum update: copy the "
        "changed country rows into STRUCTURES, raise CATALOG_VERSION in catalog.rs and "
        "_text_redact_kernel.py (and _EXPECTED_CATALOG_VERSION in the c6c_ii test), then rebuild "
        "the companion."
    )


@NEEDS_TR_KERNEL
def test_the_compiled_detector_reads_the_python_spans() -> None:
    kernel = load_text_redact_kernel()
    assert kernel is not None
    cells = _cells()
    got = kernel.text_redact_candidates(cells, ["iban"], CATALOG_VERSION)
    for cell, candidates in zip(cells, got, strict=True):
        assert candidates is not None, repr(cell)
        assert [(s, e) for _, s, e in candidates] == python_raw_candidates(cell, "iban"), repr(cell)


@NEEDS_TR_KERNEL
def test_the_compiled_splice_equals_the_python_one() -> None:
    cells = _cells()
    got = splice_text_redact(pa.array(cells), detectors=None, token="T", label_token=True)[0]
    assert got.to_pylist() == oracle_text_redact(cells, detectors=None, token="T", label_token=True)


def test_a_companion_with_the_older_catalog_runs_the_python_route(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def old_rule(*args: object) -> None:
        pytest.fail("a companion of catalog 2 must not detect")

    package = types.ModuleType("decoy_engine_native")
    package._kernel = types.SimpleNamespace(  # type: ignore[attr-defined]
        abi_version=lambda: "decoy-native-abi-5",
        text_redact_catalog_version=lambda: 2,
        text_redact_supported_ids=lambda: list(SUPPORTED_IDS),
        text_redact_candidates=old_rule,
    )
    monkeypatch.setitem(sys.modules, "decoy_engine_native", package)
    assert load_text_redact_kernel() is None
