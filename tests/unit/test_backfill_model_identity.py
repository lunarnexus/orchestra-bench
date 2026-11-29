"""Tests for scripts/backfill_model_identity.py — historical canonical model correction.

The utility may only touch model-related metadata (``details.provenance.model`` and
the ``details.provenance.actual_model`` diagnostic). Scores, evaluation, harness,
timing, and every other field must stay byte-identical, and pre-correction bytes must
be recoverable from backups kept outside the historical run directories.
"""

from __future__ import annotations

import copy
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "backfill_model_identity.py"


def _load_module():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location("backfill_model_identity", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


backfill = _load_module()


def _write_session(path: Path, models: list[str | None]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    for model in models:
        message: dict[str, Any] = {"role": "assistant", "content": [{"type": "text", "text": "ok"}]}
        if model is not None:
            message["responseModel"] = model
        lines.append(json.dumps({"type": "message", "message": message}))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _result_payload(model: str, *, score: float, extra_provenance: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "run_meta": {
            "run_id": "20250101T000000",
            "task_id": "alpha",
            "batch": "smoke",
            "started_at": "2025-01-01T00:00:00+00:00",
            "finished_at": "2025-01-01T00:10:00+00:00",
        },
        "outcome": "pass",
        "score_numeric": score,
        "score_display": f"{round(score)}/100",
        "category_scores": {"functionality": {"available": True, "score_numeric": score}},
        "harness": {"status": "ok", "exit_code": 0, "details": {"duration_s": 12.5}},
        "evaluation": {"status": "ok", "details": {"checks": {"a": True}}},
        "details": {
            "workspace": "/tmp/workspace",
            "orchestra_metrics": {"dispatch": {"accepted": 1}},
            "provenance": {"model": model, "orchestra": True, "notes": "keep me", **(extra_provenance or {})},
        },
    }


def _runs(root: Path) -> list[Path]:
    return [run for run in sorted(root.iterdir()) if run.is_dir() and (run / "result.json").is_file()]


@pytest.fixture()
def results_root(tmp_path: Path) -> Path:
    root = tmp_path / "results"
    root.mkdir()

    cases = {
        # Requested alias with an earlier actual_model marker: the marker must not cause a skip.
        "20250101T000001-alpha": ("vllm/LOADED", 100.0, ["qwen-actual-model"], {"actual_model": {"parent": "stale-marker"}}),
        "20250101T000002-alpha": ("vllm/LOADED:low", 66.0, ["model-b", "model-a"], None),
        "20250101T000003-alpha": ("vllm/LOADED", 50.0, [None], None),
        "20250101T000004-alpha": ("vllm/LOADED", 25.0, None, None),
        # Already-named model: never rewritten, even when transcripts name another model.
        "20250101T000005-alpha": ("lmstudio/qwen/qwen3.8-27b", 75.0, ["some-other-model"], None),
    }
    for name, (model, score, session_models, extra) in cases.items():
        run = root / name
        run.mkdir()
        (run / "result.json").write_text(
            json.dumps(_result_payload(model, score=score, extra_provenance=extra), indent=2),
            encoding="utf-8",
        )
        if session_models is not None:
            _write_session(run / "artifacts" / "pi-sessions" / "parent.jsonl", session_models)
    return root


def _read(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _without_model_paths(payload: dict[str, Any]) -> dict[str, Any]:
    """Drop the only documented model-related paths: the canonical model and its diagnostic."""
    trimmed = copy.deepcopy(payload)
    provenance = (trimmed.get("details") or {}).get("provenance")
    if isinstance(provenance, dict):
        provenance.pop("model", None)
        provenance.pop("actual_model", None)
    return trimmed


def _models(root: Path) -> dict[str, str]:
    return {
        run.name: (_read(run / "result.json").get("details", {}).get("provenance") or {}).get("model", "")
        for run in _runs(root)
    }


def test_dry_run_writes_nothing(results_root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    before = {run.name: (run / "result.json").read_bytes() for run in _runs(results_root)}

    rc = backfill.main(["--results-dir", str(results_root)])
    out = capsys.readouterr().out

    assert rc == 0
    assert "[DRY-RUN]" in out
    assert "Would correct:            3" in out
    assert "Unresolved (retain alias): 1" in out
    assert all((run / "result.json").read_bytes() == before[run.name] for run in _runs(results_root))
    assert not (results_root / backfill.BACKUP_DIR_NAME).exists()


def test_apply_corrects_only_alias_runs(results_root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rc = backfill.main(["--results-dir", str(results_root), "--apply"])
    capsys.readouterr()

    assert rc == 0
    assert _models(results_root) == {
        "20250101T000001-alpha": "qwen-actual-model",
        "20250101T000002-alpha": "multiple: model-a, model-b",
        "20250101T000003-alpha": "unknown",
        # No archived transcripts means no evidence: the requested alias is retained.
        "20250101T000004-alpha": "vllm/LOADED",
        "20250101T000005-alpha": "lmstudio/qwen/qwen3.8-27b",
    }


def test_apply_changes_nothing_but_model_metadata(results_root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    originals = {run.name: _read(run / "result.json") for run in _runs(results_root)}

    backfill.main(["--results-dir", str(results_root), "--apply"])
    capsys.readouterr()

    for run in _runs(results_root):
        current = _read(run / "result.json")
        original = originals[run.name]
        assert _without_model_paths(current) == _without_model_paths(original)
        assert current["score_numeric"] == original["score_numeric"]
        assert current["details"]["provenance"]["notes"] == "keep me"
        assert current["details"]["orchestra_metrics"] == {"dispatch": {"accepted": 1}}


def test_backups_live_outside_run_dirs_and_preserve_original_bytes(results_root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    original = (results_root / "20250101T000001-alpha" / "result.json").read_bytes()
    legacy = results_root / ".model-backups"
    legacy.mkdir()
    (legacy / "20250101T000001-alpha.result.json.bak").write_bytes(b"legacy-original-bytes")

    backfill.main(["--results-dir", str(results_root), "--apply"])
    capsys.readouterr()

    backup = results_root / backfill.BACKUP_DIR_NAME / "20250101T000001-alpha.result.json.bak"
    assert backup.read_bytes() == original
    # Backups from the earlier pass are never clobbered.
    assert (legacy / "20250101T000001-alpha.result.json.bak").read_bytes() == b"legacy-original-bytes"
    # No backup or temp artifacts are left inside historical run directories.
    assert not list(results_root.glob("2025*/*.bak"))
    assert not list(results_root.glob("2025*/.result.json.*"))


def test_rerun_is_idempotent(results_root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    backfill.main(["--results-dir", str(results_root), "--apply"])
    capsys.readouterr()
    after_first = {run.name: (run / "result.json").read_bytes() for run in _runs(results_root)}
    backups = {p.name: p.read_bytes() for p in (results_root / backfill.BACKUP_DIR_NAME).iterdir()}

    backfill.main(["--results-dir", str(results_root), "--apply"])
    out = capsys.readouterr().out

    assert "Would correct:            0" in out
    assert {run.name: (run / "result.json").read_bytes() for run in _runs(results_root)} == after_first
    assert {p.name: p.read_bytes() for p in (results_root / backfill.BACKUP_DIR_NAME).iterdir()} == backups


def test_verify_passes_after_apply_and_detects_other_changes(results_root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    backfill.main(["--results-dir", str(results_root), "--apply"])
    capsys.readouterr()

    assert backfill.main(["--results-dir", str(results_root), "--verify"]) == 0
    out = capsys.readouterr().out
    assert "0 mismatch" in out
    assert "MISMATCH " not in out

    path = results_root / "20250101T000001-alpha" / "result.json"
    payload = _read(path)
    payload["score_numeric"] = 0.0
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    assert backfill.main(["--results-dir", str(results_root), "--verify"]) == 1
    assert "MISMATCH 20250101T000001-alpha" in capsys.readouterr().out
