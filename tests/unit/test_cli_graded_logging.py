"""Regression tests for host-coordinated automatic run logging.

The in-container process only runs the agent phase; grading is initiated by the
host. These tests pin the operator-visible lines for that handoff: the agent
phase must never look like a final ``not_run`` verdict, a blocked or
lifecycle-failed phase must never look like a completion, and the final graded
verdict must be visible without ``--verbose``.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

import bench.cli as bench_cli
from bench.cli import main
from bench.result import EvaluationResult, HarnessResult, RunMeta, TaskResult

TASK_ID = "alpha-run"
CATALOG = {
    "command": ["fake-harness"],
    "env": {},
    "model": "fake-model",
    "agent": "fake-agent",
    "profile": "default",
}


def _patch_container_agent_phase(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    """Pretend we are the in-container agent-phase process for a single task."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("bench.cli._inside_container", lambda: True, raising=False)
    monkeypatch.setattr(
        "bench.cli.load_task",
        lambda task_id, tasks_root: SimpleNamespace(task_id=task_id),
        raising=False,
    )
    monkeypatch.setattr(
        "bench.cli._resolve_catalog_and_harness",
        lambda args: (Path("/bench/orchestra-config/agent-catalog.yaml"), dict(CATALOG)),
        raising=False,
    )
    monkeypatch.setattr("bench.cli.load_runtime_config_summary", lambda: None, raising=False)


def _fake_run_and_grade(
    monkeypatch,  # type: ignore[no-untyped-def]
    *,
    harness: HarnessResult,
    evaluation: EvaluationResult,
    outcome: str,
) -> dict[str, object]:
    seen: dict[str, object] = {}

    def fake_run_and_grade(task, harness_arg, **kwargs):  # type: ignore[no-untyped-def]
        seen["defer_grading"] = kwargs.get("defer_grading")
        return TaskResult(
            run_meta=RunMeta(
                run_id="run-1",
                task_id=task.task_id,
                batch="smoke",
                started_at="2025-01-01T00:00:00Z",
                finished_at="2025-01-01T00:00:01Z",
            ),
            harness=harness,
            evaluation=evaluation,
            outcome=outcome,
            details={"result_json": str(Path("results") / "run-1-alpha-run" / "result.json")},
        )

    monkeypatch.setattr("bench.cli.run_and_grade", fake_run_and_grade, raising=False)
    return seen


def _write_agent_phase_marker(tmp_path: Path, *, ready: bool, reason: str, run_id: str = "run-1", task_id: str = TASK_ID) -> None:
    artifacts = tmp_path / "results" / f"{run_id}-{task_id}" / "artifacts"
    artifacts.mkdir(parents=True, exist_ok=True)
    (artifacts / "agent-phase.json").write_text(
        json.dumps({"ready_to_grade": ready, "reason": reason}), encoding="utf-8"
    )


def _agent_phase_argv(tmp_path: Path) -> list[str]:
    return [
        "run",
        "--auto",
        TASK_ID,
        "--agent-phase",
        "--run-id",
        "run-1",
        "--root",
        str(tmp_path),
        "--tasks-root",
        str(tmp_path / "tasks"),
    ]


def test_agent_phase_ready_reports_grading_pending_not_not_run(tmp_path: Path, monkeypatch, capsys) -> None:  # type: ignore[no-untyped-def]
    """A ready agent phase must say grading is pending, never a final not_run verdict."""
    _patch_container_agent_phase(monkeypatch, tmp_path)
    seen = _fake_run_and_grade(
        monkeypatch,
        harness=HarnessResult(status="ok", exit_code=0),
        evaluation=EvaluationResult(status="not_run", score=""),
        outcome="not_run",
    )
    _write_agent_phase_marker(tmp_path, ready=True, reason="safe_to_grade")

    assert main(_agent_phase_argv(tmp_path)) == 0
    output = capsys.readouterr().out
    assert seen["defer_grading"] is True
    assert "] agent phase: alpha-run complete; grading pending on host" in output
    assert "not_run" not in output
    assert "auto result:" not in output


def test_agent_phase_blocked_gate_is_never_reported_as_complete(tmp_path: Path, monkeypatch, capsys) -> None:  # type: ignore[no-untyped-def]
    """An auto-gate blocked phase must not read as a successful completion."""
    _patch_container_agent_phase(monkeypatch, tmp_path)
    _fake_run_and_grade(
        monkeypatch,
        harness=HarnessResult(status="ok", exit_code=0),
        evaluation=EvaluationResult(status="not_run", score=""),
        outcome="not_run",
    )
    _write_agent_phase_marker(tmp_path, ready=False, reason="children_active_after_parent_exit")

    assert main(_agent_phase_argv(tmp_path)) == 1
    output = capsys.readouterr().out
    assert "agent phase: alpha-run not graded (children_active_after_parent_exit)" in output
    assert "complete" not in output
    assert "grading pending" not in output


