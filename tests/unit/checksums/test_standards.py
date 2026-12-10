"""National check-digit schemes against reference code written from the published standards.

`test_international.py` uses python-stdnum as the oracle. This file does not: each scheme here has
a small independent implementation of the published algorithm, checked on the standard's own
example value where one exists, then compared with `checksums` over random bodies.

Sources (see also the `checksums` module docstring):
- gb_nhs: NHS Data Dictionary, "NHS Number" (modulus 11, weights 10 to 2); example 401 023 2137.
- au_tfn: ATO, "TFN verification" (weights 1,4,3,7,5,8,6,9,10, sum divisible by 11); 123 456 782.
- ca_sin: ESDC, SIN validation (Luhn, ISO/IEC 7812-1 Annex B); example 046 454 286.
- in_aadhaar: UIDAI (Verhoeff, 1969); Verhoeff's own example 236 gives check digit 3.
- de_idnr: BZSt IdNr check digit (ISO 7064 MOD 11,10); ISO 7064 example 0794 gives check digit 5.
- fr_nir: INSEE, key = 97 - (number mod 97), with 2A and 2B read as 19 and 18.
- es_dni, es_nie: Orden INT/2058/2008 letter table, index = number mod 23; NIE X, Y, Z as 0, 1, 2.
- it_codice_fiscale: DM 23/12/1976 odd and even position tables, check letter = sum mod 26.
"""

from __future__ import annotations

import random
import string

import pytest

import decoy_engine.checksums as checksums


def _nhs(body: str) -> str | None:
    total = sum(w * int(d) for w, d in zip(range(10, 1, -1), body, strict=True))
    check = 11 - total % 11
    return None if check == 10 else str(check % 11)


def _tfn(body: str) -> str | None:
    weights = (1, 4, 3, 7, 5, 8, 6, 9)
    total = sum(w * int(d) for w, d in zip(weights, body, strict=True))
    return next((str(c) for c in range(10) if (total + 10 * c) % 11 == 0), None)


def _luhn(body: str) -> str:
    total = 0
    for i, ch in enumerate(reversed(body)):
        n = int(ch)
        if i % 2 == 0:
            n = n * 2 - 9 if n > 4 else n * 2
        total += n
    return str((10 - total % 10) % 10)


_D = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
    (1, 2, 3, 4, 0, 6, 7, 8, 9, 5),
    (2, 3, 4, 0, 1, 7, 8, 9, 5, 6),
    (3, 4, 0, 1, 2, 8, 9, 5, 6, 7),
    (4, 0, 1, 2, 3, 9, 5, 6, 7, 8),
    (5, 9, 8, 7, 6, 0, 4, 3, 2, 1),
    (6, 5, 9, 8, 7, 1, 0, 4, 3, 2),
    (7, 6, 5, 9, 8, 2, 1, 0, 4, 3),
    (8, 7, 6, 5, 9, 3, 2, 1, 0, 4),
    (9, 8, 7, 6, 5, 4, 3, 2, 1, 0),
)
_P = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
    (1, 5, 7, 6, 2, 8, 3, 0, 9, 4),
    (5, 8, 0, 3, 7, 9, 6, 1, 4, 2),
    (8, 9, 1, 6, 0, 4, 3, 5, 2, 7),
    (9, 4, 5, 3, 1, 2, 6, 8, 7, 0),
    (4, 2, 8, 6, 5, 7, 3, 9, 0, 1),
    (2, 7, 9, 3, 8, 0, 6, 4, 1, 5),
    (7, 0, 4, 6, 9, 1, 3, 2, 5, 8),
)
_INV = (0, 4, 3, 2, 1, 5, 6, 7, 8, 9)


def _verhoeff(body: str) -> str:
    c = 0
    for i, ch in enumerate(reversed(body)):
        c = _D[c][_P[(i + 1) % 8][int(ch)]]
    return str(_INV[c])


def _mod_11_10(body: str) -> str:
    product = 10
    for ch in body:
        total = (int(ch) + product) % 10 or 10
        product = total * 2 % 11
    return str((11 - product) % 10)


def _nir(body: str) -> str:
    number = int(body.replace("2A", "19").replace("2B", "18"))
    return f"{97 - number % 97:02d}"


_DNI_LETTERS = "TRWAGMYFPDXBNJZSQVHLCKE"


def _dni(body: str) -> str:
    return _DNI_LETTERS[int(body) % 23]


def _nie(body: str) -> str:
    return _dni(str("XYZ".index(body[0])) + body[1:])


