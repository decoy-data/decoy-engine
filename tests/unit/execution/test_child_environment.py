"""The child of an isolated run gets the variables of one table, and those that its job names."""

from __future__ import annotations

import json
import subprocess
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, ClassVar

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.config import PipelineConfig
from decoy_engine.execution import run_pipeline, run_pipeline_isolated
from decoy_engine.execution.isolated._environment import ALWAYS, PASSED_ON, child_environment
from tests.unit.execution.test_isolated_run import _ENGINE_VERSION, _mask_config, _mask_sources

MARKER = "SERVICE_TOKEN_OF_THE_PARENT"
CREDENTIALS = (
    MARKER,
    "AWS_ACCESS_KEY_ID",
    "AWS_SECRET_ACCESS_KEY",
    "GOOGLE_APPLICATION_CREDENTIALS",
    "VAULT_TOKEN",
    "PGPASSWORD",
    "DECOY_PACK_SIGNING_KEY",
    "DECOY_SFTP_KNOWN_HOSTS",
    "DECOY_CUSTOM_PROVIDERS_DIR",
)


def _seen_by_the_child(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    seen: dict[str, str] = {}
    real_popen = subprocess.Popen

    def spy(*args: Any, **kwargs: Any) -> Any:
        seen.update(kwargs["env"])
        return real_popen(*args, **kwargs)

    monkeypatch.setattr("decoy_engine.execution._isolated_run.subprocess.Popen", spy)
    return seen


def test_the_child_gets_no_variable_that_the_job_does_not_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in CREDENTIALS:
        monkeypatch.setenv(name, "of-the-parent")
    monkeypatch.setenv("LC_ALL", "C.UTF-8")
    monkeypatch.setenv("TZ", "America/Chicago")
    seen = _seen_by_the_child(monkeypatch)
    config, sources = _mask_config(tmp_path, n_cols=1), _mask_sources(tmp_path, 10, 1)
    result = run_pipeline_isolated(config, sources, engine_version=_ENGINE_VERSION)
    assert result.outcome == "completed"
    assert not set(CREDENTIALS) & set(seen)
    assert (seen["LC_ALL"], seen["TZ"]) == ("C.UTF-8", "America/Chicago")
    # The parent adds the memory and thread limits and the marker of a child.
    added = ("OMP_", "MKL_", "OPENBLAS_NUM_", "MALLOC_ARENA_", "ARROW_DEFAULT_", "DECOY_INSIDE_")
    left = {name for name in seen if not name.startswith(added)}
    assert left <= set(PASSED_ON[ALWAYS])


def test_the_child_gets_the_variable_of_the_mask_secret(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MY_MASK_SECRET", "ab" * 32)
    monkeypatch.setenv(MARKER, "of-the-parent")
    config, sources = _mask_config(tmp_path, n_cols=1), _mask_sources(tmp_path, 10, 1)
    config["global_settings"]["mask_secret_ref"] = "env:MY_MASK_SECRET?encoding=hex"
    config["tables"][0]["columns"][0] |= {"strategy": "hash", "namespace": "n"}
    seen = _seen_by_the_child(monkeypatch)
    isolated = run_pipeline_isolated(config, sources, engine_version=_ENGINE_VERSION)
    here = run_pipeline(config, sources, engine_version=_ENGINE_VERSION)
    assert isolated.outputs is not None
    assert isolated.outputs["customers"]["col0"] == here.outputs["customers"]["col0"]
    assert "MY_MASK_SECRET" in seen and MARKER not in seen


class _Store(BaseHTTPRequestHandler):
    """One Parquet object, served as S3 and as Google Cloud Storage serve it."""

    data = b""
    seen: ClassVar[list[str]] = []

    def log_message(self, *args: Any) -> None:
        pass

    def _answer(self) -> None:
        self.seen.append(self.headers.get("Authorization", ""))
        body, headers = self.data, {"ETag": '"one"'}
        about = "/storage/v1/b/" in self.path and "alt=media" not in self.path
        if about:
            size = str(len(self.data))
            body = json.dumps({"name": "in.parquet", "size": size, "generation": "1"}).encode()
            headers = {"Content-Type": "application/json"}
        asked = None if about else self.headers.get("Range")
        if asked:
            first, last = (int(part) for part in asked.removeprefix("bytes=").split("-"))
            body = self.data[first : last + 1]
            headers["Content-Range"] = f"bytes {first}-{last}/{len(self.data)}"
        self.send_response(206 if asked else 200)
        for name, value in {**headers, "Content-Length": str(len(body))}.items():
            self.send_header(name, value)
        self.end_headers()
        if self.command == "GET":
            self.wfile.write(body)

    do_GET = do_HEAD = _answer  # noqa: N815


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """The address of a local store; nothing of this machine's own sign-in is used."""
    for name in CREDENTIALS:
        monkeypatch.setenv(name, "of-the-parent")
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setattr(_Store, "seen", [])
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Store)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def _cloud_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    """A job with this source, and the table that the caller hands over."""
    config, sources = _mask_config(tmp_path, n_cols=1), _mask_sources(tmp_path, 10, 1)
    held = pa.BufferOutputStream()
    pq.write_table(sources["customers"], held)
    monkeypatch.setattr(_Store, "data", held.getvalue().to_pybytes())
    raw = {**config, "sources": {"customers": source}}
    return PipelineConfig.model_validate(raw).model_dump(), sources


def _s3(address: str) -> dict[str, Any]:
    return {
        "type": "s3",
        "bucket": "store",
        "key": "in.parquet",
        "format": "parquet",
        "region": "us-east-1",
        "endpoint_url": address,
    }


def test_the_child_of_a_job_with_an_s3_source_signs_its_requests(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: str
) -> None:
    pytest.importorskip("boto3")
    before: list[int] = []
    config, sources = _cloud_job(tmp_path, monkeypatch, _s3(store))
    seen = _seen_by_the_child(monkeypatch)
    result = run_pipeline_isolated(
        config,
        sources,
        engine_version=_ENGINE_VERSION,
        on_spawn=lambda pid: before.append(len(_Store.seen)),
    )
    assert (result.outcome, result.error) == ("completed", None)
    of_the_child = _Store.seen[before[0] :]
    assert of_the_child and all(a.startswith("AWS4-HMAC-SHA256") for a in of_the_child)
    assert {name for name in CREDENTIALS if name in seen} == {
        "AWS_ACCESS_KEY_ID",
        "AWS_SECRET_ACCESS_KEY",
    }


def test_the_child_signs_with_the_older_credentials_file_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: str
) -> None:
    pytest.importorskip("boto3")
    for name in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"):
        monkeypatch.delenv(name)
    for name in ("AWS_CONFIG_FILE", "AWS_SHARED_CREDENTIALS_FILE"):
        monkeypatch.setenv(name, str(tmp_path / "none"))
    file = tmp_path / "boto.cfg"
    file.write_text("[Credentials]\naws_access_key_id = id\naws_secret_access_key = key\n")
    monkeypatch.setenv("BOTO_CONFIG", str(file))
    config, sources = _cloud_job(tmp_path, monkeypatch, _s3(store))
    result = run_pipeline_isolated(config, sources, engine_version=_ENGINE_VERSION)
    assert (result.outcome, result.error) == ("completed", None)


