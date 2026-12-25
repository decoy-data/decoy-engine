"""National identifier check-digit schemes, registered by ``checksums``.

Pattern: validation by python-stdnum (LGPL); check digits by modulus 11 (NHS),
Luhn (SIN), Verhoeff (Aadhaar), weighted modulus 11 (TFN), ISO 7064 mod 11,10
(IdNr) and each scheme's own python-stdnum calculator.

Schemes (validated through the named python-stdnum module):

gb_nhs             UK NHS number. stdnum.gb.nhs. Body 9 digits; check by
                   modulus 11 (weights 10..2), hand-rolled because stdnum
                   only validates. A body whose remainder gives 10 has no
                   valid check digit and raises ValueError.
ca_sin             Canadian SIN. stdnum.ca.sin. Body 8 digits; Luhn.
in_aadhaar         Indian Aadhaar. stdnum.in_.aadhaar. Body 11 digits; Verhoeff.
au_tfn             Australian TFN, 9-digit form. stdnum.au.tfn. Body 8 digits;
                   weights 1,4,3,7,5,8,6,9,10 with the sum modulo 11 equal to 0,
                   hand-rolled; a body with no valid digit raises ValueError.
de_idnr            German Steuer-IdNr. stdnum.de.idnr. Body 10 digits;
                   ISO 7064 mod 11,10.
fr_nir             French NIR. stdnum.fr.nir. Body 13 characters (Corsica 2A or
                   2B allowed); returns 2 digits.
es_dni             Spanish DNI. stdnum.es.dni. Body 8 digits; returns a letter.
es_nie             Spanish NIE. stdnum.es.nie. Body X, Y or Z plus 7 digits;
                   returns a letter.
it_codice_fiscale  Italian codice fiscale, 16-character personal form.
                   stdnum.it.codicefiscale. Body 15 characters; returns a letter.

For the national schemes, ``calc_check_digit`` checks the body shape first
(stdnum's calculators assume a well-formed body), and a computed check digit
does not promise ``validate`` passes when the scheme has other format rules
(Aadhaar's leading digit and palindrome rule, IdNr's repeated-digit rule,
SIN's leading digit, the codice fiscale birth date), as with ``npi``.

``validate`` normalises through stdnum's ``compact``, so it accepts spaces,
full-width digits and a trailing newline; it returns False when a calculator
faults. The scheme names are experimental (compatibility contract 3.6), and FPE
checksum mode refuses them: they include bodies with no valid check digit and
letter check characters, which the FF1 path does not handle.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from types import ModuleType

import stdnum.au.tfn as _au_tfn
import stdnum.ca.sin as _ca_sin
import stdnum.de.idnr as _de_idnr
import stdnum.es.dni as _es_dni
import stdnum.es.nie as _es_nie
import stdnum.fr.nir as _fr_nir
import stdnum.gb.nhs as _gb_nhs
import stdnum.in_.aadhaar as _in_aadhaar
import stdnum.it.codicefiscale as _it_cf
import stdnum.luhn as _luhn
import stdnum.verhoeff as _verhoeff
from stdnum.iso7064 import mod_11_10 as _mod_11_10

_CF_ODD = "[0-9LMNPQRSTUV]"  # codice fiscale digit positions (omocodia letters allowed)

# Body shape per scheme, checked before any calculator runs: stdnum's
# calculators raise IndexError or KeyError, or return a digit, on a bad body.
_NATIONAL_BODY: dict[str, tuple[re.Pattern[str], str]] = {
    "gb_nhs": (re.compile(r"[0-9]{9}"), "9 digits"),
    "ca_sin": (re.compile(r"[0-9]{8}"), "8 digits"),
    "in_aadhaar": (re.compile(r"[0-9]{11}"), "11 digits"),
    "au_tfn": (re.compile(r"[0-9]{8}"), "8 digits"),
    "de_idnr": (re.compile(r"[0-9]{10}"), "10 digits"),
    "fr_nir": (
        re.compile(r"[0-9]{5}(?:[0-9]{2}|2[AB])[0-9]{6}"),
        "5 digits, a department (2 digits, 2A or 2B), then 6 digits",
    ),
    "es_dni": (re.compile(r"[0-9]{8}"), "8 digits"),
    "es_nie": (re.compile(r"[XYZ][0-9]{7}"), "X, Y or Z then 7 digits"),
    "it_codice_fiscale": (
        re.compile(rf"[A-Z]{{6}}{_CF_ODD}{{2}}[ABCDEHLMPRST]{_CF_ODD}{{2}}[A-Z]{_CF_ODD}{{3}}"),
        "the 15-character codice fiscale pattern",
    ),
}


def _nhs_digit(body: str) -> str | None:
    """NHS modulus 11: weights 10..2; 11 maps to 0 and 10 has no valid digit."""
    check = 11 - sum(w * int(d) for w, d in zip(range(10, 1, -1), body, strict=True)) % 11
    if check == 10:
        return None
    return "0" if check == 11 else str(check)


def _tfn_digit(body: str) -> str | None:
    """TFN: the last weight is 10, which is -1 modulo 11, so the digit equals the body sum."""
    check = sum(w * int(d) for w, d in zip((1, 4, 3, 7, 5, 8, 6, 9), body, strict=True)) % 11
    if check == 10:
        return None
    return str(check)


def _national_calc(scheme: str, calc: Callable[[str], str | None]) -> Callable[[str], str]:
    pattern, shape = _NATIONAL_BODY[scheme]

    def _calc(body: str) -> str:
        # Messages name the scheme and shape only: a body is part of an identifier.
        message = f"{scheme} check-digit body must be {shape}"
        if not isinstance(body, str) or not pattern.fullmatch(body):
            raise ValueError(message) from None
        failed = False
        try:
            check = calc(body)
        except (KeyError, IndexError, ValueError):
            # Unreachable after the shape check, so this is a calculator fault, not bad
            # input; stdnum messages carry the body, so it is raised after the block, unchained.
            failed = True
        if failed:
            raise ValueError(f"{scheme} check-digit calculation failed") from None
        if check is None:
            raise ValueError(f"{scheme} body has no valid check digit")
        return check

    return _calc


def _national_validate(module: ModuleType, length: int | None = None) -> Callable[[str], bool]:
    def _validate(value: str) -> bool:
        try:
            if not module.is_valid(value):
                return False
            return length is None or len(module.compact(value)) == length
        # stdnum raises on some inputs (fr_nir: an embedded newline) with the value
        # in the message, so a fault is "not valid" and the message goes nowhere.
        except (
            ArithmeticError,
            AssertionError,
            AttributeError,
            LookupError,
            RuntimeError,
            TypeError,
            ValueError,
        ):
            return False

    return _validate


NATIONAL_VALIDATORS: dict[str, Callable[[str], bool]] = {
    "gb_nhs": _national_validate(_gb_nhs),
    "ca_sin": _national_validate(_ca_sin),
    "in_aadhaar": _national_validate(_in_aadhaar),
    "au_tfn": _national_validate(_au_tfn, length=9),
    "de_idnr": _national_validate(_de_idnr),
    "fr_nir": _national_validate(_fr_nir),
    "es_dni": _national_validate(_es_dni),
    "es_nie": _national_validate(_es_nie),
    "it_codice_fiscale": _national_validate(_it_cf, length=16),
}

NATIONAL_CALCULATORS: dict[str, Callable[[str], str]] = {
    "gb_nhs": _national_calc("gb_nhs", _nhs_digit),
    "ca_sin": _national_calc("ca_sin", _luhn.calc_check_digit),
    "in_aadhaar": _national_calc("in_aadhaar", _verhoeff.calc_check_digit),
    "au_tfn": _national_calc("au_tfn", _tfn_digit),
    "de_idnr": _national_calc("de_idnr", _mod_11_10.calc_check_digit),
    "fr_nir": _national_calc("fr_nir", _fr_nir.calc_check_digits),
    "es_dni": _national_calc("es_dni", _es_dni.calc_check_digit),
    "es_nie": _national_calc("es_nie", _es_nie.calc_check_digit),
    "it_codice_fiscale": _national_calc("it_codice_fiscale", _it_cf.calc_check_digit),
}
