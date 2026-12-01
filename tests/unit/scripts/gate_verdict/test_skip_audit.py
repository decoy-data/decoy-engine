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
    return skips.Registry(
        tuple(skips.CoverRow(c, "w:j") for c in cover),
        tuple(skips.SkipRow(r, "never: t", ("any",), "extra") for r in reasons),
        tuple(skips.PendingRow(p, "q") for p in pending),
    )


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
    (out / "branch.junit-expected").write_text(f"{out / xml_name}\n")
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


# --- skips_on: a reason is accepted only on the hosts its row lists --------------------------------

MAC_SKIPS = (
    ("tests/unit/fileaccess/test_denial_kind.py", "openat2 is not available here"),
    (
        "tests/unit/detection_verification/postscan/test_text_fallback_parity.py",
        "longdouble is no wider than a double here",
    ),
    (
        "tests/unit/scripts/test_parallel_tests_support.py",
        "the policy tests are Linux file-access tests",
    ),
)
REGISTRY = Path(__file__).resolve().parents[4] / "ci" / "companion-runs.toml"


def test_a_row_accepts_only_the_hosts_it_lists() -> None:
    roots = [suite(case("tests/x/test_a.py", "t", "no openat2"))]
    row = skips.SkipRow("no openat2", "never: t", ("darwin",), "host")
    scoped = skips.Registry(skips=(row,))
    assert skips.unrun_skips(roots, scoped, platform="darwin").findings == []
    for host in ("linux", "linux2", "win32"):
        assert skips.unrun_skips(roots, scoped, platform=host).findings == [
            "UNRUN-SKIP tests/x/test_a.py::t (no openat2)"
        ]
    anywhere = skips.Registry(skips=(skips.SkipRow("no openat2", "never: t", ("any",), "extra"),))
    assert skips.unrun_skips(roots, anywhere, platform="linux").findings == []


def test_the_real_registry_accepts_the_healthy_mac_skips_and_flags_them_on_linux() -> None:
    registry = skips.load_registry(REGISTRY)
    roots = [suite(*(case(f, "t", r) for f, r in MAC_SKIPS))]
    assert skips.unrun_skips(roots, registry, platform="darwin").findings == []
    assert len(skips.unrun_skips(roots, registry, platform="linux").findings) == len(MAC_SKIPS)


def test_the_real_registry_lists_the_vault_skip_everywhere_and_the_dp_skip_off_linux() -> None:
    registry = skips.load_registry(REGISTRY)
    vault = suite(
        case("tests/x/test_a.py", "t", "live Vault not provided (DECOY_TEST_VAULT_ADDR/TOKEN)")
    )
    dp = suite(
        case("tests/x/test_a.py", "t", "requires the certified DP proof-stack; this env is not it")
    )
    for host in ("linux", "darwin"):
        assert skips.unrun_skips([vault], registry, platform=host).findings == []
    assert skips.unrun_skips([dp], registry, platform="darwin").findings == []
    assert len(skips.unrun_skips([dp], registry, platform="linux").findings) == 1


# --- the loader applies the closed schema (finding 4) -------------------------------------------

ROW = '[[skip]]\nreason = "x"\nrunner = "never: y"\nskips_on = ["any"]\nkind = "extra"\n'


@pytest.mark.parametrize(
    "text",
    [
        "schema = 1\nbogus = 1\n",
        "schema = 1\n[[bogus]]\na = 1\n",
        f"schema = 1\n{ROW}\n{ROW}",
        "schema = true\n",
        'schema = "1"\n',
        "schema = 1.0\n",
        'schema = 1\n[[skip]]\nreason = "x"\nrunner = "never: y"\n',
        'schema = 1\n[[skip]]\nreason = "x"\nrunner = "never: y"\nskips_on = []\nkind = "extra"\n',
        'schema = 1\n[[skip]]\nreason = "x"\nrunner = "never: y"\nskips_on = ["mac"]\nkind = "host"\n',
        'schema = 1\n[[skip]]\nreason = "x"\nrunner = "never: y"\nskips_on = ["any"]\nkind = "host"\n',
        'schema = 1\n[[skip]]\nreason = "x"\nrunner = "never: y"\nskips_on = ["linux"]\nkind = "extra"\n',
        'schema = 1\n[[skip]]\nreason = "x"\nrunner = "never: y"\nskips_on = ["any"]\nkind = "other"\n',
        ROW.replace('["any"]', '["any"]\nextra = "z"'),
        ROW.replace('["any"]', '["darwin", "any"]').replace("extra", "host"),
        ROW + "tests = []\n",
        ROW.replace("extra", "host").replace('["any"]', '["darwin"]') + 'tests = ["tests/x"]\n',
    ],
)
def test_the_loader_refuses_what_the_sentry_refuses(tmp_path: Path, text: str) -> None:
    path = tmp_path / "r.toml"
    path.write_text(text)
    with pytest.raises(skips.RegistryError):
        skips.load_registry(path)


def test_the_loader_reads_skips_on(tmp_path: Path) -> None:
    path = tmp_path / "r.toml"
    path.write_text(
        "schema = 1\n" + ROW.replace('["any"]', '["linux", "darwin"]').replace("extra", "host")
    )
    assert skips.load_registry(path).skips == (
        skips.SkipRow("x", "never: y", ("linux", "darwin"), "host"),
    )


# --- every pytest pass that ran must leave its report (finding 3) -------------------------------


def _manifest_out(tmp_path: Path, listed: list[str], present: tuple[str, ...]) -> Path:
    out = tmp_path / "out"
    out.mkdir()
    (out / "meta").write_text("meta\n")
    (out / "branch.steps").write_text("tests\t0\tcmd\n")
    (out / "branch.junit-expected").write_text("".join(f"{out / n}\n" for n in listed))
    for name in present:
        ET.ElementTree(suite()).write(out / name)
    return out


