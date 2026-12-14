"""Cross-version compatibility corpus gate (compatibility-contract section 3.1/3.2).

The corpus locks persisted artifacts written by an earlier engine version. This
test asserts the CURRENT engine still reads them back. A reader regression on a
frozen `/vN` format (e.g. someone changes `decoy-vault/v1` without keeping a v1
reader) turns this red, which is exactly the alarm the contract wants.

Phase behaviour keys off `decoy_engine.release.RELEASE_PHASE` (the 1.8 switch):
- Pre-GA: the baseline is SYNTHETIC. The round-trip still runs (it proves the
  harness bites), but a synthetic-only corpus is acceptable.
- At GA: the corpus MUST contain at least one real artifact captured from a
  released version; synthetic-only is a failure (test_corpus_has_real_artifacts).

To re-baseline or capture a real artifact, see regenerate.py in this directory.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from tests.integration.compat_corpus import regenerate

from decoy_engine.release import is_pre_ga
from decoy_engine.vault import VaultError, load_vault

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "manifest.json"


def _artifacts() -> list[dict]:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    return manifest["artifacts"]


def _vault_mapping_as_manifest_keys(path: Path, mask_key: bytes) -> dict[str, str]:
    mapping, _ambiguous = load_vault(path, mask_key)
    # JSON has no tuple keys; the manifest joins (namespace, masked) with US (\x1f).
    return {f"{ns}\x1f{masked}": source for (ns, masked), source in mapping.items()}


def test_manifest_exists() -> None:
    assert MANIFEST.exists(), (
        f"{MANIFEST} is missing. Run `python {HERE.name}/regenerate.py` to mint the baseline."
    )


def _artifact_id(artifact: dict) -> str:
    return f"{artifact['tag']}{'' if artifact.get('synthetic', False) else '@real'}"


def _assert_round_trips(artifact: dict, base: Path) -> None:
    """Read one artifact back through the production reader and compare with its record."""
    if artifact["kind"] == "vault":
        path = base / artifact["path"]
        mask_key = bytes.fromhex(artifact["mask_key_hex"])
        got = _vault_mapping_as_manifest_keys(path, mask_key)
        assert got == artifact["expected_mapping"], (
            f"{artifact['tag']} written by engine "
            f"{artifact['produced_by_engine_version']} no longer reads back to its "
            f"recorded mapping. A frozen-format reader regressed "
            f"(compatibility-contract section 3.1/3.2)."
        )
    elif artifact["kind"] == "distribution_snapshot":
        # Round-trip through the REAL reader (load_spec), not a re-json.loads,
        # so a regression in the kind dispatch / joint lookup / schema guard
        # is caught. One col_cfg per reader branch (numeric, categorical,
        # conditioned-joint). load_spec no longer reads snapshot_file itself
        # (DPS Scope B, guide 4.7): the compiler reads each path exactly once
        # up front, so this harness reads it the same way via _load_snapshot.
        from decoy_engine.generation.statistical import load_spec
        from decoy_engine.generation.statistical._spec import _load_snapshot

        path = base / artifact["path"]
        _digest, snapshot = _load_snapshot(str(path))
        for rec in artifact["expected_specs"]:
            cfg = {**rec["col_cfg"], "snapshot_file": str(path)}
            spec = load_spec(cfg, snapshot=snapshot)
            ctx = (
                f"{artifact['tag']} written by engine "
                f"{artifact['produced_by_engine_version']}: column "
                f"{rec['col_cfg'].get('name')!r} no longer reads back. A frozen "
                f"distribution-snapshot reader regressed (compatibility-contract 3.1/3.2)."
            )
            assert spec.kind == rec["kind"], ctx
            assert spec.dtype == rec["dtype"], ctx
            assert spec.parent_first == rec["parent_first"], ctx
            assert (spec.joint is not None) == rec["has_joint"], ctx
            assert spec.stats, ctx  # the sampler needs non-empty stats
    else:  # pragma: no cover - guards against an unrecorded artifact kind
        pytest.fail(f"no round-trip check implemented for artifact kind {artifact['kind']!r}")


@pytest.mark.parametrize("artifact", _artifacts(), ids=_artifact_id)
def test_corpus_artifact_round_trips(artifact: dict) -> None:
    """Every locked artifact must still read back to its recorded content."""
    _assert_round_trips(artifact, HERE)


def test_corpus_has_real_artifacts_at_ga() -> None:
    """At GA the corpus must hold real released artifacts, not just the synthetic
    baseline. Pre-GA this is skipped; the synthetic baseline proves the harness."""
    if is_pre_ga():
        pytest.skip("pre-GA: synthetic baseline is sufficient; capture real artifacts at GA")
    real = [a for a in _artifacts() if not a.get("synthetic", False)]
    assert real, (
        "RELEASE_PHASE is 'ga' but the compat corpus contains only synthetic "
        "artifacts. Capture real artifacts from each released /vN via regenerate.py "
        "(set synthetic=False) so this gate actually protects shipped users."
    )


def test_harness_bites_on_corruption(tmp_path: Path) -> None:
    """Meta-test: a tampered vault must fail to read, proving the gate detects a
    real reader/format problem rather than passing vacuously."""
    vaults = [a for a in _artifacts() if a["kind"] == "vault"]
    assert vaults, "expected at least one vault artifact in the corpus"
    art = vaults[0]
    blob = bytearray((HERE / art["path"]).read_bytes())
    blob[-1] ^= 0xFF  # flip the last byte of the final segment
    tampered = tmp_path / "tampered.vault"
    tampered.write_bytes(bytes(blob))
    with pytest.raises(VaultError) as exc:
        load_vault(tampered, bytes.fromhex(art["mask_key_hex"]))
    assert exc.value.code == "vault_tampered"


def test_harness_bites_on_corruption_snapshot(tmp_path: Path) -> None:
    """Meta-test for the snapshot kind: a tampered schema_version must make the
    reader raise, proving the gate bites for this artifact too. `load_spec` no
    longer reads `snapshot_file` itself (DPS Scope B, guide 4.7) -- the read +
    schema guard now lives in `_load_snapshot`, so this exercises that
    function directly rather than routing through `load_spec`."""
    from decoy_engine.generation.statistical import StatisticalSpecError
    from decoy_engine.generation.statistical._spec import _load_snapshot

    snaps = [a for a in _artifacts() if a["kind"] == "distribution_snapshot"]
    assert snaps, "expected at least one distribution_snapshot artifact in the corpus"
    art = snaps[0]
    data = json.loads((HERE / art["path"]).read_text(encoding="utf-8"))
    data["schema_version"] = "distribution-snapshot/v999"  # flip the guarded field
    tampered = tmp_path / "tampered-snapshot.json"
    tampered.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(StatisticalSpecError) as exc:
        _load_snapshot(str(tampered))
    assert exc.value.code == "statistical_snapshot_schema_mismatch"


def test_corpus_keeps_both_vault_formats() -> None:
    """v2 is read-only but never dropped: a user's old vault must still unmask."""
    tags = {a["tag"] for a in _artifacts() if a["kind"] == "vault"}
    assert {"decoy-vault/v2", "decoy-vault/v3"} <= tags


