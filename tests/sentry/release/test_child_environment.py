"""Every environment name that the engine or its native crate reads has a place: the child of an
isolated run gets it (`PASSED_ON`), the job names it, or `KEPT_BACK` says why the child lives without.

The read sites are those of `test_env_names`, with names of every spelling. Known limit: a name read
from a mapping that is not called `environ` is not seen (`secret_providers/vault.py` does that; its
client is built by the caller, and a child has the `env` and `file` schemes only).
"""

from __future__ import annotations

import ast
import importlib.util
import re
from pathlib import Path
from typing import get_args

import pytest

from decoy_engine.config import GCSSource, S3Source
from decoy_engine.execution.isolated._environment import ALWAYS, PASSED_ON, _is_passed_on
from tests.sentry.release.test_env_names import ROOT, _ident, _read_keys, source_names

KEPT_BACK = {
    "DECOY_CUSTOM_PROVIDERS_DIR": "`load_custom_providers` is a call of the caller, in the parent",
    "DECOY_SFTP_KNOWN_HOSTS": "the parent opens the connectors",
    "DECOY_INSIDE_ISOLATED_WORKER": "the parent sets it for each child",
    "DECOY_PACK_SIGNING_KEY": "a secret: only a job that loads a model pack gets it",
    "DECOY_ENGINE_NATIVE_FORCE_PANIC_IN_DETACH": "a switch of the native tests",
    "DECOY_ENGINE_NATIVE_FORCE_PANIC_IN_WORKER": "a switch of the native tests",
}
_NAME = re.compile(r"[A-Z][A-Z0-9_]+")


def _python_reads() -> set[str]:
    trees = [
        ast.parse(path.read_text(encoding="utf-8"))
        for path in (ROOT / "src" / "decoy_engine").rglob("*.py")
    ]
    constants = {
        target.id: node.value.value
        for tree in trees
        for node in tree.body
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant)
        for target in node.targets
        if isinstance(target, ast.Name) and isinstance(node.value.value, str)
    }
    found = set()
    for tree in trees:
        for key in _read_keys(tree):
            name = key.value if isinstance(key, ast.Constant) else constants.get(_ident(key) or "")
            if isinstance(name, str) and _NAME.fullmatch(name):
                found.add(name)
    return found


def test_every_name_that_the_code_reads_has_a_place() -> None:
    names = _python_reads() | source_names()
    assert {"TMPDIR", "DECOY_ML_DISABLED", "DECOY_NATIVE_MASK_THREAD_KNEE"} <= names
    # Read through a mapping of their own flag policy, in the client that the caller builds.
    names -= {name for name in names if name.startswith("VAULT_")}
    assert sorted(n for n in names if not _is_passed_on(n) and n not in KEPT_BACK) == []


def test_no_name_is_listed_twice_or_without_a_reader() -> None:
    assert not [name for name in KEPT_BACK if _is_passed_on(name)]
    assert set(KEPT_BACK) <= source_names()
    listed = {name for name in PASSED_ON[ALWAYS] if name.startswith("DECOY_")}
    assert listed <= source_names()


def test_each_entry_has_a_reason() -> None:
    reasons = [*KEPT_BACK.values()]
    for rows in PASSED_ON.values():
        reasons += rows.values()
    assert all(len(reason) > 5 for reason in reasons)


def test_each_cloud_source_has_its_rows() -> None:
    kinds = {get_args(s.model_fields["type"].annotation)[0] for s in (S3Source, GCSSource)}
    assert set(PASSED_ON) == {ALWAYS, *kinds}


def _library_reads(*places: str) -> set[str]:
    """The variables that the installed library code under `places` reads by a literal name."""
    found = set()
    for place in places:
        spec = importlib.util.find_spec(place)
        assert spec is not None and spec.origin is not None
        origin = Path(spec.origin)
        files = origin.parent.rglob("*.py") if origin.name == "__init__.py" else [origin]
        for path in files:
            for key in _read_keys(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(key, ast.Constant) and isinstance(key.value, str):
                    found.add(key.value)
    return {name for name in found if _NAME.fullmatch(name)}


GOOGLE_LEFT_OUT = {
    "APPENGINE_RUNTIME": "a runtime that Google has shut down",
    "GOOGLE_AUTH_WEBAUTHN_PLUGIN": "a sign-in that asks a person",
}


def test_the_google_client_reads_no_other_name() -> None:
    names = pytest.importorskip("google.auth.environment_vars")
    read = {v for k, v in vars(names).items() if k.isupper() and isinstance(v, str)}
    read |= _library_reads("google.auth", "google.oauth2", "requests.utils", "requests.sessions")
    assert {"GOOGLE_APPLICATION_CREDENTIALS", "NO_GCE_CHECK", "NETRC"} <= read
    # `AWS_*`: a Google sign-in through an AWS identity is not supported in a child.
    read = {name for name in read if not name.startswith("AWS_")} - set(GOOGLE_LEFT_OUT)
    assert sorted(n for n in read if not _is_passed_on(n, "gcs")) == []


def test_the_sign_in_of_the_aws_client_reads_no_other_name() -> None:
    pytest.importorskip("botocore.credentials")
    from botocore.credentials import BotoProvider

    read = _library_reads("botocore.credentials", "botocore.configprovider", "botocore.httpsession")
    read |= {BotoProvider.BOTO_CONFIG_ENV}
    assert "BOTO_EXPERIMENTAL__ADD_PROXY_HOST_HEADER" in read
    read -= {"SSLKEYLOGFILE"}  # writes the keys of each connection to a file, for debugging
    assert sorted(n for n in read if not _is_passed_on(n, "s3")) == []


def test_only_the_names_of_the_aws_client_are_a_group() -> None:
    groups = [name for rows in PASSED_ON.values() for name in rows if "*" in name]
    assert groups == ["AWS_*"]
