"""The runtime half of the companion-runs rule: a skip needs a runner (TEST-SPEED G1-rule).

`_gates_skips.unrun_skips` reads the gate's JUnit and reports every skipped case that is under no
cover path and carries no listed reason. Inputs are small hand-written xunit1 documents, the
shape scripts/dev/gates.sh writes."""

from __future__ import annotations

import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

DEV = Path(__file__).resolve().parents[4] / "scripts" / "dev"
sys.path.insert(0, str(DEV))
import _gates_report as report  # noqa: E402
import _gates_skips as skips  # noqa: E402


def case(file: str, name: str, reason: str | None = None, kind: str = "pytest.skip") -> str:
    module = file.removesuffix(".py").replace("/", ".")
    body = f'<skipped type="{kind}" message="{reason}"/>' if reason is not None else ""
    return (
        f'<testcase classname="{module}" name="{name}" file="{file}" time="0.1">{body}</testcase>'
    )


def suite(*cases: str) -> ET.Element:
    xml = f'<testsuites><testsuite name="pytest">{"".join(cases)}</testsuite></testsuites>'
    return ET.fromstring(xml)  # noqa: S314 -- hand-written test input


def reg(
    cover: tuple[str, ...] = (), pending: tuple[str, ...] = (), reasons: tuple[str, ...] = ()
) -> skips.Registry:
    return skips.Registry(cover, pending, frozenset(reasons))


def test_skip_outside_cover_with_unknown_reason_is_a_finding() -> None:
    audit = skips.unrun_skips([suite(case("tests/x/test_a.py", "t", "no runner"))], reg())
    assert audit.findings == ["UNRUN-SKIP tests/x/test_a.py::t (no runner)"]


def test_skip_under_a_cover_dir_file_node_or_glob_passes() -> None:
    roots = [
        suite(
            case("tests/d/test_a.py", "t", "r"),
            case("tests/f/test_b.py", "t", "r"),
            case("tests/n/test_c.py", "t[p]", "r"),
            case("tests/g/test_native_d.py", "t", "r"),
        )
    ]
    cover = ("tests/d", "tests/f/test_b.py", "tests/n/test_c.py::t[p]", "tests/g/*native*.py")
    assert skips.unrun_skips(roots, reg(cover)).findings == []


def test_prefix_is_path_aware() -> None:
    ab, x = (
        case("tests/physical/test_ab.py", "t", "r"),
        case("tests/physical_x/test_a.py", "t", "r"),
    )
    audit = skips.unrun_skips([suite(ab, x)], reg(("tests/physical/test_a.py", "tests/physical")))
    assert audit.findings == ["UNRUN-SKIP tests/physical_x/test_a.py::t (r)"]
    audit = skips.unrun_skips([suite(ab)], reg(("tests/physical/test_a.py",)))
    assert audit.findings == ["UNRUN-SKIP tests/physical/test_ab.py::t (r)"]


def test_listed_reason_passes_and_near_miss_fails() -> None:
    roots = [suite(case("tests/x/test_a.py", "t", "docker unavailable"))]
    assert skips.unrun_skips(roots, reg(reasons=("docker unavailable",))).findings == []
    near = skips.unrun_skips(roots, reg(reasons=("docker unavailablE",)))
    assert len(near.findings) == 1
    assert (
        len(
            skips.unrun_skips(
                [suite(case("tests/x/test_a.py", "t", ""))], reg(reasons=("x",))
            ).findings
        )
        == 1
    )


def test_collection_skip_reason_is_read_from_the_text_tuple() -> None:
    text = "('/w/tests/secret_providers/test_r4.py', 20, \"Skipped: could not import 'hvac': No module named 'hvac'\")"
    xml = (
        '<testsuites><testsuite name="pytest"><testcase classname="" name="tests.secret_providers.test_r4" '
        'file="tests/secret_providers/test_r4.py" time="0.0"><skipped message="collection skipped">'
        + text.replace("&", "&amp;").replace('"', "&quot;")
        + "</skipped></testcase></testsuite></testsuites>"
    )
    root = ET.fromstring(xml)  # noqa: S314
    listed = "could not import 'hvac': No module named 'hvac'"
    assert skips.unrun_skips([root], reg(reasons=(listed,))).findings == []
    found = skips.unrun_skips([root], reg()).findings
    assert found == [f"UNRUN-SKIP tests/secret_providers/test_r4.py ({listed})"]


def test_xfail_is_ignored_and_pending_is_counted() -> None:
    roots = [
        suite(
            case("tests/x/test_a.py", "t", "known", kind="pytest.xfail"),
            case("tests/physical/test_p.py", "t1", "needs the companion"),
            case("tests/physical/test_p.py", "t2", "needs the companion"),
        )
    ]
    audit = skips.unrun_skips(roots, reg(pending=("tests/physical/test_p.py",)))
    assert (
        audit.findings == []
        and audit.pending_cases == 2
        and audit.pending_files == {"tests/physical/test_p.py"}
    )


def test_bad_registry_raises(tmp_path: Path) -> None:
    for text in (None, "not = toml [", "schema = 2\n", 'schema = 1\n[[skip]]\nreason = "x"\n'):
        path = tmp_path / "r.toml"
        path.unlink(missing_ok=True)
        if text is not None:
            path.write_text(text)
        with pytest.raises(skips.RegistryError):
            skips.load_registry(path)


def _out(tmp_path: Path, step: str, xml_name: str, *cases: str) -> Path:
    out = tmp_path / "out"
    out.mkdir()
    (out / "meta").write_text("meta\n")
    (out / "branch.steps").write_text(f"{step}\t0\tcmd\n")
    ET.ElementTree(suite(*cases)).write(out / xml_name)
    return out


def test_no_flag_no_audit(tmp_path: Path) -> None:
    out = _out(tmp_path, "tests", "branch-tests.xml", case("tests/x/test_a.py", "t", "no runner"))
    done = subprocess.run(  # noqa: S603 -- argv is test literals
        [sys.executable, str(DEV / "_gates_report.py"), str(out)], capture_output=True, text=True
    )
    assert done.returncode == 0, done.stderr
    assert "UNRUN" not in done.stdout and not (out / "unrun-skips").exists()


def test_unrun_skip_in_a_serial_or_sentry_junit_is_found(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = _out(
        tmp_path, "sentry", "branch-sentry-serial.xml", case("tests/s/test_a.py", "t", "no runner")
    )
    registry = tmp_path / "r.toml"
    registry.write_text("schema = 1\n")
    assert report.main(out, False, registry) == 0
    assert "UNRUN-SKIP tests/s/test_a.py::t (no runner)" in capsys.readouterr().out
    assert (out / "unrun-skips").read_text() == "UNRUN-SKIP tests/s/test_a.py::t (no runner)\n"
