"""composite_coherence scan (engine-v2 S10): composite outputs stay coherent post-mask.

Composite-backed columns are detected via `CapabilityMatrix.backend_type ==
"composite"` (the literal the S8 adapters declare). For each composite generator
the scan audits the row-level coherence contract over the masked output:

- `composite_name_email`: the `email` is the address that the group's `email_format` writes for
  `first_name` and `last_name`, for every non-null row.
- `composite_city_state_zip`: the `(city, state, zip)` triple is a verbatim row of
  the locality table. With `keep: [state]` the state is the kept source value and the
  check follows `Locality.is_table_row`.

Any incoherent row is a hard job failure (composite contract violation). One
`CompositeCoherenceReport` per (table, generator). Closes the post-mask half of
the Session 33 JC3 / Session 34 M2 deferral at the validator layer.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

from decoy_engine.contracts.value_keyed import (
    COMPOSITE_DOMAIN_POOL_DEFAULT,
    COMPOSITE_EMAIL_FORMAT_DEFAULT,
)
from decoy_engine.generation.composite import locality
from decoy_engine.generation.composite._email import render_email
from decoy_engine.plan.column_access import plan_bindings
from decoy_engine.validation.post._scan import ScanContext, ScanOutcome, column_values
from decoy_engine.validation.post._types import CompositeCoherenceReport

if TYPE_CHECKING:
    import pyarrow as pa

_NAME = "composite_coherence"
_NAME_EMAIL = "composite_name_email"
_CITY_STATE_ZIP = "composite_city_state_zip"
# MG-4 (2026-05-31) additions.
_PERSON = "composite_person"
_ADDRESS = "composite_address"
_PROVIDER = "composite_provider"
_DOMAIN_MARK = "\0"


def run_composite_coherence(ctx: ScanContext) -> ScanOutcome:
    reports: dict[str, CompositeCoherenceReport] = {}
    failed = False
    groups: dict[tuple[str, str], set[str]] = {}
    kept: dict[tuple[str, str], set[str]] = {}
    drawn: dict[tuple[str, str], Mapping[str, Any]] = {}
    bindings = plan_bindings(ctx.plan, ctx.registry)
    for table_name, table_seed in ctx.plan.seed_envelope.per_table:
        for col_name, seed in table_seed.per_column:
            bound = bindings.of(table_name, col_name)
            if bound is None or not bound.composite or bound.provider is None:
                continue
            group = (table_name, bound.provider)
            groups.setdefault(group, set()).add(col_name)
            if bound.head == col_name:  # the group was drawn from this seed
                drawn[group] = dict(seed.provider_config)
            kept[group] = kept.get(group, set()) | set(bound.kept_roles)

    for (table_name, provider), _cols in sorted(groups.items()):
        out_table = ctx.outputs.get(table_name)
        if out_table is None:
            continue
        group = (table_name, provider)
        report = _audit(provider, out_table, kept[group], drawn[group])
        if report is None:
            continue
        reports[f"{table_name}:{provider}"] = report
        if report.incoherent_rows > 0:
            failed = True

    return ScanOutcome(name=_NAME, failed=failed, composite_coherence=reports)


def _audit(
    provider: str,
    out_table: pa.Table,
    kept: set[str] | frozenset[str] = frozenset(),
    options: Mapping[str, Any] = MappingProxyType({}),
) -> CompositeCoherenceReport | None:
    if provider == _NAME_EMAIL:
        return _audit_name_email(out_table, options)
    if provider == _CITY_STATE_ZIP:
        return _audit_city_state_zip(out_table, bool(kept))
    # MG-4 (2026-05-31): per-composite audits for the 3 new fixed-output
    # composites. composite_custom is variable-length + its coherence
    # contract is identity-stability (not statistical), so it has no
    # post-mask audit -- generation-time guarantees stand on their own.
    if provider == _PERSON:
        return _audit_person(out_table, options)
    if provider == _ADDRESS:
        return _audit_address(out_table, bool(kept))
    if provider == _PROVIDER:
        return _audit_provider(out_table)
    return None  # unknown composite: no coherence contract to audit here


def _locality_rows(
    cities: list[object], states: list[object], zips: list[object], keep: bool
) -> tuple[int, int]:
    """(rows checked, rows that are table rows). A null city or zip skips the row, and a null
    state does too unless the state is kept. The cells go to the predicate as they are, so a
    non-text cell is incoherent."""
    index = locality()
    total = coherent = 0
    for city, state, zip_code in zip(cities, states, zips, strict=False):
        if city is None or zip_code is None or (state is None and not keep):
            continue
        total += 1
        if index.is_table_row(city, state, zip_code, keep=keep):
            coherent += 1
    return total, coherent


def _email_rows(
    firsts: list[object], lasts: list[object], emails: list[object], options: Mapping[str, Any]
) -> tuple[int, int]:
    """(rows checked, rows whose address is the one the group writes for the two names). A row with a
    null is skipped. The domain is no part of the contract, so the address's own is tried first. A
    format that writes a part of the domain is tried with each of the group's."""
    template = str(options.get("email_format") or COMPOSITE_EMAIL_FORMAT_DEFAULT)
    domains = tuple(options.get("domain_pool") or COMPOSITE_DOMAIN_POOL_DEFAULT)
    total = coherent = 0
    for first, last, email in zip(firsts, lasts, emails, strict=False):
        if first is None or last is None or email is None:
            continue
        total += 1
        address = str(email)
        tried = (*_own_domain(template, first, last, address), *domains)
        coherent += any(_writes(template, first, last, domain, address) for domain in tried)
    return total, coherent


