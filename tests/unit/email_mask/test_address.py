"""T1, T2 and T3b: the cell rule, the classifier and the free-mail list."""

from __future__ import annotations

import hashlib
import re

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from decoy_engine.execution._strategies._email_mask import _address as address
from decoy_engine.execution._strategies._email_mask._freemail import FREEMAIL_DOMAINS

TOKEN = "0123456789abcdef0123"
BAD = "unknown.invalid"
CORP, EDU, GOV = "corporate.example", "edu.example", "gov.example"

# (source cell, domain written under `domain`, domain written under `domain_class`)
TABLE = [
    ("alice@acme.com", "acme.com", CORP),
    ("Bob@GMail.COM", "gmail.com", "gmail.com"),
    ("a@b@acme.com", "acme.com", CORP),
    ('"j d"@acme.com', "acme.com", CORP),
    (" a@acme.com", "acme.com", CORP),
    ("\u00fc@acme.com", "acme.com", CORP),
    ("u@xn--bcher-kva.de", "xn--bcher-kva.de", CORP),
    ("u@b\u00fccher.de", BAD, BAD),
    ("u@acme\u200b.com", BAD, BAD),
    ("u@acme\u0301.com", BAD, BAD),
    ("x@cs.stanford.edu", "cs.stanford.edu", EDU),
    ("y@ox.ac.uk", "ox.ac.uk", EDU),
    ("z@agency.gov", "agency.gov", GOV),
    ("z@dwp.gov.uk", "dwp.gov.uk", GOV),
    ("z@army.mil", "army.mil", GOV),
    ("x@ac.me", "ac.me", CORP),
    ("x@edu.co", "edu.co", CORP),
    ("x@dept.gov.xx", "dept.gov.xx", GOV),
    ("x@shop.go.to", "shop.go.to", GOV),
    ("x@agency.gc.ca", "agency.gc.ca", CORP),
    ("jane@janedoe.name", "janedoe.name", CORP),
    ("bob@x.com.alice.jones", "x.com.alice.jones", CORP),
    ("x@1.example", "1.example", CORP),
    ("x@" + "a" * 63 + ".com", "a" * 63 + ".com", CORP),
    ("not-an-email", BAD, BAD),
    ("@acme.com", BAD, BAD),
    ("a@", BAD, BAD),
    ("", BAD, BAD),
    ("a@acme.com.", BAD, BAD),
    ("a@acme.com ", BAD, BAD),
    ("a@acme.com\t", BAD, BAD),
    ("a@ac me.com", BAD, BAD),
    ("a@acme.com\n", BAD, BAD),
    ("a@[192.0.2.1]", BAD, BAD),
    ("a@192.0.2.1", BAD, BAD),
    ("a@acme.12", BAD, BAD),
    ("a@acme", BAD, BAD),
    ("a@acme..com", BAD, BAD),
    ("a@.acme.com", BAD, BAD),
    ("a@" + "a" * 64 + ".com", BAD, BAD),
    ("a@-acme.com", BAD, BAD),
    ("a@acme-.com", BAD, BAD),
    ("a@acme.com (work)", BAD, BAD),
    ("a@acme_corp.com", BAD, BAD),
    ("a@gmail.co\u00b2", BAD, BAD),
    ("a@\u217dom.com", BAD, BAD),
    ("a@acme\u0663.com", BAD, BAD),
]


def _written(cell: str, keep: str) -> tuple[str, bool]:
    return address.masked_address(address.nfc_text(cell), keep, TOKEN)


@pytest.mark.parametrize(("cell", "kept", "classed"), TABLE, ids=repr)
def test_the_parse_table(cell: str, kept: str, classed: str) -> None:
    assert _written(cell, "domain") == (f"{TOKEN}@{kept}", kept == BAD)
    assert _written(cell, "domain_class") == (f"{TOKEN}@{classed}", classed == BAD)


@pytest.mark.parametrize("over", [0, 1])
def test_the_253_character_limit(over: int) -> None:
    domain = ".".join(["a" * 61] * 4) + ".c"
    domain = "b" * (253 - len(domain) - 1) + "." + domain
    assert len(domain) == 253
    domain = "b" * over + domain
    assert _written("x@" + domain, "domain")[1] is bool(over)