def test_agent_phase_lifecycle_failure_is_never_reported_as_complete(tmp_path: Path, monkeypatch, capsys) -> None:  # type: ignore[no-untyped-def]
    """A harness lifecycle failure keeps its reason and never reads as a completion."""
    _patch_container_agent_phase(monkeypatch, tmp_path)
    _fake_run_and_grade(
        monkeypatch,
        harness=HarnessResult(status="lifecycle_failed", exit_code=None, error="harness exited 137"),
        evaluation=EvaluationResult(status="not_run", score=""),
        outcome="error",
    )
    _write_agent_phase_marker(tmp_path, ready=False, reason="harness exited 137")

    assert main(_agent_phase_argv(tmp_path)) == 1
    output = capsys.readouterr().out
    assert "agent phase: alpha-run not graded (harness exited 137)" in output
    assert "reason: harness exited 137" in output
    assert "complete" not in output


def test_agent_phase_without_marker_is_never_reported_as_complete(tmp_path: Path, monkeypatch, capsys) -> None:  # type: ignore[no-untyped-def]
    """No marker means the agent phase never reached a gradeable state."""
    _patch_container_agent_phase(monkeypatch, tmp_path)
    _fake_run_and_grade(
        monkeypatch,
        harness=HarnessResult(status="ok", exit_code=0),
        evaluation=EvaluationResult(status="not_run", score=""),
        outcome="not_run",
    )

    assert main(_agent_phase_argv(tmp_path)) == 1
    output = capsys.readouterr().out
    assert "not graded" in output
    assert "complete" not in output
    assert "grading pending" not in output


def _host_grading_args(tmp_path: Path) -> SimpleNamespace:
    return SimpleNamespace(root=tmp_path, tasks_root=tmp_path / "tasks", verbose=False)


def _prepare_gradable_run(tmp_path: Path, *, task_id: str = "alpha") -> Path:
    run_dir = tmp_path / "results" / "20250101T010203-alpha"
    (run_dir / "artifacts").mkdir(parents=True)
    (run_dir / "artifacts" / "agent-phase.json").write_text(
        json.dumps({"ready_to_grade": True, "reason": "safe_to_grade"}), encoding="utf-8"
    )
    (run_dir / "result.json").write_text(json.dumps({"outcome": "not_run"}), encoding="utf-8")
    return run_dir


def _patch_host_grading(monkeypatch, grade_rc: int) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr("bench.cli.container_exec", lambda *a, **k: subprocess.CompletedProcess(list(a[0]), 0, stdout="", stderr=""), raising=False)
    monkeypatch.setattr("bench.cli._run_docker", lambda *a, **k: subprocess.CompletedProcess(list(a[0]), 0, stdout="", stderr=""), raising=False)
    monkeypatch.setattr(
        "bench.cli._grade_run_in_container",
        lambda run_id, task_id, *, verbose=False: grade_rc,
        raising=False,
    )


def test_host_grading_prints_final_outcome_without_verbose(tmp_path: Path, monkeypatch, capsys) -> None:  # type: ignore[no-untyped-def]
    """The graded verdict must be visible in the default host output."""
    run_dir = _prepare_gradable_run(tmp_path)

    def fake_load_task(task_id, tasks_root):  # type: ignore[no-untyped-def]
        return SimpleNamespace(task_id=task_id, evaluate_path=tmp_path / "tasks" / task_id / "evaluate")

    def grade(run_id, task_id, *, verbose=False):
        assert verbose is False
        (run_dir / "result.json").write_text(
            json.dumps(
                {
                    "outcome": "pass",
                    "score_numeric": 100.0,
                    "score_display": "100/100",
                    "evaluation": {"status": "ok"},
                }
            ),
            encoding="utf-8",
        )
        return 0

    monkeypatch.setattr("bench.cli.load_task", fake_load_task, raising=False)
    _patch_host_grading(monkeypatch, 0)
    monkeypatch.setattr("bench.cli._grade_run_in_container", grade, raising=False)

    assert bench_cli._host_initiated_grading(_host_grading_args(tmp_path), "20250101T010203", 0, task_id="alpha") == 0
    output = capsys.readouterr().out
    assert "] grading: alpha" in output
    assert "] graded: alpha -> pass (score=100/100, evaluator=ok)" in output