def _own_domain(template: str, first: object, last: object, address: str) -> tuple[str, ...]:
    """The text that stands in `address` where the format writes the domain, if it writes it."""
    try:
        around = render_email(template, first, last, _DOMAIN_MARK).split(_DOMAIN_MARK)
    except LookupError:  # the format takes a later character of the domain
        return ()
    return (address[len(around[0]) : len(address) - len(around[-1])],) if len(around) > 1 else ()


def _writes(template: str, first: object, last: object, domain: str, address: str) -> bool:
    try:
        return render_email(template, first, last, domain) == address
    except LookupError:  # the format takes a character that this domain does not have
        return False


def _audit_name_email(out_table: pa.Table, options: Mapping[str, Any]) -> CompositeCoherenceReport:
    cols = ("first_name", "last_name", "email")
    firsts, lasts, emails = (column_values(out_table, c) for c in cols)
    total, coherent = _email_rows(firsts, lasts, emails, options)
    return CompositeCoherenceReport(
        generator=_NAME_EMAIL,
        columns=cols,
        total_rows=total,
        coherent_rows=coherent,
        incoherent_rows=total - coherent,
    )


def _audit_city_state_zip(out_table: pa.Table, keep: bool = False) -> CompositeCoherenceReport:
    cols = ("city", "state", "zip")
    cities, states, zips = (column_values(out_table, c) for c in cols)
    total, coherent = _locality_rows(cities, states, zips, keep)
    return CompositeCoherenceReport(
        generator=_CITY_STATE_ZIP,
        columns=cols,
        total_rows=total,
        coherent_rows=coherent,
        incoherent_rows=total - coherent,
    )


def _audit_person(out_table: pa.Table, options: Mapping[str, Any]) -> CompositeCoherenceReport:
    """MG-4 (2026-05-31): composite_person coherence audit.

    Same email check as composite_name_email. dob has no coherence contract
    relative to the name fields (it is an independent pool draw), so
    it is not audited here -- the generation-time identity stability
    is the contract.
    """
    cols = ("first_name", "last_name", "email", "dob")
    firsts, lasts, emails, _dobs = (column_values(out_table, c) for c in cols)
    total, coherent = _email_rows(firsts, lasts, emails, options)
    return CompositeCoherenceReport(
        generator=_PERSON,
        columns=cols,
        total_rows=total,
        coherent_rows=coherent,
        incoherent_rows=total - coherent,
    )


def _audit_address(out_table: pa.Table, keep: bool = False) -> CompositeCoherenceReport:
    """MG-4 (2026-05-31): composite_address coherence audit.

    The (city, state, zip) triple must be a verbatim locality-table row.
    street_address is independent (no coherence contract) and is not
    audited.
    """
    cols = ("street_address", "city", "state", "zip")
    _streets, cities, states, zips = (column_values(out_table, c) for c in cols)
    total, coherent = _locality_rows(cities, states, zips, keep)
    return CompositeCoherenceReport(
        generator=_ADDRESS,
        columns=cols,
        total_rows=total,
        coherent_rows=coherent,
        incoherent_rows=total - coherent,
    )


def _audit_provider(out_table: pa.Table) -> CompositeCoherenceReport:
    """MG-4 (2026-05-31): composite_provider coherence audit.

    NPI must pass the CMS Luhn validator. provider_name is independent.
    practice_address is a flat string; checking its city/state/zip
    components against the locality table is a tighter contract than
    composite_address can offer, but we skip it here to keep the audit
    simple -- the generation-time path emits "<city>, <state> <zip>"
    by construction, so the only way it goes out of band is a future
    change to the joining logic; that change is a regression and the
    composite_provider unit cells catch it.
    """
    from decoy_engine.detection.detectors import _npi_valid

    cols = ("npi", "provider_name", "practice_address")
    npis, _names, _addresses = (column_values(out_table, c) for c in cols)
    total = 0
    coherent = 0
    for npi in npis:
        if npi is None:
            continue
        total += 1
        if _npi_valid(str(npi)):
            coherent += 1
    return CompositeCoherenceReport(
        generator=_PROVIDER,
        columns=cols,
        total_rows=total,
        coherent_rows=coherent,
        incoherent_rows=total - coherent,
    )