PAR, SER = "branch-tests.xml", "branch-tests-serial.xml"


@pytest.mark.parametrize(
    ("listed", "present", "findings"),
    [
        ([PAR], (), [f"MISSING-REPORT {PAR}"]),
        ([PAR, SER], (PAR,), [f"MISSING-REPORT {SER}"]),
        ([PAR, SER], (SER,), [f"MISSING-REPORT {PAR}"]),
        ([PAR, SER], (), [f"MISSING-REPORT {PAR}", f"MISSING-REPORT {SER}"]),
        ([PAR, SER], (PAR, SER), []),
        ([], (), []),
    ],
)
def test_a_missing_report_of_a_pass_that_ran_is_a_finding(
    tmp_path: Path, listed: list[str], present: tuple[str, ...], findings: list[str]
) -> None:
    out = _manifest_out(tmp_path, listed, present)
    registry = tmp_path / "r.toml"
    registry.write_text("schema = 1\n")
    assert report.main(out, False, registry) == 0
    assert (out / "unrun-skips").read_text().splitlines() == findings


def test_an_unparsable_report_and_a_missing_manifest_are_findings(tmp_path: Path) -> None:
    out = _manifest_out(tmp_path, [PAR], ())
    (out / PAR).write_text("<testsuite")
    registry = tmp_path / "r.toml"
    registry.write_text("schema = 1\n")
    report._skip_audit(out, registry)
    assert (out / "unrun-skips").read_text() == f"BAD-REPORT {PAR}\n"
    (out / "branch.junit-expected").unlink()
    report._skip_audit(out, registry)
    assert "MISSING-REPORT branch.junit-expected" in (out / "unrun-skips").read_text()


def test_an_extra_row_accepts_its_skip_on_a_linux_host_and_a_host_row_refuses_it() -> None:
    registry = skips.load_registry(REGISTRY)
    docker = suite(case("tests/x/test_a.py", "t", "docker unavailable"))
    openat2 = suite(case("tests/x/test_a.py", "t", "openat2 is not available here"))
    for host in ("linux", "darwin"):
        assert skips.unrun_skips([docker], registry, platform=host).findings == []
    assert skips.unrun_skips([openat2], registry, platform="darwin").findings == []
    assert len(skips.unrun_skips([openat2], registry, platform="linux").findings) == 1


def test_an_extra_row_with_tests_accepts_any_skip_reason_under_them() -> None:
    row = skips.SkipRow("docker unavailable", "ci.yml:pg-gate", ("any",), "extra", ("tests/conn",))
    registry = skips.Registry(skips=(row,))
    inside = suite(case("tests/conn/test_a.py", "t", "cannot start postgres container"))
    outside = suite(case("tests/other/test_a.py", "t", "cannot start postgres container"))
    assert skips.unrun_skips([inside], registry, platform="linux").findings == []
    assert len(skips.unrun_skips([outside], registry, platform="linux").findings) == 1


def test_the_loader_reads_tests_on_an_extra_row(tmp_path: Path) -> None:
    path = tmp_path / "r.toml"
    path.write_text("schema = 1\n" + ROW + 'tests = ["tests/a"]\n')
    assert skips.load_registry(path).skips[0].tests == ("tests/a",)


@pytest.mark.parametrize(
    "attrs",
    ['tests="1" skipped="1"', 'tests="2" skipped="0"', 'tests="1" skipped="0"'],
)
def test_a_report_whose_declared_counts_miss_its_cases_is_bad(tmp_path: Path, attrs: str) -> None:
    out = _manifest_out(tmp_path, [PAR], ())
    body = case("tests/x/test_a.py", "t", "r") if attrs.endswith('skipped="0"') else ""
    (out / PAR).write_text(
        f'<testsuites><testsuite name="pytest" {attrs}>{body}</testsuite></testsuites>'
    )
    registry = tmp_path / "r.toml"
    registry.write_text("schema = 1\n")
    report._skip_audit(out, registry)
    assert (out / "unrun-skips").read_text().startswith(f"BAD-REPORT {PAR}")


def test_a_teardown_skip_counted_twice_in_tests_is_fine(tmp_path: Path) -> None:
    # pytest 9 on a passing test whose fixture skips in teardown: tests="2", one testcase.
    out = _manifest_out(tmp_path, [SER], ())
    (out / SER).write_text(
        f'<testsuites><testsuite name="pytest" tests="2" skipped="1">{case("tests/d/t.py", "t", "r")}'
        "</testsuite></testsuites>"
    )
    registry = tmp_path / "r.toml"
    registry.write_text("schema = 1\n")
    report._skip_audit(out, registry)
    assert (out / "unrun-skips").read_text() == "UNRUN-SKIP tests/d/t.py::t (r)\n"


def test_an_empty_pass_and_a_matching_report_are_fine(tmp_path: Path) -> None:
    out = _manifest_out(tmp_path, [PAR, SER], ())
    (out / PAR).write_text(
        '<testsuites><testsuite name="pytest" tests="0" skipped="0"/></testsuites>'
    )
    (out / SER).write_text(
        f'<testsuites><testsuite name="pytest" tests="1" skipped="1">{case("tests/d/t.py", "t", "r")}'
        "</testsuite></testsuites>"
    )
    registry = tmp_path / "r.toml"
    registry.write_text("schema = 1\n")
    report._skip_audit(out, registry)
    assert (out / "unrun-skips").read_text() == "UNRUN-SKIP tests/d/t.py::t (r)\n"
