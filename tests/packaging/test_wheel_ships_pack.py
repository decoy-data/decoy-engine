"""DE-07 regression gate: the built artifacts MUST ship the default ML pack.

Before this fix a clean wheel packaged only ``src/decoy_engine`` and omitted the
pack (which lives under ``docs/v2/ml/packs/lgbm-v1``), so ``classify_fields``
silently returned ``None`` in every real install. The pyproject ``force-include``
copies the pack under the installed package at ``decoy_engine/model_packs/`` and
``classify._default_pack_dir()`` resolves it via ``importlib.resources``.

This test builds BOTH real artifacts (``python -m build`` with no ``--wheel``,
which produces the sdist AND then a wheel FROM that sdist -- the actual PyPI
path) and asserts membership on both, because:
  - a config-only check (does the force-include line exist) would not catch a
    build backend that silently drops the mapping, and
  - the wheel force-include reads ``docs/v2/ml/packs/lgbm-v1`` from the build
    context, so a wheel built from an sdist that omits that path would fail (or
    ship packless) -- the sdist membership is load-bearing and must be gated.

The same build also goes through the shared release rule
(``scripts/release/hygiene_check.py archive``), so neither archive can hold a
path that ``ci/hygiene.toml`` denies or a marker in one of its text files.

Marked ``packaging`` and run only in the dedicated ``packaging-gate`` CI job;
importorskips when the ``build`` frontend is absent (the default loop excludes
the marker AND does not install ``build``).
"""

from __future__ import annotations

import io
import re
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest

pytestmark = pytest.mark.packaging

pytest.importorskip("build", reason="wheel-build frontend not installed (packaging-gate only)")

_REPO_ROOT = Path(__file__).parents[2]
_HYGIENE_CHECK = _REPO_ROOT / "scripts" / "release" / "hygiene_check.py"

#: Files that MUST appear inside the built wheel. Paths are wheel-internal
#: (relative to the archive root), i.e. under the installed ``decoy_engine``.
_REQUIRED_WHEEL_MEMBERS = (
    "decoy_engine/model_packs/lgbm-v1/manifest.json",
    "decoy_engine/model_packs/lgbm-v1/model.joblib",
    "decoy_engine/py.typed",
)

#: Files that MUST appear inside the sdist (suffix match; the tar prepends a
#: ``decoy_engine-<version>/`` root). These are the force-include SOURCE the
#: wheel-from-sdist build depends on -- if the sdist omits them, the PyPI path
#: breaks even though a direct-from-source wheel build would still succeed.
_REQUIRED_SDIST_SUFFIXES = (
    "docs/v2/ml/packs/lgbm-v1/manifest.json",
    "docs/v2/ml/packs/lgbm-v1/model.joblib",
)


