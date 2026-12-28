"""Sentry: the `text_redact` options are read from a config mapping in one resolver only.

A second reader would decide for itself what a refused value means. This scan covers every function
under `src/decoy_engine` that reads `token`, `label_token`, `detectors` or `ner` by key, whether or
not it names a strategy. Each one is listed here with its number of reads of each key, so a new
reader, and a new read inside a listed one, both fail. The `ner` key has its own resolver
(`detection.ner.resolve_column_ner`).

The key names come from the one option list, and the scan is shared with
`test_strategy_option_readers.py`. The reader lists answer different questions: that sentry says
which strategies a module belongs to, for the keys it may read; this one counts the reads of each
function, so a second resolver fails even when it reads a listed key.
"""

from __future__ import annotations

import ast
from collections import Counter
from pathlib import Path

from decoy_engine.transforms.option_lists import STRATEGY_OPTION_KEYS
from tests.sentry._keyed_reads import keyed_reads

SRC = Path(__file__).resolve().parents[2] / "src" / "decoy_engine"
VALUE_KEYS = tuple(key for key in STRATEGY_OPTION_KEYS["text_redact"].keys if key != "ner")

# The `text_redact` rule and its one resolver.
TEXT_REDACT_READERS = {
    ("transforms/text_options/_rule.py", "text_redact_option_finding"): {
        "token": 1,
        "label_token": 1,
        "detectors": 1,
    },
    ("execution/_strategies/_text_redact.py", "checked_options"): {
        "token": 1,
        "label_token": 1,
        "detectors": 1,
    },
}
# Readers of the same key names for `text_mask`, span results and scan settings.
OTHER_READERS = {
    ("config/_post_scan.py", "_omit_defaults"): {"detectors": 2},
    ("config/_post_scan.py", "post_scan_model_setting"): {"detectors": 1},
    ("detection/name_hints/loader.py", "_read_detector_file"): {"detectors": 1},
    ("execution/_strategies/_text_mask.py", "run"): {"token": 1, "detectors": 1},
    ("execution/native/_operator_params.py", "resolve_operator_params"): {
        "token": 1,
        "detectors": 1,
    },
    ("execution/native/_text_mask_native_fpe.py", "mask_cell_hybrid"): {"token": 1},
    ("execution/out_of_core/_mask_group_c.py", "_text_mask_array"): {"token": 1, "detectors": 1},
    ("execution/out_of_core/_text_mask_native.py", "_resolve_config"): {
        "token": 1,
        "detectors": 1,
    },
    ("plan/checks/_ner_models.py", "_ner_model_of"): {"detectors": 1},
    ("plan/checks/_text_mask_strategy.py", "_check_column"): {"detectors": 1},
    # Judges coverage, masks nothing; the shared option reader of issue 88 (slice 3) replaces it.
    ("plan/column_access/_retention.py", "_spans_cover"): {"detectors": 1},
    ("profiling/pre_scan/_check.py", "_effective_detectors"): {"detectors": 1},
    ("profiling/scan_diff.py", "diff_scan_documents"): {"detectors": 2},
    ("transforms/text_mask.py", "_mask_span"): {"token": 3},
    ("transforms/text_mask.py", "mask_cell_with_spans"): {"token": 1},
    ("verification/postmask/_model_findings.py", "post_scan_detectors"): {"detectors": 1},
}
# `ner` readers: each runs after the resolver or the plan check, on a value the rule accepts.
NER_READERS = {
    ("transforms/text_options/_rule.py", "text_redact_option_finding"),
    ("transforms/text_options/_rule.py", "text_mask_option_finding"),
    ("execution/_strategies/_ner_config.py", "resolve_ner_config"),
    ("execution/_strategies/nested/_handler.py", "_child_ner_version"),
    ("execution/native/_operator_config_rejections.py", "text_redact_config_rejection"),
    ("execution/native/_operator_config_rejections.py", "text_mask_config_rejection"),
    ("plan/_seed_envelope.py", "_build_seed_envelope"),
    ("plan/_checks.py", "_check_ner_available_for_strategy"),
    ("plan/checks/_ner_models.py", "run_ner_models"),
    ("verification/postmask/_model_findings.py", "_ner_on"),
    ("validation/starter_review.py", "_place"),
}


def _key_reads(fn: ast.AST) -> Counter[str]:
    keys = (key for _, key in keyed_reads(fn) if isinstance(key, ast.Constant))
    return Counter(key.value for key in keys if key.value in (*VALUE_KEYS, "ner"))


def option_reads(root: Path = SRC) -> dict[tuple[str, str], Counter[str]]:
    """`(module, function) -> reads of each option key`."""
    found: dict[tuple[str, str], Counter[str]] = {}
    for path in sorted(root.rglob("*.py")):
        for fn in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(fn, ast.FunctionDef | ast.AsyncFunctionDef) and (reads := _key_reads(fn)):
                found[(path.relative_to(root).as_posix(), fn.name)] = reads
    return found


def test_the_value_options_are_read_by_the_listed_functions_only() -> None:
    readers = {
        site: {key: reads[key] for key in VALUE_KEYS if reads[key]}
        for site, reads in option_reads().items()
    }
    assert {s: r for s, r in readers.items() if r} == TEXT_REDACT_READERS | OTHER_READERS


def test_every_ner_reader_is_listed() -> None:
    readers = {site for site, reads in option_reads().items() if reads["ner"]}
    assert readers == NER_READERS


def test_the_scan_sees_a_reader_that_names_no_strategy(tmp_path: Path) -> None:
    (tmp_path / "m.py").write_text(
        "def helper(cfg):\n    return cfg.get('token'), cfg['detectors']\n", encoding="utf-8"
    )
    assert option_reads(tmp_path) == {("m.py", "helper"): {"token": 1, "detectors": 1}}