def test_the_child_of_a_job_with_a_gcs_source_reaches_the_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: str
) -> None:
    pytest.importorskip("google.cloud.storage")
    monkeypatch.setenv("STORAGE_EMULATOR_HOST", store)
    place = {"type": "gcs", "bucket": "store", "object": "in.parquet", "format": "parquet"}
    before: list[int] = []
    config, sources = _cloud_job(tmp_path, monkeypatch, place)
    seen = _seen_by_the_child(monkeypatch)
    result = run_pipeline_isolated(
        config,
        sources,
        engine_version=_ENGINE_VERSION,
        on_spawn=lambda pid: before.append(len(_Store.seen)),
    )
    assert (result.outcome, result.error) == ("completed", None)
    assert _Store.seen[before[0] :]
    assert {name for name in CREDENTIALS if name in seen} == {"GOOGLE_APPLICATION_CREDENTIALS"}


def test_a_cloud_target_gives_the_child_no_credential(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: str
) -> None:
    """The same job with a local file as its source: the parent publishes."""
    config, sources = _mask_config(tmp_path, n_cols=1), _mask_sources(tmp_path, 10, 1)
    place = {**_s3(store), "key": "out.parquet", "credentials_ref": f"env:{MARKER}"}
    raw = {**config, "targets": {"customers": place}}
    seen = _seen_by_the_child(monkeypatch)
    result = run_pipeline_isolated(
        PipelineConfig.model_validate(raw).model_dump(), sources, engine_version=_ENGINE_VERSION
    )
    assert (result.outcome, result.error) == ("completed", None)
    assert not [name for name in seen if name in CREDENTIALS or name.startswith("AWS_")]


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ({"type": "file", "path": "in.parquet"}, set()),
        ({"type": "s3"}, {"AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"}),
        ({"type": "gcs"}, {"GOOGLE_APPLICATION_CREDENTIALS"}),
        (
            {"type": "gcs", "credentials_ref": f"env:{MARKER}"},
            {"GOOGLE_APPLICATION_CREDENTIALS", MARKER},
        ),
        ({"type": "file", "credentials_ref": f"env:{MARKER}"}, {MARKER}),
        ({"type": "file", "credentials_ref": f"ENV:{MARKER}"}, {MARKER}),
        ({"type": "file", "credentials_ref": f"other:{MARKER}"}, set()),
        ({"type": "file", "credentials_ref": MARKER}, set()),
        ({"type": "file", "path": f"env:{MARKER}"}, set()),
        (None, set()),
    ],
)
def test_a_source_adds_the_variables_of_its_client(
    monkeypatch: pytest.MonkeyPatch, source: Any, expected: set[str]
) -> None:
    for name in CREDENTIALS:
        monkeypatch.setenv(name, "of-the-parent")
    passed = child_environment({"sources": {"t": source}})
    assert set(CREDENTIALS) & set(passed) == expected


