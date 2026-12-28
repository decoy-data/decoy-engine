"""The cell rule of `email_mask`: what of an address is read, and what is written.

Pattern: domain-preserving email masking (Delphix Email algorithm framework, "Preserve Value"
domain with a keyed name mask; SDV RDT `DomainBasedMapper`; ARX one-step generalisation for the
domain class; RFC 5321 section 4.1.2; RFC 1035 section 2.3.4 and RFC 1123 section 2.1 host
labels; RFC 4343 ASCII case; RFC 2606 section 2 reserved domains).

The domain is the text after the LAST '@' (a domain cannot contain '@'; a quoted local part can).
The local part is never parsed: it is replaced whole. No key material passes through this module.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable

from decoy_engine.execution._strategies._email_mask._freemail import FREEMAIL_DOMAINS

__all__ = ["masked_address", "nfc_text", "token_input"]

_MALFORMED_DOMAIN = "unknown.invalid"
_MAX_DOMAIN = 253
# ASCII only, and no IGNORECASE: with it `[a-z]` also matches some non-ASCII characters.
_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")
_LETTER = re.compile(r"[a-z]")
_GOV_TLDS = frozenset({"gov", "mil"})
_GOV_SECOND_LEVEL = frozenset({"gov", "gouv", "govt", "gob", "go", "mil"})
_EDU_SECOND_LEVEL = frozenset({"ac", "edu"})


def nfc_text(cell: str) -> str:
    """The one reading of a cell, which feeds both the token and the parse."""
    return unicodedata.normalize("NFC", cell)


def _parse(text: str) -> tuple[str, str | None]:
    """`(local, lower-cased domain)` of a usable address, else `(text, None)`."""
    local, at, domain = text.rpartition("@")
    if not at or not local or len(domain) > _MAX_DOMAIN:
        return text, None
    labels = domain.split(".")
    if len(labels) < 2 or not all(_LABEL.fullmatch(label) for label in labels):
        return text, None
    lowered = domain.lower()
    # An all-digit last label is an IPv4 address, not a host name.
    if not _LETTER.search(lowered.rsplit(".", 1)[1]):
        return text, None
    return local, lowered


def _class_domain(domain: str) -> str:
    """The domain written under `domain_class` for a usable, lower-cased domain."""
    if domain in FREEMAIL_DOMAINS:
        return domain
    labels = domain.split(".")
    tld, second = labels[-1], labels[-2]
    # A country form needs three labels: `ac.me` is a name under `me`, not a university.
    national = len(labels) > 2 and len(tld) == 2 and tld.isalpha()
    if tld in _GOV_TLDS or (national and second in _GOV_SECOND_LEVEL):
        return "gov.example"
    if tld == "edu" or (national and second in _EDU_SECOND_LEVEL):
        return "edu.example"
    return "corporate.example"


def _same_domain(domain: str) -> str:
    return domain


# Keyed by the words of `contracts.keep_part.email_keep.KEEP_CHOICES`.
_WRITTEN: dict[str, Callable[[str], str]] = {
    "domain": _same_domain,
    "domain_class": _class_domain,
}


def token_input(text: str) -> str:
    """What the token is computed over: the domain's ASCII case folded, the rest as written."""
    local, domain = _parse(text)
    return local if domain is None else f"{local}@{domain}"


def masked_address(text: str, keep: str, token: str) -> tuple[str, bool]:
    """The output cell for NFC `text`, and whether the cell had no usable domain."""
    domain = _parse(text)[1]
    if domain is None:
        return f"{token}@{_MALFORMED_DOMAIN}", True
    return f"{token}@{_WRITTEN[keep](domain)}", False