def test_harness_bites_on_v2_corruption(tmp_path: Path) -> None:
    art = next(a for a in _artifacts() if a["tag"] == "decoy-vault/v2")
    blob = bytearray((HERE / art["path"]).read_bytes())
    blob[-1] ^= 0xFF
    tampered = tmp_path / "tampered-v2.vault"
    tampered.write_bytes(bytes(blob))
    with pytest.raises(VaultError) as exc:
        load_vault(tampered, bytes.fromhex(art["mask_key_hex"]))
    assert exc.value.code == "vault_key_mismatch"


def test_every_read_back_kind_has_a_real_artifact() -> None:
    """At GA each read-back kind (vault, distribution snapshot) needs a real entry."""
    if is_pre_ga():
        pytest.skip("pre-GA: synthetic baseline is sufficient; capture real artifacts at GA")
    kinds = {a["kind"] for a in _artifacts()}
    real = {a["kind"] for a in _artifacts() if not a.get("synthetic", False)}
    assert kinds == real, f"kinds with no real artifact: {sorted(kinds - real)}"


def _real_entry_problems(base: Path, artifacts: list[dict]) -> list[str]:
    """Why a real entry is not what it says: an unversioned name, or bytes of a synthetic file."""
    synthetic_blobs = {
        (base / a["path"]).read_bytes() for a in artifacts if a.get("synthetic", False)
    }
    problems = []
    for a in artifacts:
        if a.get("synthetic", False):
            continue
        if f"__{a['produced_by_engine_version']}." not in a["path"]:
            problems.append(f"{a['path']}: name does not carry the version that wrote it")
        if (base / a["path"]).read_bytes() in synthetic_blobs:
            problems.append(f"{a['path']}: bytes equal a synthetic artifact")
    return problems