@pytest.mark.parametrize(
    ("domain", "klass"),
    [
        ("unimelb.edu.au", EDU),
        ("cs.stanford.edu", EDU),
        ("interieur.gouv.fr", GOV),
        ("mof.go.jp", GOV),
        ("sat.gob.mx", GOV),
        ("ird.govt.nz", GOV),
        ("x.mil.br", GOV),
        ("mail.ac.me", EDU),
        ("ac.com", CORP),
        ("go.com", CORP),
        ("gov.com", CORP),
        ("edu.example.com", CORP),
        ("mail.gmail.com", CORP),
        ("stadt.bund.de", CORP),
        ("trust.nhs.uk", CORP),
    ],
)
def test_the_classifier_is_a_pattern_rule(domain: str, klass: str) -> None:
    assert _written("x@" + domain, "domain_class")[0] == f"{TOKEN}@{klass}"


def test_the_token_input_folds_the_case_of_the_domain_only() -> None:
    assert address.token_input("Alice@ACME.Com") == "Alice@acme.com"
    assert address.token_input('"A@B"@Acme.com') == '"A@B"@acme.com'


@pytest.mark.parametrize("cell", ["NoDomain", "@Acme.com", "A@B\u00dcCHER.de", "A@Acme.com."])
def test_the_token_input_of_a_malformed_cell_is_the_whole_text(cell: str) -> None:
    assert address.token_input(cell) == cell


def test_nfc_runs_before_the_parse() -> None:
    kelvin = "\u212a"
    assert address.token_input(address.nfc_text(f"{kelvin}@{kelvin}orea.com")) == "K@korea.com"
    assert _written(f"x@{kelvin}orea.com", "domain") == (f"{TOKEN}@korea.com", False)
    assert address.nfc_text("u\u0308@acme.com") == "\u00fc@acme.com"


_DOMAINS = st.sampled_from(
    [
        ("acme.com", CORP),
        ("Acme.COM", CORP),
        ("gmail.com", "gmail.com"),
        ("cs.stanford.EDU", EDU),
        ("dwp.gov.uk", GOV),
        ("x.com.alice.jones", CORP),
        ("b\u00fccher.de", BAD),
        ("acme", BAD),
        ("192.0.2.1", BAD),
        ("acme.com ", BAD),
        ("", BAD),
    ]
)
# The "!" never occurs in a written domain, so a written local part would be visible.
_LOCALS = st.text(alphabet=st.characters(blacklist_categories=("Cs",)), max_size=12).map(
    lambda s: "!" + s
)


@settings(max_examples=300, deadline=None, derandomize=True)
@given(local=_LOCALS, pair=_DOMAINS, keep=st.sampled_from(["domain", "domain_class"]))
def test_the_output_has_one_shape_and_holds_no_local_part(
    local: str, pair: tuple[str, str], keep: str
) -> None:
    domain, classed = pair
    cell = f"{local}@{domain}"
    out, malformed = _written(cell, keep)
    written = out.rpartition("@")[2]
    assert re.fullmatch(r"[0-9a-f]{20}@[a-z0-9.-]+", out)
    assert malformed is (classed == BAD)
    if classed == BAD:
        assert written == BAD
    else:
        assert written == (domain.lower() if keep == "domain" else classed)
    if len(local) >= 8:
        assert address.nfc_text(local) not in out


# --- the committed free-mail list ---

FREEMAIL_DIGEST = "0982be7cfc7a0830fbe374d406013e1f2855535a6d5b24e2efe2142f84f54171"


def test_the_free_mail_list_is_pinned() -> None:
    digest = hashlib.sha256("\n".join(sorted(FREEMAIL_DOMAINS)).encode("ascii")).hexdigest()
    assert digest == FREEMAIL_DIGEST
    assert len(FREEMAIL_DOMAINS) == 45


def test_every_free_mail_entry_is_a_lower_case_domain_and_no_other_class() -> None:
    for domain in FREEMAIL_DOMAINS:
        assert domain.isascii() and domain == domain.lower(), domain
        assert _written("x@" + domain, "domain_class") == (f"{TOKEN}@{domain}", False)
        assert not {"gov", "gouv", "govt", "gob", "mil", "edu", "ac"} & set(domain.split("."))