def test_host_grading_failure_is_never_reported_as_success(tmp_path: Path, monkeypatch, capsys) -> None:  # type: ignore[no-untyped-def]
    """A failed in-container grade must not print the stale pre-grading verdict."""
    run_dir = _prepare_gradable_run(tmp_path)
    (run_dir / "result.json").write_text(
        json.dumps(
            {
                "outcome": "pass",
                "score_numeric": 100.0,
                "score_display": "100/100",
                "evaluation": {"status": "ok"},
            }
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(
        "bench.cli.load_task",
        lambda task_id, tasks_root: SimpleNamespace(task_id=task_id, evaluate_path=tmp_path / "tasks" / task_id / "evaluate"),
        raising=False,
    )
    _patch_host_grading(monkeypatch, 1)

    rc = bench_cli._host_initiated_grading(_host_grading_args(tmp_path), "20250101T010203", 0, task_id="alpha")
    output = capsys.readouterr().out
    assert rc == 1
    assert "graded: alpha -> grading_failed (score=n/a, evaluator=n/a)" in output
    assert "pass (score=100/100" not in output


def test_host_grading_reports_fail_outcome(tmp_path: Path, monkeypatch, capsys) -> None:  # type: ignore[no-untyped-def]
    """A graded failure is printed as a failure with its score and evaluator."""
    run_dir = _prepare_gradable_run(tmp_path)

    def grade(run_id, task_id, *, verbose=False):
        (run_dir / "result.json").write_text(
            json.dumps(
                {
                    "outcome": "fail",
                    "score_numeric": 94.1176,
                    "score_display": "94.12",
                    "evaluation": {"status": "ok"},
                }
            ),
            encoding="utf-8",
        )
        return 0

    monkeypatch.setattr(
        "bench.cli.load_task",
        lambda task_id, tasks_root: SimpleNamespace(task_id=task_id, evaluate_path=tmp_path / "tasks" / task_id / "evaluate"),
        raising=False,
    )
    _patch_host_grading(monkeypatch, 0)
    monkeypatch.setattr("bench.cli._grade_run_in_container", grade, raising=False)

    assert bench_cli._host_initiated_grading(_host_grading_args(tmp_path), "20250101T010203", 0, task_id="alpha") == 1
    assert "] graded: alpha -> fail (score=94.12, evaluator=ok)" in capsys.readouterr().out


def test_host_grading_skips_unready_marker_with_reason(tmp_path: Path, monkeypatch, capsys) -> None:  # type: ignore[no-untyped-def]
    """A phase the runner refused to grade is reported as skipped, never graded."""
    run_dir = tmp_path / "results" / "20250101T010203-alpha"
    (run_dir / "artifacts").mkdir(parents=True)
    (run_dir / "artifacts" / "agent-phase.json").write_text(
        json.dumps({"ready_to_grade": False, "reason": "children_active_after_parent_exit"}), encoding="utf-8"
    )

    monkeypatch.setattr("bench.cli.load_task", lambda task_id, tasks_root: SimpleNamespace(task_id=task_id), raising=False)
    _patch_host_grading(monkeypatch, 0)

    assert bench_cli._host_initiated_grading(_host_grading_args(tmp_path), "20250101T010203", 0, task_id="alpha") == 0
    output = capsys.readouterr().out
    assert "grading skipped: alpha (agent phase not ready: children_active_after_parent_exit)" in output
    assert "graded:" not in output
    assert "grading: alpha" not in output


def test_graded_ordinary_result_line_is_retained(tmp_path: Path, monkeypatch, capsys) -> None:  # type: ignore[no-untyped-def]
    """Non-deferred runs keep the existing concise result line unchanged."""
    _patch_container_agent_phase(monkeypatch, tmp_path)
    _fake_run_and_grade(
        monkeypatch,
        harness=HarnessResult(status="ok", exit_code=0),
        evaluation=EvaluationResult(status="ok", score="pass"),
        outcome="pass",
    )

    argv = [
        "run",
        "--auto",
        TASK_ID,
        "--run-id",
        "run-1",
        "--root",
        str(tmp_path),
        "--tasks-root",
        str(tmp_path / "tasks"),
    ]
    assert main(argv) == 0
    output = capsys.readouterr().out
    assert "] auto result: alpha-run -> pass" in output
    assert "agent phase:" not in output


@pytest.mark.parametrize(
    ("grading_deferred", "phase_reason", "expected_fragment", "forbidden_fragment"),
    [
        (True, "", "agent phase: alpha-run complete; grading pending on host", "auto result:"),
        (True, "lifecycle_failed", "agent phase: alpha-run not graded (lifecycle_failed)", "complete"),
        (False, "", "auto result: alpha-run -> not_run", "agent phase:"),
    ],
)
def test_print_auto_result_modes(grading_deferred: bool, phase_reason: str, expected_fragment: str, forbidden_fragment: str, tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.chdir(tmp_path)
    result = TaskResult(
        run_meta=RunMeta(
            run_id="run-1",
            task_id=TASK_ID,
            batch="smoke",
            started_at="2025-01-01T00:00:00Z",
            finished_at="2025-01-01T00:00:01Z",
        ),
        harness=HarnessResult(status="ok", exit_code=0),
        evaluation=EvaluationResult(status="not_run", score=""),
        outcome="not_run",
        details={},
    )

    bench_cli._print_auto_result(result, grading_deferred=grading_deferred, phase_reason=phase_reason)
    output = capsys.readouterr().out
    assert expected_fragment in output
    assert forbidden_fragment not in output