def _build_sdist_and_wheel(outdir: Path) -> tuple[Path, Path]:
    """The sdist, then the wheel built from it, as ``(wheel, sdist)``."""
    result = subprocess.run(  # noqa: S603 -- static argv (sys.executable + literals), no untrusted input
        [sys.executable, "-m", "build", "--outdir", str(outdir)],
        cwd=str(_REPO_ROOT),
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, (
        f"full build failed (rc={result.returncode}).\n"
        f"stdout:\n{result.stdout[-2000:]}\n\nstderr:\n{result.stderr[-2000:]}"
    )

    wheels = list(outdir.glob("*.whl"))
    sdists = list(outdir.glob("*.tar.gz"))
    assert len(wheels) == 1, f"expected exactly one wheel, got {wheels}"
    assert len(sdists) == 1, f"expected exactly one sdist, got {sdists}"
    return wheels[0], sdists[0]


def _assert_no_denied_path(*archives: Path) -> None:
    result = subprocess.run(  # noqa: S603 -- static argv plus the paths this test built
        [sys.executable, str(_HYGIENE_CHECK), "archive", *map(str, archives)],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, (
        f"the release hygiene check refused a built archive (rc={result.returncode}).\n"
        f"stdout:\n{result.stdout[-2000:]}\n\nstderr:\n{result.stderr[-2000:]}"
    )


def test_sdist_and_wheel_ship_model_pack_and_py_typed(tmp_path: Path) -> None:
    """The full build (sdist + wheel-from-sdist) ships the pack + py.typed.

    Building without ``--wheel`` exercises the real PyPI path: hatchling builds
    the sdist, then builds the wheel FROM the unpacked sdist. This proves both
    that the sdist carries the force-include source and that the resulting wheel
    contains the pack -- the two properties DE-07 requires ("install/test both
    artifacts").
    """
    wheel_path, sdist_path = _build_sdist_and_wheel(tmp_path)

    # The wheel (built FROM the sdist) must carry the packaged pack + py.typed.
    with zipfile.ZipFile(wheel_path) as wheel:
        wheel_names = set(wheel.namelist())
    missing_wheel = [m for m in _REQUIRED_WHEEL_MEMBERS if m not in wheel_names]
    assert not missing_wheel, (
        f"wheel {wheel_path.name} is missing required members: {missing_wheel}.\n"
        "The [tool.hatch.build.targets.wheel.force-include] mapping or the "
        "py.typed marker regressed; classify_fields would return None in a "
        "real install (DE-07)."
    )

    # The sdist must carry the force-include SOURCE, or wheel-from-sdist breaks.
    with tarfile.open(sdist_path) as sdist:
        sdist_names = sdist.getnames()
    missing_sdist = [
        suffix
        for suffix in _REQUIRED_SDIST_SUFFIXES
        if not any(name.endswith(suffix) for name in sdist_names)
    ]
    assert not missing_sdist, (
        f"sdist {sdist_path.name} is missing the force-include source: {missing_sdist}.\n"
        "A wheel built from this sdist (the PyPI path) would fail or ship packless. "
        "The pack under docs/v2/ml/packs/lgbm-v1 must remain in the sdist."
    )

    # Neither artifact may hold a denied path (ci/hygiene.toml).
    _assert_no_denied_path(wheel_path, sdist_path)

    # hatchling's default selection takes untracked files, so a build from a dirty
    # checkout could publish the property-test DB.
    leaked = sorted(name for name in sdist_names if "/.hypothesis/" in name)
    assert not leaked, (
        f"sdist {sdist_path.name} leaked dev scratch ({len(leaked)} entries, e.g. "
        f"{leaked[:3]}). Check the .gitignore and "
        "[tool.hatch.build.targets.sdist] exclude entries."
    )


# Spelled in parts: the written path would itself be a hit of the rule.
_DENIED_IN_WHEEL = "decoy_engine/.clau" + "de/x"
_DENIED_IN_SDIST = "docs/hand" + "offs/x.md"


@pytest.mark.parametrize(
    ("in_wheel", "in_sdist", "reported"),
    [
        ([_DENIED_IN_WHEEL], [], _DENIED_IN_WHEEL),
        ([], [_DENIED_IN_SDIST], _DENIED_IN_SDIST),
    ],
    ids=["wheel", "sdist"],
)
def test_the_gate_refuses_a_denied_path_in_either_archive(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    in_wheel: list[str],
    in_sdist: list[str],
    reported: str,
) -> None:
    """Runs the gate above on archives that are complete except for one denied member,
    so it fails if the gate stops calling the check or passes it only one archive."""

    def fake_build(outdir: Path) -> tuple[Path, Path]:
        wheel_path = outdir / "decoy_engine-0-py3-none-any.whl"
        with zipfile.ZipFile(wheel_path, "w") as wheel:
            for name in [*_REQUIRED_WHEEL_MEMBERS, *in_wheel]:
                wheel.writestr(name, "")
        sdist_path = outdir / "decoy_engine-0.tar.gz"
        with tarfile.open(sdist_path, "w:gz") as sdist:
            for name in [*_REQUIRED_SDIST_SUFFIXES, *in_sdist]:
                sdist.addfile(tarfile.TarInfo(f"decoy_engine-0/{name}"), io.BytesIO())
        return wheel_path, sdist_path

    monkeypatch.setattr(sys.modules[__name__], "_build_sdist_and_wheel", fake_build)
    with pytest.raises(AssertionError, match=re.escape(f"{reported}: class A path-deny")):
        test_sdist_and_wheel_ship_model_pack_and_py_typed(tmp_path)


def test_wheel_does_not_hard_require_cloud_sdks(tmp_path: Path) -> None:
    """CLI install DX (2026-09-25): boto3/google-cloud-storage must stay
    behind the opt-in `cloud` extra, not resurface as unconditional
    Requires-Dist entries. This was the whole S14-CLOUD-SRC-S3GCS incident in
    reverse: the extras-only model broke production because two decoy-platform
    install sites did a bare `pip install decoy-engine`, so the fix there is
    the Dockerfile/compose lines, not the engine's dependency list -- but a
    silent re-promotion here (someone "fixing" a future fresh-install gap by
    moving them back to [project.dependencies]) would reintroduce the ~40MB
    default-install regression this extra exists to avoid. Read the wheel's
    own METADATA rather than pyproject.toml so this proves what actually
    SHIPS, not just what the source declares.
    """
    result = subprocess.run(  # noqa: S603 -- static argv (sys.executable + literals), no untrusted input
        [sys.executable, "-m", "build", "--wheel", "--outdir", str(tmp_path)],
        cwd=str(_REPO_ROOT),
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, (
        f"wheel build failed (rc={result.returncode}).\n"
        f"stdout:\n{result.stdout[-2000:]}\n\nstderr:\n{result.stderr[-2000:]}"
    )
    wheels = list(tmp_path.glob("*.whl"))
    assert len(wheels) == 1, f"expected exactly one wheel, got {wheels}"

    with zipfile.ZipFile(wheels[0]) as wheel:
        metadata_names = [n for n in wheel.namelist() if n.endswith(".dist-info/METADATA")]
        assert len(metadata_names) == 1, f"expected one METADATA file, found {metadata_names}"
        metadata_text = wheel.read(metadata_names[0]).decode("utf-8")

    requires_dist_lines = [
        line for line in metadata_text.splitlines() if line.startswith("Requires-Dist:")
    ]
    unconditional_cloud = [
        line
        for line in requires_dist_lines
        if ("boto3" in line or "google-cloud-storage" in line) and "extra ==" not in line
    ]
    assert not unconditional_cloud, (
        "boto3/google-cloud-storage must not be unconditional Requires-Dist "
        f"entries (they belong behind the `cloud` extra): {unconditional_cloud}"
    )
    # hatchling renders the marker with single quotes (`extra == 'cloud'`),
    # and the self-referential `gcs = ["decoy-engine[cloud]"]` compat alias
    # expands to the SAME two deps repeated under `extra == 'gcs'` -- so the
    # metadata carries boto3 + google-cloud-storage gated behind `cloud`
    # AND again behind `gcs` (four lines total), never behind nothing.
    gated_cloud = [
        line
        for line in requires_dist_lines
        if ("boto3" in line or "google-cloud-storage" in line)
        and ("extra == 'cloud'" in line or "extra == 'gcs'" in line)
    ]
    assert len(gated_cloud) == 4, (
        "expected boto3 + google-cloud-storage each gated behind both `cloud` "
        f"and its `gcs` compat alias (4 lines): {gated_cloud}"
    )
