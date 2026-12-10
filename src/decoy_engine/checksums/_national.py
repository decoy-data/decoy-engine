"""National identifier check-digit schemes for `decoy_engine.checksums`.

Split out of `checksums` to keep that module under the size ceiling. The standard behind each
scheme is named in the `checksums` module docstring. python-stdnum validates; the calculators
here check the body shape first because stdnum's calculators assume a well-formed body.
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

# One fullmatch body pattern per scheme, used by both validate and calculate, so a value one
# accepts the other accepts. Each cites the standard that fixes the shape. Leading-digit rules
# the standards also state (SIN, Aadhaar, IdNr) stay in stdnum's validator, because the ESDC and
# UIDAI worked examples start with a digit those rules refuse.
_NHS_BODY = re.compile(r"[0-9]{9}")  # NHS Data Dictionary, NHS Number: 9 digits then 1 check
_SIN_BODY = re.compile(r"[0-9]{8}")  # ESDC SIN: 9 digits, the last is the check
_AADHAAR_BODY = re.compile(r"[0-9]{11}")  # UIDAI: 12 digits, the last is the Verhoeff check
_TFN_BODY = re.compile(r"[0-9]{8}")  # ATO TFN verification: 9-digit form, 8 then check
_IDNR_BODY = re.compile(r"[0-9]{10}")  # BZSt IdNr: 11 digits, the last is the ISO 7064 check
# INSEE NIR: first digit 1 or 2 (sex), or 7 or 8 (temporary identification number); year,
# month, department (2 digits, or 2A/2B for Corsica), commune and order, then a 2-digit key.
_NIR_BODY = re.compile(r"[1278][0-9]{4}(?:[0-9]{2}|2[AB])[0-9]{6}")
_DNI_BODY = re.compile(r"[0-9]{8}")  # Orden INT/2058/2008: 8 digits then a letter
_NIE_BODY = re.compile(r"[XYZ][0-9]{7}")  # same order: X, Y or Z, 7 digits, a letter
# DM 23/12/1976 codice fiscale: 6 letters, 2 year digits, month letter, 2 day digits, a letter,
# 3 digits (omocodia may swap a digit for a letter L to V), then a check letter.
_CF_BODY = re.compile(rf"[A-Z]{{6}}{_CF_ODD}{{2}}[ABCDEHLMPRST]{_CF_ODD}{{2}}[A-Z]{_CF_ODD}{{3}}")

_NATIONAL_BODY: dict[str, tuple[re.Pattern[str], str]] = {
    "gb_nhs": (_NHS_BODY, "9 digits"),
    "ca_sin": (_SIN_BODY, "8 digits"),
    "in_aadhaar": (_AADHAAR_BODY, "11 digits"),
    "au_tfn": (_TFN_BODY, "8 digits"),
    "de_idnr": (_IDNR_BODY, "10 digits"),
    "fr_nir": (
        _NIR_BODY,
        "1, 2, 7 or 8, 4 digits, a department (2 digits, 2A or 2B), then 6 digits",
    ),
    "es_dni": (_DNI_BODY, "8 digits"),
    "es_nie": (_NIE_BODY, "X, Y or Z then 7 digits"),
    "it_codice_fiscale": (_CF_BODY, "the 15-character codice fiscale pattern"),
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


# Length of the check part of a full value, per scheme.
_CHECK_LEN = {
    "gb_nhs": 1,
    "ca_sin": 1,
    "in_aadhaar": 1,
    "au_tfn": 1,
    "de_idnr": 1,
    "fr_nir": 2,
    "es_dni": 1,
    "es_nie": 1,
    "it_codice_fiscale": 1,
}


def _consecutive_triple(digits: str) -> bool:
    return any(digits[i] == digits[i + 1] == digits[i + 2] for i in range(len(digits) - 2))


def _codice_day_ok(body: str) -> bool:
    """Day field after omocodia decoding: 01-31 (male) or 41-71 (female), then a real day."""
    omocodia = dict(zip("LMNPQRSTUV", "0123456789", strict=True))
    day = "".join(omocodia.get(body[i], body[i]) for i in (9, 10))
    if not day.isdigit():
        return False
    n = int(day)
    return 1 <= n <= 31 or 41 <= n <= 71


# Extra per-scheme rules the published standard states and stdnum does not enforce.
_EXTRA_RULES: dict[str, Callable[[str], bool]] = {
    # ELSTER IdNr spec 2.2: no digit three times in a row.
    "de_idnr": lambda compact: not _consecutive_triple(compact[:10]),
    "it_codice_fiscale": _codice_day_ok,
}


def _national_validate(
    scheme: str, module: ModuleType, length: int | None = None
) -> Callable[[str], bool]:
    """Validate through stdnum, but only after the compact value passes the body shape.

    stdnum's is_valid can raise with the value in the message (int() on a stray character), so
    anything that is not the exact shape is False before stdnum sees it."""
    is_valid: Callable[[str], bool] = module.is_valid
    compact: Callable[[str], str] = module.compact
    pattern = _NATIONAL_BODY[scheme][0]
    extra = _EXTRA_RULES.get(scheme)

    def _validate(value: str) -> bool:
        if not isinstance(value, str):
            return False
        try:
            squeezed = compact(value)
        except (ValueError, TypeError, AttributeError):
            return False
        if length is not None and len(squeezed) != length:
            return False
        if not pattern.fullmatch(squeezed[: len(squeezed) - _CHECK_LEN[scheme]]):
            return False
        if extra is not None and not extra(squeezed):
            return False
        try:
            return bool(is_valid(value))
        except (ValueError, KeyError, IndexError, TypeError):
            return False

    return _validate


NATIONAL_VALIDATORS: dict[str, Callable[[str], bool]] = {
    "gb_nhs": _national_validate("gb_nhs", _gb_nhs),
    "ca_sin": _national_validate("ca_sin", _ca_sin),
    "in_aadhaar": _national_validate("in_aadhaar", _in_aadhaar),
    "au_tfn": _national_validate("au_tfn", _au_tfn, length=9),
    "de_idnr": _national_validate("de_idnr", _de_idnr),
    "fr_nir": _national_validate("fr_nir", _fr_nir),
    "es_dni": _national_validate("es_dni", _es_dni),
    "es_nie": _national_validate("es_nie", _es_nie),
    "it_codice_fiscale": _national_validate("it_codice_fiscale", _it_cf, length=16),
}

NATIONAL_CHECK_DIGIT_FUNCS: dict[str, Callable[[str], str]] = {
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