_ODD_DIGITS = [1, 0, 5, 7, 9, 13, 15, 17, 19, 21]
_CF_ODD = dict(
    zip(
        "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ",
        [*_ODD_DIGITS, *_ODD_DIGITS, 2, 4, 18, 20, 11, 3, 6, 8, 12, 14, 16, 10, 22, 25, 24, 23],
        strict=True,
    )
)


def _cf(body: str) -> str:
    total = 0
    for i, ch in enumerate(body):
        if i % 2 == 0:
            total += _CF_ODD[ch]
        else:
            total += int(ch) if ch.isdigit() else ord(ch) - 65
    return chr(65 + total % 26)


_REFERENCE = {
    "gb_nhs": _nhs,
    "au_tfn": _tfn,
    "ca_sin": _luhn,
    "in_aadhaar": _verhoeff,
    "de_idnr": _mod_11_10,
    "fr_nir": _nir,
    "es_dni": _dni,
    "es_nie": _nie,
    "it_codice_fiscale": _cf,
}

# (body, check) pairs taken from the standard or its published worked example.
_STANDARD_EXAMPLES = {
    "gb_nhs": [("401023213", "7")],
    "au_tfn": [("12345678", "2")],
    "ca_sin": [("04645428", "6")],
    "in_aadhaar": [("236", "3")],
    "de_idnr": [("0794", "5"), ("6592997048", "9")],
    "es_dni": [("12345678", "Z")],
    "es_nie": [("X1234567", "L")],
    "it_codice_fiscale": [("RSSMRA85T10A562", "S")],
}


@pytest.mark.parametrize("scheme", sorted(_STANDARD_EXAMPLES))
def test_the_reference_matches_the_standards_own_examples(scheme: str) -> None:
    for body, check in _STANDARD_EXAMPLES[scheme]:
        assert _REFERENCE[scheme](body) == check, (scheme, body)


@pytest.mark.parametrize("scheme", ["gb_nhs", "au_tfn", "ca_sin", "es_dni", "es_nie"])
def test_the_scheme_reproduces_the_standards_own_examples(scheme: str) -> None:
    for body, check in _STANDARD_EXAMPLES[scheme]:
        assert checksums.calc_check_digit(scheme, body) == check
        # ESDC's example SIN starts with 0, a prefix real SINs never use, so validate rejects it.
        assert checksums.validate(scheme, body + check) is (scheme != "ca_sin")


def test_aadhaar_and_idnr_reproduce_the_standards_own_examples() -> None:
    # Verhoeff's 3-digit example and the ISO 7064 4-digit example are shorter than the identifier,
    # so the scheme calculators refuse them; the full-length IdNr example goes through.
    assert checksums.calc_check_digit("de_idnr", "6592997048") == "9"
    assert checksums.validate("de_idnr", "65929970489")
    assert checksums.validate("it_codice_fiscale", "RSSMRA85T10A562S")


def _body(scheme: str, rng: random.Random) -> str:
    digits = string.digits
    if scheme == "fr_nir":
        dept = rng.choice(["2A", "2B", f"{rng.randrange(1, 96):02d}"])
        return (
            rng.choice("12")
            + "".join(rng.choices(digits, k=4))
            + dept
            + "".join(rng.choices(digits, k=6))
        )
    if scheme == "es_nie":
        return rng.choice("XYZ") + "".join(rng.choices(digits, k=7))
    if scheme == "it_codice_fiscale":
        up = string.ascii_uppercase
        return (
            "".join(rng.choices(up, k=6))
            + "".join(rng.choices(digits, k=2))
            + rng.choice("ABCDEHLMPRST")
            + f"{rng.randrange(1, 29):02d}"
            + rng.choice(up)
            + "".join(rng.choices(digits, k=3))
        )
    length = {"gb_nhs": 9, "ca_sin": 8, "in_aadhaar": 11, "au_tfn": 8, "de_idnr": 10, "es_dni": 8}
    return "".join(rng.choices(digits, k=length[scheme]))


@pytest.mark.parametrize("scheme", sorted(_REFERENCE))
def test_scheme_agrees_with_the_reference_on_random_bodies(scheme: str) -> None:
    rng = random.Random(f"standards-{scheme}")
    for _ in range(500):
        body = _body(scheme, rng)
        expected = _REFERENCE[scheme](body)
        if expected is None:
            with pytest.raises(ValueError, match="no valid check digit"):
                checksums.calc_check_digit(scheme, body)
        else:
            assert checksums.calc_check_digit(scheme, body) == expected, body