def test_committed_real_entries_are_not_renamed_synthetic_files() -> None:
    assert _real_entry_problems(HERE, _artifacts()) == []


def _seed_corpus(dest: Path) -> Path:
    """A throwaway synthetic-only copy of the committed corpus, so a test can capture the current
    version once whether or not the committed corpus already holds its real entries."""
    dest.mkdir()
    synthetic = [a for a in _artifacts() if a.get("synthetic", False)]
    manifest = {**json.loads(MANIFEST.read_text(encoding="utf-8")), "artifacts": synthetic}
    (dest / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    for a in synthetic:
        shutil.copyfile(HERE / a["path"], dest / a["path"])
    return dest


def _snapshot_bytes(base: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in sorted(base.iterdir())}


def test_real_capture_uses_the_production_writers(tmp_path: Path, monkeypatch) -> None:
    """`--real` goes through the public vault factory and the fit-path snapshot writer."""
    calls: dict[str, list[Any]] = {"vault": [], "snapshot": []}
    real_factory = regenerate.vault_writer_for_config
    real_document = regenerate.distribution_snapshot_document

    def spy_factory(config, **kwargs):
        calls["vault"].append((config, kwargs))
        return real_factory(config, **kwargs)

    def spy_document(df, **kwargs):
        calls["snapshot"].append(kwargs)
        return real_document(df, **kwargs)

    monkeypatch.setattr(regenerate, "vault_writer_for_config", spy_factory)
    monkeypatch.setattr(regenerate, "distribution_snapshot_document", spy_document)
    out = _seed_corpus(tmp_path / "corpus")
    regenerate.main(["--real", "--out", str(out)])

    assert len(calls["vault"]) == 1 and len(calls["snapshot"]) == 1
    assert calls["vault"][0][1]["key_provider"] is regenerate._REAL_SECRET
    entries = json.loads((out / "manifest.json").read_text(encoding="utf-8"))["artifacts"]
    real = [a for a in entries if not a["synthetic"]]
    assert {a["kind"] for a in real} == {"vault", "distribution_snapshot"}
    for a in real:
        _assert_round_trips(a, out)
    vault = next(a for a in real if a["kind"] == "vault")
    assert vault["mask_key_hex"] == regenerate._REAL_SECRET.mask_key().hex()
    snap = next(a for a in real if a["kind"] == "distribution_snapshot")
    doc = json.loads((out / snap["path"]).read_text(encoding="utf-8"))
    assert doc["schema_version"] == "distribution-snapshot/v2"
    assert _real_entry_problems(out, entries) == []


def test_real_capture_keeps_existing_entries_and_bytes(tmp_path: Path) -> None:
    out = _seed_corpus(tmp_path / "corpus")
    before = _snapshot_bytes(out)
    regenerate.main(["--real", "--out", str(out)])
    after = _snapshot_bytes(out)
    for name, blob in before.items():
        if name != "manifest.json":
            assert after[name] == blob, name
    kept = json.loads(before["manifest.json"])["artifacts"]
    assert json.loads(after["manifest.json"])["artifacts"][: len(kept)] == kept
    with pytest.raises(SystemExit, match="already exist"):  # one capture per version
        regenerate.main(["--real", "--out", str(out)])
    assert _snapshot_bytes(out) == after


def test_renamed_synthetic_bytes_are_refused(tmp_path: Path) -> None:
    out = _seed_corpus(tmp_path / "corpus")
    regenerate.main(["--real", "--out", str(out)])
    entries = json.loads((out / "manifest.json").read_text(encoding="utf-8"))["artifacts"]
    real_vault = next(a for a in entries if not a["synthetic"] and a["kind"] == "vault")
    shutil.copyfile(HERE / "decoy-vault-v3__synthetic.vault", out / real_vault["path"])
    assert _real_entry_problems(out, entries) == [
        f"{real_vault['path']}: bytes equal a synthetic artifact"
    ]
    real_vault["path"] = "decoy-vault-v3__synthetic-copy.vault"
    shutil.copyfile(HERE / "decoy-vault-v3__synthetic.vault", out / real_vault["path"])
    assert len(_real_entry_problems(out, entries)) == 2


def test_default_regeneration_refuses_a_corpus_with_real_entries(tmp_path: Path) -> None:
    out = _seed_corpus(tmp_path / "corpus")
    regenerate.main(["--real", "--out", str(out)])
    before = _snapshot_bytes(out)
    with pytest.raises(SystemExit, match="would not re-emit"):
        regenerate.main(["--out", str(out)])
    assert _snapshot_bytes(out) == before


def test_default_regeneration_refuses_a_second_synthetic_record_of_a_known_tag(
    tmp_path: Path,
) -> None:
    """Same tag, another path and producer version: regeneration would drop its record."""
    out = _seed_corpus(tmp_path / "corpus")
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    older = next(a for a in manifest["artifacts"] if a["tag"] == "distribution-snapshot/v1")
    extra = {
        **older,
        "path": "distribution-snapshot-v1__0.0.1.json",
        "produced_by_engine_version": "0.0.1",
    }
    shutil.copyfile(out / older["path"], out / extra["path"])
    manifest["artifacts"].append(extra)
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    before = _snapshot_bytes(out)
    with pytest.raises(SystemExit, match="would not re-emit"):
        regenerate.main(["--out", str(out)])
    assert _snapshot_bytes(out) == before


def test_real_capture_refuses_an_existing_file_that_is_not_in_the_manifest(tmp_path: Path) -> None:
    out = _seed_corpus(tmp_path / "corpus")
    stray = out / regenerate._real_names()["distribution-snapshot/v2"]
    stray.write_bytes(b"not from the manifest")
    before = _snapshot_bytes(out)
    with pytest.raises(SystemExit, match="already exist"):
        regenerate.main(["--real", "--out", str(out)])
    assert _snapshot_bytes(out) == before


def test_real_capture_without_a_manifest_creates_nothing(tmp_path: Path) -> None:
    out = tmp_path / "missing"
    with pytest.raises(SystemExit, match="no manifest.json"):
        regenerate.main(["--real", "--out", str(out)])
    assert not out.exists()


def _seed_replacing_v2(tmp_path: Path, entry: dict) -> Path:
    """A seeded corpus whose v2 record is swapped for `entry` (the v2 file stays)."""
    out = _seed_corpus(tmp_path / "corpus")
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    kept = [a for a in manifest["artifacts"] if a["tag"] != "decoy-vault/v2"]
    manifest["artifacts"] = [*kept, entry]
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return out


@pytest.mark.parametrize(
    "change",
    [
        {"synthetic": False},  # a real v2 entry
        {"path": "decoy-vault-v3__synthetic.vault"},  # v2 at a synthetic writer destination
    ],
    ids=["real-v2", "v2-at-synthetic-destination"],
)
def test_default_regeneration_refuses_a_changed_v2_entry(tmp_path: Path, change: dict) -> None:
    v2 = next(a for a in _artifacts() if a["tag"] == "decoy-vault/v2")
    out = _seed_replacing_v2(tmp_path, {**v2, **change})
    before = _snapshot_bytes(out)
    with pytest.raises(SystemExit, match="would not re-emit"):
        regenerate.main(["--out", str(out)])
    assert _snapshot_bytes(out) == before


def _v2_path() -> str:
    return regenerate._SYNTHETIC_NAMES["decoy-vault/v2"]


def _edit_manifest(base: Path, edit) -> None:
    manifest = json.loads((base / "manifest.json").read_text(encoding="utf-8"))
    edit(manifest["artifacts"])
    (base / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def test_frozen_v2_is_pinned_in_code() -> None:
    blob = (HERE / _v2_path()).read_bytes()
    assert hashlib.sha256(blob).hexdigest() == regenerate._FROZEN_V2_SHA256
    committed = next(a for a in _artifacts() if a["tag"] == "decoy-vault/v2")
    assert committed == regenerate._FROZEN_V2_RECORD


def test_default_regeneration_twice(tmp_path: Path) -> None:
    out = tmp_path / "corpus"
    regenerate.main(["--out", str(out)])
    regenerate.main(["--out", str(out)])
    artifacts = json.loads((out / "manifest.json").read_text(encoding="utf-8"))["artifacts"]
    for a in artifacts:
        _assert_round_trips(a, out)
    assert (out / _v2_path()).read_bytes() == (HERE / _v2_path()).read_bytes()
    assert (
        next(a for a in artifacts if a["tag"] == "decoy-vault/v2") == regenerate._FROZEN_V2_RECORD
    )
    v1 = next(a for a in artifacts if a["tag"] == "distribution-snapshot/v1")
    committed_v1 = next(a for a in _artifacts() if a["tag"] == "distribution-snapshot/v1")
    assert v1["expected_specs"] == committed_v1["expected_specs"]
    assert not list(out.glob(".staging-*"))


@pytest.mark.parametrize("tag", ["decoy-vault/v2", "decoy-vault/v3"])
def test_default_destination_with_a_real_entry_is_refused(
    tmp_path: Path, monkeypatch, tag: str
) -> None:
    """The no-argument run writes to HERE; its own manifest must not vouch for itself."""
    here = _seed_corpus(tmp_path / "here")
    _edit_manifest(
        here, lambda arts: next(a for a in arts if a["tag"] == tag).update(synthetic=False)
    )
    monkeypatch.setattr(regenerate, "HERE", here)
    before = _snapshot_bytes(here)
    with pytest.raises(SystemExit, match="would not re-emit"):
        regenerate.main([])
    assert _snapshot_bytes(here) == before


@pytest.mark.parametrize("value", [1, "true", 1.0, None], ids=["int", "str", "float", "missing"])
def test_default_refuses_non_boolean_synthetic(tmp_path: Path, value: object) -> None:
    out = _seed_corpus(tmp_path / "corpus")

    def edit(arts: list) -> None:
        entry = next(a for a in arts if a["tag"] == "decoy-vault/v3")
        entry.pop("synthetic") if value is None else entry.update(synthetic=value)

    _edit_manifest(out, edit)
    before = _snapshot_bytes(out)
    with pytest.raises(SystemExit, match="would not re-emit"):
        regenerate.main(["--out", str(out)])
    assert _snapshot_bytes(out) == before


def test_default_refuses_a_repeated_synthetic_entry(tmp_path: Path) -> None:
    out = _seed_corpus(tmp_path / "corpus")
    _edit_manifest(out, lambda arts: arts.append(dict(arts[0])))
    before = _snapshot_bytes(out)
    with pytest.raises(SystemExit, match="would not re-emit"):
        regenerate.main(["--out", str(out)])
    assert _snapshot_bytes(out) == before


@pytest.mark.parametrize("with_manifest", [False, True], ids=["no-manifest", "valid-manifest"])
def test_default_replaces_a_stale_v2_file(tmp_path: Path, with_manifest: bool) -> None:
    out = _seed_corpus(tmp_path / "corpus")
    if not with_manifest:
        (out / "manifest.json").unlink()
    (out / _v2_path()).write_bytes(b"truncated")
    regenerate.main(["--out", str(out)])
    assert (out / _v2_path()).read_bytes() == (HERE / _v2_path()).read_bytes()
    for a in json.loads((out / "manifest.json").read_text(encoding="utf-8"))["artifacts"]:
        _assert_round_trips(a, out)


def test_default_refuses_a_corrupt_frozen_source(tmp_path: Path, monkeypatch) -> None:
    here = _seed_corpus(tmp_path / "here")
    blob = bytearray((here / _v2_path()).read_bytes())
    blob[-1] ^= 0xFF
    (here / _v2_path()).write_bytes(bytes(blob))
    monkeypatch.setattr(regenerate, "HERE", here)
    out = tmp_path / "corpus"
    with pytest.raises(SystemExit, match="pin"):
        regenerate.main(["--out", str(out)])
    assert not out.exists()


def test_default_failure_before_publish_changes_nothing(tmp_path: Path, monkeypatch) -> None:
    out = _seed_corpus(tmp_path / "corpus")
    before = _snapshot_bytes(out)

    def boom(*args: object, **kwargs: object) -> dict:
        raise RuntimeError("stop before publish")

    monkeypatch.setattr(regenerate, "_snapshot_record", boom)
    with pytest.raises(RuntimeError):
        regenerate.main(["--out", str(out)])
    assert _snapshot_bytes(out) == before


def test_real_capture_failure_keeps_manifest_and_allows_retry(tmp_path: Path, monkeypatch) -> None:
    out = _seed_corpus(tmp_path / "corpus")
    before = _snapshot_bytes(out)
    real_replace = regenerate.os.replace

    def fail_on_manifest(src: object, dst: object) -> None:
        if Path(str(dst)).name == "manifest.json":
            raise OSError("disk full")
        real_replace(src, dst)  # type: ignore[arg-type]

    with monkeypatch.context() as m:
        m.setattr(regenerate, "os", SimpleNamespace(replace=fail_on_manifest))
        with pytest.raises(OSError, match="disk full"):
            regenerate.main(["--real", "--out", str(out)])
    assert _snapshot_bytes(out) == before
    regenerate.main(["--real", "--out", str(out)])
    assert set(regenerate._real_names().values()) <= set(_snapshot_bytes(out))


def test_real_capture_print_failure_after_commit_keeps_the_artifacts(
    tmp_path: Path, monkeypatch
) -> None:
    """A closed pipe after the manifest replace must not roll back what the manifest references."""
    out = _seed_corpus(tmp_path / "corpus")
    committed = {"done": False}
    real_replace = regenerate.os.replace

    def replace(src: object, dst: object) -> None:
        real_replace(src, dst)  # type: ignore[arg-type]
        committed["done"] = Path(str(dst)).name == "manifest.json"

    def closed_pipe(*args: object, **kwargs: object) -> None:
        if committed["done"]:
            raise BrokenPipeError("pipe closed")

    with monkeypatch.context() as m:
        m.setattr(regenerate, "os", SimpleNamespace(replace=replace))
        m.setattr(regenerate, "print", closed_pipe, raising=False)
        with pytest.raises(BrokenPipeError):
            regenerate.main(["--real", "--out", str(out)])
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))["artifacts"]
    real = [a for a in manifest if not a["synthetic"]]
    assert {a["path"] for a in real} == set(regenerate._real_names().values())
    for a in real:
        _assert_round_trips(a, out)
    with pytest.raises(SystemExit, match="already exist"):
        regenerate.main(["--real", "--out", str(out)])