SERVICES = (
    "PYTHON_SERVICE_TOKEN",
    "PYTHONANYWHERE_TOKEN",
    "LC_SECRET",
    "LD_SECRET",
    "MALLOC_SECRET",
    "ARROW_FLIGHT_TOKEN",
    "DECOY_SERVICE_TOKEN",
    "BOTO_TOKEN",
    "GOOGLE_API_KEY",
    "GOOGLE_CLIENT_SECRET",
    "GOOGLE_CLOUD_API_KEY",
    "GOOGLE_AUTH_SECRET",
    "CLOUDSDK_AUTH_ACCESS_TOKEN",
    "GCE_METADATA_SECRET",
)


@pytest.mark.parametrize("kind", ["file", "s3", "gcs"])
def test_a_secret_whose_name_starts_like_a_listed_one_stays_in_the_parent(
    monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    for name in (*SERVICES, "AWS_SESSION_TOKEN"):
        monkeypatch.setenv(name, "of-the-parent")
    passed = child_environment({"sources": {"t": {"type": kind}}})
    assert not set(SERVICES) & set(passed)
    assert ("AWS_SESSION_TOKEN" in passed) is (kind == "s3")


@pytest.mark.parametrize(
    ("name", "kind"), [("NETRC", "gcs"), ("BOTO_EXPERIMENTAL__ADD_PROXY_HOST_HEADER", "s3")]
)
def test_a_setting_that_a_client_reads_on_the_way_goes_along(
    monkeypatch: pytest.MonkeyPatch, name: str, kind: str
) -> None:
    monkeypatch.setenv(name, "set")
    given = [
        k
        for k in ("file", "s3", "gcs")
        if name in child_environment({"sources": {"t": {"type": k}}})
    ]
    assert given == [kind]


def test_a_mask_secret_reference_is_read_as_the_run_reads_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(MARKER, "ab" * 32)
    config = {"global_settings": {"mask_secret_ref": f"ENV:{MARKER}?encoding=hex"}}
    assert MARKER in child_environment(config)


@pytest.mark.parametrize(
    ("settings", "passed"),
    [
        ({}, False),
        ({"post_scan": {"integrity": True}}, False),
        ({"post_scan": {"integrity": True, "detectors": ["regex", "ner"]}}, False),
        ({"post_scan": {"integrity": True, "detectors": ["regex", "classifier"]}}, True),
        ({"global_settings": {"mask_secret_ref": "env:"}}, False),
        ({"global_settings": {"mask_secret_ref": "file:/DECOY_PACK_SIGNING_KEY"}}, False),
    ],
)
def test_the_key_of_a_model_pack_goes_along_when_the_job_loads_one(
    monkeypatch: pytest.MonkeyPatch, settings: dict[str, Any], passed: bool
) -> None:
    monkeypatch.setenv("DECOY_PACK_SIGNING_KEY", "ab" * 32)
    assert ("DECOY_PACK_SIGNING_KEY" in child_environment(settings)) is passed
    monkeypatch.delenv("DECOY_PACK_SIGNING_KEY")
    assert "DECOY_PACK_SIGNING_KEY" not in child_environment(settings)
