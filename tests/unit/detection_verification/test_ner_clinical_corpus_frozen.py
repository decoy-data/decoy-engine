"""M-T1: the clinical negative corpus is frozen: its cells are pinned by digest.

A change to the sample, the seed or the draw moves the digest, and the md rates measured on it (see
`_ner_rate.py`) would then describe a different corpus. If the digest has to move, say why in the
commit: a corpus bug found after a measurement is the only acceptable reason.

The corpus is a download, so the tests that build it run where the md model tests run (ner-gate).
Values that hold cells are reduced to a count or a flag before an assert, because pytest prints the
operands of a failed assert and no clinical term may reach a log.
"""

from __future__ import annotations

import pytest
from scripts.codeset_etl._errors import CodesetFetchError

from decoy_engine.detection import _ner_rate as nr
from tests._ner import needs_model
from tests.unit.detection_verification import _ner_clinical_corpus as cc
from tests.unit.detection_verification import _ner_corpus as nc

MD = "en_core_web_md"
CLINICAL_DIGEST = "1a3e6b1f358c07151d93b50aa56620a7026f0c4651f1eb477b59859bf682dac4"
CLINICAL_COLUMNS = (
    "clinical_allergies.DESCRIPTION",
    "clinical_careplans.DESCRIPTION",
    "clinical_careplans.REASONDESCRIPTION",
    "clinical_conditions.DESCRIPTION",
    "clinical_devices.DESCRIPTION",
    "clinical_encounters.DESCRIPTION",
    "clinical_immunizations.DESCRIPTION",
    "clinical_medications.DESCRIPTION",
    "clinical_observations.DESCRIPTION",
    "clinical_procedures.DESCRIPTION",
)


@needs_model(MD)
def test_the_clinical_corpus_is_frozen() -> None:
    columns = cc.corpus()
    names = tuple(c.name for c in columns)
    digest = nc.digest(columns)
    assert names == CLINICAL_COLUMNS
    assert digest == CLINICAL_DIGEST


@needs_model(MD)
def test_the_digest_moves_when_a_single_cell_changes() -> None:
    columns = cc.corpus()
    first = columns[0]
    edited = nc.Negative(first.name, first.negative_for, (first.cells[0] + " x", *first.cells[1:]))
    before, after = nc.digest(columns), nc.digest([edited, *columns[1:]])
    assert after != before


@needs_model(MD)
def test_every_column_is_full_size_free_text_and_a_negative_for_every_id() -> None:
    for column in cc.corpus():
        name, size, negative_for = column.name, len(column.cells), column.negative_for
        all_text = all(isinstance(c, str) and c for c in column.cells)
        free_text = nr.is_free_text(list(column.cells))
        assert size == cc.N, name
        assert all_text, name
        assert negative_for == nc.BOTH, name
        assert free_text, (name, "would not be scored")


@needs_model(MD)
def test_the_clinical_cells_share_nothing_with_the_other_corpora_columns() -> None:
    clinical = {cell for c in cc.corpus() for cell in c.cells}
    others = {cell for c in (*nc.corpus(), *nc.held_out_corpus()) for cell in c.cells}
    shared = len(clinical & others)
    assert shared == 0


def test_a_column_repr_holds_no_cell() -> None:
    assert "cell text" not in repr(nc.Negative("a_column", nc.BOTH, ("cell text",)))


@pytest.fixture
def no_cached_corpus():
    cc.corpus.cache_clear()
    yield
    cc.corpus.cache_clear()


@pytest.mark.ner
@pytest.mark.parametrize("require_ner", [True, False])
def test_a_sample_with_the_wrong_hash_fails_and_never_skips(
    require_ner: bool, monkeypatch: pytest.MonkeyPatch, no_cached_corpus: None
) -> None:
    monkeypatch.setattr(cc, "REQUIRE_NER", require_ner)
    monkeypatch.setattr(cc, "fetch_url", lambda _url: b"not the sample")
    with pytest.raises(pytest.fail.Exception, match="SHA-256"):
        cc.corpus()


@pytest.mark.ner
@pytest.mark.parametrize(
    ("require_ner", "outcome"), [(True, CodesetFetchError), (False, pytest.skip.Exception)]
)
def test_a_failed_download_skips_only_where_a_missing_model_does(
    require_ner: bool,
    outcome: type[BaseException],
    monkeypatch: pytest.MonkeyPatch,
    no_cached_corpus: None,
) -> None:
    def offline(_url: str) -> bytes:
        raise CodesetFetchError("no network")

    monkeypatch.setattr(cc, "REQUIRE_NER", require_ner)
    monkeypatch.setattr(cc, "fetch_url", offline)
    with pytest.raises(outcome):
        cc.corpus()
