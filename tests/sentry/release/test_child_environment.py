"""Every environment name that the engine or its native crate reads has a place: the child of an
isolated run gets it (`PASSED_ON`), the job names it, or `KEPT_BACK` says why the child lives without.

The read sites are those of `test_env_names`, with names of every spelling. Known limit: a name read
from a mapping that is not called `environ` is not seen (`secret_providers/vault.py` does that; its
client is built by the caller, and a child has the `env` and `file` schemes only).
"""

from __future__ import annotations

import ast
import re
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


def test_the_google_client_reads_no_other_name() -> None:
    names = pytest.importorskip("google.auth.environment_vars")
    read = {v for k, v in vars(names).items() if k.isupper() and isinstance(v, str)}
    # A Google sign-in through an AWS identity, and a runtime that Google has shut down.
    left_out = {name for name in read if name.startswith("AWS_")} | {"APPENGINE_RUNTIME"}
    assert "GOOGLE_APPLICATION_CREDENTIALS" in read
    assert sorted(n for n in read - left_out if not _is_passed_on(n, "gcs")) == []
