"""Tests for bench.model_identity — actual model extraction and canonical provenance model."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest

from bench.model_identity import (
    MULTIPLE_PREFIX,
    UNKNOWN,
    _resolve_model_label,
    canonicalize_provenance_model,
    extract_actual_model,
    extract_and_summarize,
    is_requested_alias,
)


def _write_session(path: Path, entries: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for entry in entries:
            fh.write(json.dumps(entry) + "\n")


def _assistant_entry(response_model: str | None = None, role: str = "assistant") -> dict:
    msg: dict = {"role": role, "content": [{"type": "text", "text": "hello"}]}
    if response_model is not None:
        msg["responseModel"] = response_model
    return {"type": "message", "message": msg}


class TestResolveModelLabel:
    def test_empty_set_returns_unknown(self):
        assert _resolve_model_label(set()) == UNKNOWN

    def test_single_model_returns_that_model(self):
        assert _resolve_model_label({"model-a"}) == "model-a"

    def test_multiple_models_returns_explicit_multiple(self):
        result = _resolve_model_label({"model-b", "model-a"})
        assert result == "multiple: model-a, model-b"


class TestExtractActualModel:
    def test_missing_directory_returns_unknown(self):
        result = extract_actual_model(Path("/nonexistent/path"))
        assert result["parent"] == UNKNOWN
        assert "children" not in result

    def test_empty_directory_returns_unknown(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = extract_actual_model(Path(tmp))
            assert result["parent"] == UNKNOWN

    def test_single_parent_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_session(
                root / "session-1.jsonl",
                [_assistant_entry("qwen-7b-w4a16"), _assistant_entry("qwen-7b-w4a16")],
            )
            result = extract_actual_model(root)
            assert result["parent"] == "qwen-7b-w4a16"

    def test_dedup_identical_models(self):
        """Multiple messages with same responseModel dedup to single name."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_session(
                root / "parent.jsonl",
                [_assistant_entry("model-x")] * 10,
            )
            result = extract_actual_model(root)
            assert result["parent"] == "model-x"

    def test_mixed_parent_models(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_session(
                root / "parent.jsonl",
                [_assistant_entry("model-a"), _assistant_entry("model-b")],
            )
            result = extract_actual_model(root)
            assert result["parent"] == "multiple: model-a, model-b"

    def test_child_sessions_separate_from_parent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_session(
                root / "parent.jsonl",
                [_assistant_entry("parent-model")],
            )
            _write_session(
                root / "orchestra-worker-abc-1.jsonl",
                [_assistant_entry("child-model")],
            )
            result = extract_actual_model(root)
            assert result["parent"] == "parent-model"
            assert "child-model" not in result["parent"]
            assert any("child-model" in v for v in result["children"].values())

    def test_child_multiple_models(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_session(
                root / "orchestra-worker-xyz-1.jsonl",
                [_assistant_entry("child-a"), _assistant_entry("child-b")],
            )
            result = extract_actual_model(root)
            # Parent has no model without parent sessions
            assert result["parent"] == UNKNOWN
            child_vals = list(result["children"].values())
            assert any("multiple:" in v for v in child_vals)

    def test_no_response_model_field_returns_unknown(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_session(
                root / "session.jsonl",
                [{"type": "message", "message": {"role": "assistant", "content": "hi"}}],
            )
            result = extract_actual_model(root)
            assert result["parent"] == UNKNOWN

    def test_malformed_json_lines_tolerated(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            root.mkdir(parents=True, exist_ok=True)
            f = root / "session.jsonl"
            f.write_text(
                "not json\n"
                + json.dumps(_assistant_entry("good-model")) + "\n"
                + "{broken\n"
                + json.dumps(_assistant_entry("good-model")) + "\n",
                encoding="utf-8",
            )
            result = extract_actual_model(root)
            assert result["parent"] == "good-model"

    def test_user_role_entries_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_session(
                root / "session.jsonl",
                [_assistant_entry("real-model"), _assistant_entry(None, role="user")],
            )
            # User message with responseModel should NOT count (different role)
            result = extract_actual_model(root)
            assert result["parent"] == "real-model"

    def test_empty_response_model_string_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_session(
                root / "session.jsonl",
                [_assistant_entry(""), _assistant_entry("real-model")],
            )
            result = extract_actual_model(root)
            assert result["parent"] == "real-model"


class TestExtractAndSummarize:
    def test_no_pi_sessions_dir_returns_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            assert extract_and_summarize(tmp) is None

    def test_no_evidence_returns_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            sessions = Path(tmp) / "artifacts" / "pi-sessions"
            sessions.mkdir(parents=True)
            _write_session(sessions / "s.jsonl", [_assistant_entry(None)])
            assert extract_and_summarize(tmp) is None

    def test_valid_extraction(self):
        with tempfile.TemporaryDirectory() as tmp:
            sessions = Path(tmp) / "artifacts" / "pi-sessions"
            _write_session(sessions / "parent.jsonl", [_assistant_entry("model-z")])
            result = extract_and_summarize(tmp)
            assert result is not None
            assert result["parent"] == "model-z"


class TestIsRequestedAlias:
    """Only the LOADED placeholder alias is resolvable, never a real model name."""

    @pytest.mark.parametrize(
        "value",
        ["LOADED", "vllm/LOADED", "harbor-endpoint/LOADED", "vllm/LOADED:low", "vllm/LOADED:"],
    )
    def test_alias_forms(self, value: str) -> None:
        assert is_requested_alias(value) is True

    @pytest.mark.parametrize(
        "value",
        [
            "lmstudio/qwen/qwen3.8-27b",
            "vllm/qwen3.8-27b-w4a16",
            "vllm/MIXED",
            "qwen-loaded-next",
            "",
            "   ",
            None,
            12,
        ],
    )
    def test_non_alias_forms(self, value: object) -> None:
        assert is_requested_alias(value) is False


def _run_with_sessions(root: Path, entries_by_file: dict[str, list[dict]]) -> Path:
    run_dir = root / "run"
    for name, entries in entries_by_file.items():
        _write_session(run_dir / "artifacts" / "pi-sessions" / name, entries)
    run_dir.mkdir(parents=True, exist_ok=True)
    return run_dir


class TestCanonicalizeProvenanceModel:
    """``provenance.model`` is the canonical model field and must name the actual model."""

    def test_alias_replaced_with_single_actual_model(self, tmp_path: Path) -> None:
        run_dir = _run_with_sessions(tmp_path, {"parent.jsonl": [_assistant_entry("qwen-w4a16")]})
        provenance = {"model": "vllm/LOADED", "orchestra": True}

        assert canonicalize_provenance_model(provenance, run_dir) is True
        assert provenance["model"] == "qwen-w4a16"
        # The extraction that justified the rewrite stays as diagnostic evidence.
        assert provenance["actual_model"]["parent"] == "qwen-w4a16"
        # Sibling provenance keys are untouched.
        assert provenance["orchestra"] is True

    def test_bare_alias_replaced(self, tmp_path: Path) -> None:
        run_dir = _run_with_sessions(tmp_path, {"parent.jsonl": [_assistant_entry("qwen-w4a16")]})
        provenance = {"model": "LOADED"}

        assert canonicalize_provenance_model(provenance, run_dir) is True
        assert provenance["model"] == "qwen-w4a16"

    def test_alias_with_effort_suffix_replaced(self, tmp_path: Path) -> None:
        run_dir = _run_with_sessions(tmp_path, {"parent.jsonl": [_assistant_entry("qwen-w4a16")]})
        provenance = {"model": "vllm/LOADED:low"}

        assert canonicalize_provenance_model(provenance, run_dir) is True
        assert provenance["model"] == "qwen-w4a16"

    def test_real_model_name_is_never_rewritten(self, tmp_path: Path) -> None:
        """Evidence must not overwrite an already-named model field."""
        run_dir = _run_with_sessions(tmp_path, {"parent.jsonl": [_assistant_entry("qwen-w4a16")]})
        provenance = {"model": "lmstudio/qwen/qwen3.8-27b"}

        assert canonicalize_provenance_model(provenance, run_dir) is False
        assert provenance["model"] == "lmstudio/qwen/qwen3.8-27b"
        assert "actual_model" not in provenance

    def test_mixed_evidence_becomes_explicit_multiple_label(self, tmp_path: Path) -> None:
        run_dir = _run_with_sessions(
            tmp_path,
            {"parent.jsonl": [_assistant_entry("model-b"), _assistant_entry("model-a")]},
        )
        provenance = {"model": "vllm/LOADED"}

        assert canonicalize_provenance_model(provenance, run_dir) is True
        assert provenance["model"] == f"{MULTIPLE_PREFIX}model-a, model-b"

    def test_sessions_without_response_model_become_explicit_unknown(self, tmp_path: Path) -> None:
        run_dir = _run_with_sessions(tmp_path, {"parent.jsonl": [_assistant_entry(None)]})
        provenance = {"model": "vllm/LOADED"}

        assert canonicalize_provenance_model(provenance, run_dir) is True
        assert provenance["model"] == UNKNOWN

    def test_missing_sessions_retain_requested_alias(self, tmp_path: Path) -> None:
        run_dir = tmp_path / "run"
        run_dir.mkdir()
        provenance = {"model": "vllm/LOADED"}

        assert canonicalize_provenance_model(provenance, run_dir) is False
        assert provenance["model"] == "vllm/LOADED"
        assert "actual_model" not in provenance

    def test_parent_evidence_wins_over_child_models(self, tmp_path: Path) -> None:
        """Child (orchestra-worker) models must never become the canonical model."""
        run_dir = _run_with_sessions(
            tmp_path,
            {
                "parent.jsonl": [_assistant_entry("parent-model")],
                "orchestra-worker-abc-1.jsonl": [_assistant_entry("child-model")],
            },
        )
        provenance = {"model": "vllm/LOADED"}

        assert canonicalize_provenance_model(provenance, run_dir) is True
        assert provenance["model"] == "parent-model"
        assert "child-model" not in provenance["model"]
        assert any("child-model" in value for value in provenance["actual_model"]["children"].values())

    def test_child_only_evidence_never_names_the_parent(self, tmp_path: Path) -> None:
        run_dir = _run_with_sessions(
            tmp_path,
            {"orchestra-worker-abc-1.jsonl": [_assistant_entry("child-model")]},
        )
        provenance = {"model": "vllm/LOADED"}

        assert canonicalize_provenance_model(provenance, run_dir) is False
        assert provenance["model"] == "vllm/LOADED"

    def test_persisted_diagnostic_used_when_sessions_are_gone(self, tmp_path: Path) -> None:
        run_dir = tmp_path / "run"
        run_dir.mkdir()
        provenance = {"model": "vllm/LOADED", "actual_model": {"parent": "previously-recorded-model"}}

        assert canonicalize_provenance_model(provenance, run_dir) is True
        assert provenance["model"] == "previously-recorded-model"

    def test_rerun_is_idempotent(self, tmp_path: Path) -> None:
        run_dir = _run_with_sessions(tmp_path, {"parent.jsonl": [_assistant_entry("qwen-w4a16")]})
        provenance = {"model": "vllm/LOADED"}

        assert canonicalize_provenance_model(provenance, run_dir) is True
        snapshot = json.dumps(provenance, sort_keys=True)
        assert canonicalize_provenance_model(provenance, run_dir) is False
        assert json.dumps(provenance, sort_keys=True) == snapshot


class TestReportingCanonicalModel:
    """``provenance.model`` is authoritative for display; no second model field drives reports."""

    def test_coerce_model_uses_canonical_model_over_launch_alias(self):
        from bench.reporting.queries import _coerce_model
        from bench.result import TaskResult, RunMeta

        result = TaskResult(
            run_meta=RunMeta(run_id="R", task_id="T", batch="B"),
            details={"provenance": {"model": "real-qwen-w4a16"}},
        )
        # bench_run.json keeps the requested launch config, so it still says LOADED.
        launch_provenance = {"model": "vllm/LOADED"}
        assert _coerce_model(result, launch_provenance) == "real-qwen-w4a16"

    def test_coerce_model_falls_back_to_launch_provenance(self):
        from bench.reporting.queries import _coerce_model
        from bench.result import TaskResult, RunMeta

        result = TaskResult(run_meta=RunMeta(run_id="R", task_id="T", batch="B"), details={})
        assert _coerce_model(result, {"model": "vllm/LOADED"}) == "vllm/LOADED"

    def test_coerce_model_shows_explicit_unknown(self):
        from bench.reporting.queries import _coerce_model
        from bench.result import TaskResult, RunMeta

        result = TaskResult(
            run_meta=RunMeta(run_id="R", task_id="T", batch="B"),
            details={"provenance": {"model": UNKNOWN}},
        )
        assert _coerce_model(result, {"model": "vllm/LOADED"}) == UNKNOWN

    def test_coerce_model_ignores_diagnostic_field(self):
        """A stale diagnostic must not override the canonical model field."""
        from bench.reporting.queries import _coerce_model
        from bench.result import TaskResult, RunMeta

        result = TaskResult(
            run_meta=RunMeta(run_id="R", task_id="T", batch="B"),
            details={"provenance": {"model": "canonical-model", "actual_model": {"parent": "stale"}}},
        )
        assert _coerce_model(result, {}) == "canonical-model"

    def test_model_filter_matches_canonical_model(self):
        from bench.reporting.queries import ReportEntry, _matches_field
        from bench.result import RunMeta, TaskResult

        entry = ReportEntry(
            path=Path("/x/result.json"),
            result=TaskResult(run_meta=RunMeta(run_id="R", task_id="T", batch="B")),
            batch="smoke",
            model="real-qwen-w4a16",
            provenance={"model": "real-qwen-w4a16"},
        )
        assert _matches_field(entry, "model", "real-qwen-w4a16") is True
