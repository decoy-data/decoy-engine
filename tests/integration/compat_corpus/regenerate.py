"""Produce the cross-version compatibility corpus baseline.

The corpus locks persisted artifacts written by one engine version and asserts a
later engine can still read them (compatibility-contract section 3.1/3.2). This
script writes the artifacts and a manifest recording how to read each one back.

Run it ONLY to mint a new baseline deliberately:
    python tests/integration/compat_corpus/regenerate.py [--out DIR]
    python tests/integration/compat_corpus/regenerate.py --real --out DIR

`--real` appends version-named artifacts written by the production writers (the
`vault_writer_for_config` factory and `distribution_snapshot_document`) to the corpus in DIR and
keeps every existing file and entry. Default regeneration rewrites the synthetic baseline and
refuses a corpus that holds anything else, before it writes a byte.

Pre-GA there are no released artifacts, so the baseline is SYNTHETIC: it exists
to prove the harness actually catches a reader regression (the test bites). At
GA, capture real artifacts from each released `/vN` here and set synthetic=False;
the test then becomes a blocking gate (see test_compat_corpus.py, which keys off
decoy_engine.release.RELEASE_PHASE).

The vault carries a random vault_id and stream header, so its bytes are not
reproducible run to run. That is fine: the locked file is committed once and the
test reads THAT file. Re-running this script mints a fresh (equally valid) file;
do it only when intentionally re-baselining.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pandas as pd

import decoy_engine
from decoy_engine import distribution_snapshot_document, vault_writer_for_config
from decoy_engine.determinism import SEED_PROTOCOL_VERSION
from decoy_engine.generation.statistical import load_spec
from decoy_engine.generation.statistical._spec import _load_snapshot
from decoy_engine.keyprovider import SecretKeyProvider
from decoy_engine.quality.snapshot import compute_distribution_snapshot

HERE = Path(__file__).resolve().parent

# A fixed synthetic 32-byte mask key (the vault takes only a key of exactly 32 bytes,
# the length of a mask root). Stored in the manifest so the test can decrypt the
# locked vault; it is a test literal, never a real secret.
_SYNTHETIC_MASK_KEY = bytes.fromhex(
    "c0ffee0badc0de01c0ffee0badc0de02c0ffee0badc0de03c0ffee0badc0de04"
)

# The real capture's secret: a made-up test value (>= 32 bytes), keyed through the same factory the
# CLI uses. The vault key the manifest records is the mask key derived from it.
_REAL_SECRET = SecretKeyProvider(b"decoy-compat-corpus-test-secret-0001", key_version="v1")

# (namespace, masked, source) triples: the re-identification rows a vault holds.
_SYNTHETIC_ENTRIES = [
    ("person_identity", "Jordan Avery", "Maria Gonzalez"),
    ("person_identity", "Riley Chen", "David Okafor"),
    ("member_id", "MBR-100001", "843-22-9981"),
    ("member_id", "MBR-100002", "771-04-3325"),
    ("email_pool", "user01@example.net", "real.person@hospital.org"),
]


# A deterministic frame covering every snapshot reader branch: a numeric
# column (salary), a categorical column (state), and a joint contingency
# (state x active) so load_spec's numeric/categorical/conditioned paths are
# all exercised by the round-trip.
def _snapshot_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "state": ["CA", "CA", "NY", "NY", "TX", "TX"] * 5,
            "active": [True, False, True, False, True, False] * 5,
            "salary": [50_000, 60_000, 70_000, 55_000, 65_000, 75_000] * 5,
        }
    )


# The col_cfgs the round-trip test feeds to load_spec (snapshot_file injected
# at test time). One per reader branch; categorical paths set
# allow_real_categories so the privacy gate does not mask a reader regression.
_SNAPSHOT_COL_CFGS: list[dict[str, Any]] = [
    {"name": "salary", "source_column": "salary"},
    {"name": "state", "source_column": "state", "allow_real_categories": True},
    {
        "name": "state_given_active",
        "source_column": "state",
        "condition_on": "active",
        "allow_real_categories": True,
    },
]


def _vault_record(out: Path, writer: Any, name: str, key: bytes, *, synthetic: bool) -> dict:
    writer.add(_SYNTHETIC_ENTRIES)
    written = writer.write(out / name)
    print(f"wrote {name} ({written} entries)")
    return {
        "tag": "decoy-vault/v3",
        "kind": "vault",
        "synthetic": synthetic,
        "produced_by_engine_version": decoy_engine.__version__,
        "seed_protocol_version": SEED_PROTOCOL_VERSION,
        "path": name,
        "mask_key_hex": key.hex(),
        "entries_written": written,
        # key is "namespace\x1fmasked" -> source (JSON has no tuple keys).
        "expected_mapping": {f"{ns}\x1f{m}": src for ns, m, src in _SYNTHETIC_ENTRIES},
    }


def _snapshot_record(out: Path, doc: dict, tag: str, name: str, *, synthetic: bool) -> dict:
    """Write `doc`, then record what the production reader makes of every reader branch.

    `load_spec` takes the parsed snapshot (the compiler reads the file once), so the capture
    reads it the same way before it records the expected specs.
    """
    path = out / name
    path.write_text(json.dumps(doc, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    _digest, loaded = _load_snapshot(str(path))
    specs = []
    for cfg in _SNAPSHOT_COL_CFGS:
        spec = load_spec(dict(cfg), snapshot=loaded)
        specs.append(
            {
                "col_cfg": cfg,
                "kind": spec.kind,
                "dtype": spec.dtype,
                "parent_first": spec.parent_first,
                "has_joint": spec.joint is not None,
            }
        )
    print(f"wrote {name} ({len(specs)} specs)")
    return {
        "tag": tag,
        "kind": "distribution_snapshot",
        "synthetic": synthetic,
        "produced_by_engine_version": decoy_engine.__version__,
        "seed_protocol_version": SEED_PROTOCOL_VERSION,
        "path": name,
        "expected_specs": specs,
    }


def _real_names() -> dict[str, str]:
    """The versioned file name of each real artifact, by tag. Writer and preflight both read this."""
    version = decoy_engine.__version__
    return {
        "decoy-vault/v3": f"decoy-vault-v3__{version}.vault",
        "distribution-snapshot/v2": f"distribution-snapshot-v2__{version}.json",
    }


def _real_artifacts(out: Path, names: dict[str, str]) -> list[dict]:
    """The shipped paths: the public vault factory with the test secret, and the fit-path v2 snapshot."""
    writer = vault_writer_for_config({}, key_provider=_REAL_SECRET)
    vault = _vault_record(
        out, writer, names["decoy-vault/v3"], _REAL_SECRET.mask_key(), synthetic=False
    )
    doc = distribution_snapshot_document(_snapshot_frame(), joint_columns=[("state", "active")])
    snapshot = _snapshot_record(
        out, doc, "distribution-snapshot/v2", names["distribution-snapshot/v2"], synthetic=False
    )
    return [vault, snapshot]


# The synthetic corpus, by tag. Code owns it: the v2 vault is carried forward from `HERE`, whose
# bytes are pinned below, and is never read from a manifest or from the destination.
_SYNTHETIC_NAMES = {
    "decoy-vault/v3": "decoy-vault-v3__synthetic.vault",
    "decoy-vault/v2": "decoy-vault-v2__synthetic.vault",
    "distribution-snapshot/v1": "distribution-snapshot-v1__synthetic.json",
}
_FROZEN_V2_SHA256 = "a4144d7a7423bd787f74275199160246f06649240cd1394504b76ebe1bf6d3bd"
_FROZEN_V2_RECORD: dict[str, Any] = {
    "tag": "decoy-vault/v2",
    "kind": "vault",
    "synthetic": True,
    "produced_by_engine_version": "0.17.0",
    "seed_protocol_version": 7,
    "path": _SYNTHETIC_NAMES["decoy-vault/v2"],
    "mask_key_hex": "c0ffee0badc0de01c0ffee0badc0de02c0ffee0badc0de03c0ffee0badc0de04",
    "entries_written": 5,
    "expected_mapping": {
        "person_identity\x1fJordan Avery": "Maria Gonzalez",
        "person_identity\x1fRiley Chen": "David Okafor",
        "member_id\x1fMBR-100001": "843-22-9981",
        "member_id\x1fMBR-100002": "771-04-3325",
        "email_pool\x1fuser01@example.net": "real.person@hospital.org",
    },
}
_MANIFEST_HEADER = {
    "corpus_version": 2,
    "note": (
        "Cross-version compatibility corpus. Each artifact was written by "
        "produced_by_engine_version and must stay readable by every later "
        "engine within the major (compatibility-contract section 3.1/3.2). "
        "At GA, capture a real (synthetic=False) artifact of each read-back "
        "kind, not just the vault."
    ),
}


def _entry_key(entry: dict) -> str:
    """JSON text of the identity fields: `1` and `True` differ, a missing key is an error."""
    return json.dumps([entry["tag"], entry["path"], entry["synthetic"]])


_OWNED_KEYS = sorted(
    _entry_key({"tag": t, "path": n, "synthetic": True}) for t, n in _SYNTHETIC_NAMES.items()
)


def _synthetic_artifacts(stage: Path) -> list[dict]:
    from tests.unit.vault._support import vault_writer  # test helper: synthetic path only

    snap = compute_distribution_snapshot(_snapshot_frame(), joint_columns=[("state", "active")])
    return [
        _vault_record(
            stage,
            vault_writer(_SYNTHETIC_MASK_KEY),
            _SYNTHETIC_NAMES["decoy-vault/v3"],
            _SYNTHETIC_MASK_KEY,
            synthetic=True,
        ),
        dict(_FROZEN_V2_RECORD),
        _snapshot_record(
            stage,
            snap,
            "distribution-snapshot/v1",
            _SYNTHETIC_NAMES["distribution-snapshot/v1"],
            synthetic=True,
        ),
    ]


def _read_manifest(out: Path) -> dict | None:
    path = out / "manifest.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def _frozen_v2_bytes() -> bytes:
    """The committed v2 vault, whatever `--out` is, checked against the pin before use."""
    blob = (HERE / _SYNTHETIC_NAMES["decoy-vault/v2"]).read_bytes()
    if hashlib.sha256(blob).hexdigest() != _FROZEN_V2_SHA256:
        raise SystemExit("refusing to regenerate: the frozen v2 vault does not match its pin")
    return blob


def _admit_synthetic_destination(out: Path) -> None:
    """Admit no manifest, or exactly the synthetic set this module owns; anything else is refused."""
    if not (out / "manifest.json").exists():
        return
    try:
        keys = sorted(_entry_key(a) for a in (_read_manifest(out) or {})["artifacts"])
    except (KeyError, TypeError, AttributeError, ValueError):
        keys = None
    if keys != _OWNED_KEYS:
        raise SystemExit(
            f"refusing to regenerate: {out.name}/manifest.json holds entries that regeneration "
            "would not re-emit (real, unknown, other path, duplicate or malformed). "
            "Use --real to append."
        )


def _preflight_real(out: Path, manifest: dict, names: dict[str, str]) -> None:
    """Refuse a capture that would reuse a published path (existing files are never overwritten)."""
    taken = {a["path"] for a in manifest["artifacts"]} | {p.name for p in out.iterdir()}
    clash = sorted(set(names.values()) & taken)
    if clash:
        raise SystemExit(f"refusing to capture: {clash} already exist in the corpus")


def _publish(stage: Path, out: Path, names: list[str]) -> None:
    """Move staged files into `out`, the manifest last: its replace is the commit point."""
    for name in [*names, "manifest.json"]:
        os.replace(stage / name, out / name)


def _report(names: list[str]) -> None:
    """Progress output, only after the commit: a closed pipe must not undo a published corpus."""
    for name in [*names, "manifest.json"]:
        print(f"wrote {name}")


def _write_staged_manifest(stage: Path, manifest: dict) -> None:
    (stage / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def capture_real(out: Path) -> None:
    manifest = _read_manifest(out)
    if manifest is None:
        raise SystemExit(f"refusing to capture: {out} holds no manifest.json to append to")
    names = _real_names()
    _preflight_real(out, manifest, names)
    with tempfile.TemporaryDirectory(dir=out, prefix=".staging-") as stage_dir:
        stage = Path(stage_dir)
        manifest["artifacts"] = [*manifest["artifacts"], *_real_artifacts(stage, names)]
        _write_staged_manifest(stage, manifest)
        try:
            _publish(stage, out, list(names.values()))
        except BaseException:
            for name in names.values():  # preflight proved these were absent: a retry is allowed
                (out / name).unlink(missing_ok=True)
            raise
    _report(list(names.values()))


def regenerate_synthetic(out: Path) -> None:
    # NOTE: masked CSV/Parquet output is intentionally NOT frozen here -- the
    # engine never reads its own masked output back, so there is no decoy-owned
    # reader to regress (freezing it would only re-test pandas/pyarrow).
    # Plan YAML (plan_from_yaml) and Profile JSON (profile_from_json) have real
    # cross-version readers but are in-process artifacts today; add them here
    # once the platform persists plans/profiles to disk for cross-version reuse.
    frozen = _frozen_v2_bytes()
    _admit_synthetic_destination(out)  # every refusal comes before the first write
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out, prefix=".staging-") as stage_dir:
        stage = Path(stage_dir)
        (stage / _SYNTHETIC_NAMES["decoy-vault/v2"]).write_bytes(frozen)
        manifest = {**_MANIFEST_HEADER, "artifacts": _synthetic_artifacts(stage)}
        _write_staged_manifest(stage, manifest)
        _publish(stage, out, list(_SYNTHETIC_NAMES.values()))
    _report(list(_SYNTHETIC_NAMES.values()))


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--real", action="store_true", help="append real, version-named artifacts")
    parser.add_argument(
        "--out", type=Path, default=None, help="corpus directory (default: this one)"
    )
    args = parser.parse_args(argv)
    out = (args.out or HERE).resolve()
    (capture_real if args.real else regenerate_synthetic)(out)


if __name__ == "__main__":
    main()
