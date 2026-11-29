from argparse import Namespace
from pathlib import Path
from types import SimpleNamespace

import pytest

from bench import cli


def args(root):
    return Namespace(root=root, tasks_root=root / "tasks", run_id="run-1", task_id="smoke", role=None, notes="", catalog=Path("config/orchestra/agent-catalog.yaml"), catalog_label=None, auto=True, dry_run=False, verbose=False, orchestra=None, auto_harness=None)


def test_host_runs_tasks_separately_and_resets_before_each_grade(tmp_path, monkeypatch):
    order = []
    monkeypatch.setattr(cli, "_prepare_runner_for_run", lambda a: None)
    monkeypatch.setattr(cli, "_resolve_auto_target", lambda a: [SimpleNamespace(task_id="alpha"), SimpleNamespace(task_id="beta")])

    def execute(command, **kwargs):
        import json
        assert "smoke" not in command
        task = "alpha" if "alpha" in command else "beta"
        if task == "alpha":
            assert kwargs["env"]["BENCH_INITIALIZE_RUNTIME"] == "1"
            path = tmp_path / "artifacts/run-1/runtime-config-sync.json"
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps({"run_id": "run-1", "home_dir": "/runtime/first"}))
        else:
            assert "BENCH_INITIALIZE_RUNTIME" not in kwargs["env"]
            assert kwargs["env"]["HOME"] == "/runtime/first"
        order.append("agent:" + task)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(cli, "container_exec", execute)
    monkeypatch.setattr(cli, "_reset_runner_after_task", lambda a, task_id: order.append("reset:" + task_id))
    monkeypatch.setattr(cli, "_host_initiated_grading", lambda a, run, rc, **kwargs: order.append("grade:" + a.task_id) or 0)
    assert cli._run_auto_inside_container(args(tmp_path)) == 0
    assert order == ["agent:alpha", "reset:alpha", "grade:alpha", "agent:beta", "reset:beta", "grade:beta"]


def test_reset_failure_stops_before_grading_or_starting_another_task(tmp_path, monkeypatch):
    started = []
    monkeypatch.setattr(cli, "_prepare_runner_for_run", lambda a: None)
    monkeypatch.setattr(cli, "_resolve_auto_target", lambda a: [SimpleNamespace(task_id="alpha"), SimpleNamespace(task_id="beta")])
    monkeypatch.setattr(cli, "container_exec", lambda command, **kwargs: started.append(command) or SimpleNamespace(returncode=0))
    monkeypatch.setattr(cli, "_reset_runner_after_task", lambda *a: (_ for _ in ()).throw(RuntimeError("restart failed")))
    monkeypatch.setattr(cli, "_host_initiated_grading", lambda *a, **kw: pytest.fail("must not grade"))
    with pytest.raises(RuntimeError, match="restart failed"):
        cli._run_auto_inside_container(args(tmp_path))
    assert len(started) == 1


def test_agent_exception_still_resets_container(tmp_path, monkeypatch):
    reset = []
    monkeypatch.setattr(cli, "_prepare_runner_for_run", lambda a: None)
    monkeypatch.setattr(cli, "_resolve_auto_target", lambda a: SimpleNamespace(task_id="alpha"))
    monkeypatch.setattr(cli, "container_exec", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("exec failed")))
    monkeypatch.setattr(cli, "_reset_runner_after_task", lambda a, task_id: reset.append(task_id))
    with pytest.raises(RuntimeError, match="exec failed"):
        cli._run_auto_inside_container(args(tmp_path))
    assert reset == ["alpha"]


def test_reset_records_processes_restarts_same_container_and_measures_time(tmp_path, monkeypatch):
    import json
    calls = []

    def docker(command, **kwargs):
        calls.append((command, kwargs))
        stdout = "PID PPID COMMAND\n1571 1 python -m uvicorn app:app\n"
        if command[0] == "inspect":
            stdout = "true\n"
        return SimpleNamespace(returncode=0, stdout=stdout, stderr="")

    monkeypatch.setattr(cli, "_run_docker", docker)
    cli._reset_runner_after_task(args(tmp_path), "alpha")
    assert [call[0][0] for call in calls] == ["top", "restart", "inspect"]
    assert calls[1][0] == ["restart", "--timeout", "1", cli.CONTAINER_NAME]
    assert calls[1][1]["timeout"] == 30
    record = json.loads((tmp_path / "results/run-1-alpha/artifacts/container-reset.json").read_text())
    assert "1571" in record["processes_before_restart"]
    assert record["restarted"] is True
    assert record["restart_seconds"] >= 0


def test_live_container_run_prevents_initial_restart(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "container_exec", lambda *a, **kw: SimpleNamespace(returncode=1))
    monkeypatch.setattr(cli, "_restart_runner", lambda *a: pytest.fail("must not interrupt another run"))
    with pytest.raises(RuntimeError, match="already active"):
        cli._prepare_runner_for_run(args(tmp_path))


@pytest.mark.parametrize("failure", ["command", "not-running"])
def test_unsuccessful_restart_is_recorded_and_raised(tmp_path, monkeypatch, failure):
    import json
    error = "restart failed" if failure == "command" else "benchmark container did not restart successfully"

    def docker(command, **kwargs):
        if command[0] == "restart" and failure == "command":
            raise RuntimeError(error)
        return SimpleNamespace(stdout="false" if command[0] == "inspect" else "process snapshot")

    monkeypatch.setattr(cli, "_run_docker", docker)
    with pytest.raises(RuntimeError, match=error):
        cli._reset_runner_after_task(args(tmp_path), "alpha")
    record = json.loads((tmp_path / "results/run-1-alpha/artifacts/container-reset.json").read_text())
    assert record["restarted"] is False
    assert record["error"] == error


def test_failed_task_continues_only_after_reset(tmp_path, monkeypatch):
    order = []
    monkeypatch.setattr(cli, "_prepare_runner_for_run", lambda a: None)
    monkeypatch.setattr(cli, "_resolve_auto_target", lambda a: [SimpleNamespace(task_id="alpha"), SimpleNamespace(task_id="beta")])
    monkeypatch.setattr(cli, "container_exec", lambda command, **kw: order.append("agent") or SimpleNamespace(returncode=0))
    monkeypatch.setattr(cli, "_reset_runner_after_task", lambda a, task_id: order.append("reset"))
    monkeypatch.setattr(cli, "_host_initiated_grading", lambda a, *rest, **kw: order.append("grade") or (1 if a.task_id == "alpha" else 0))
    assert cli._run_auto_inside_container(args(tmp_path)) == 1
    assert order == ["agent", "reset", "grade"] * 2


def test_grading_is_limited_to_current_task(tmp_path, monkeypatch):
    import json
    from tests.unit.test_cli import _write_task

    for task in ("alpha", "beta"):
        _write_task(tmp_path / "tasks" / task, task_id=task)
        marker = tmp_path / f"results/run-1-{task}/artifacts/agent-phase.json"
        marker.parent.mkdir(parents=True)
        marker.write_text(json.dumps({"ready_to_grade": True}))
    graded = []

    def fake_grade(run, task, **kw):
        graded.append(task)
        return 0

    monkeypatch.setattr(cli, "_stage_container_evaluator", lambda run, task, path: None)
    monkeypatch.setattr(cli, "_grade_run_in_container", fake_grade)
    monkeypatch.setattr(cli, "_remove_container_evaluator", lambda *a: None)
    monkeypatch.setattr(cli, "_final_run_outcome", lambda path: 0)
    assert cli._host_initiated_grading(args(tmp_path), "run-1", 0, task_id="beta") == 0
    assert graded == ["beta"]


@pytest.mark.parametrize("target", ["smoke", "all"])
def test_automatic_suites_require_host_coordination(tmp_path, monkeypatch, target):
    arguments = args(tmp_path)
    arguments.task_id = target
    monkeypatch.setattr(cli, "_inside_container", lambda: True)
    monkeypatch.setattr(cli, "_resolve_auto_target", lambda a: [SimpleNamespace(task_id="alpha")])
    with pytest.raises(ValueError, match="from the host"):
        cli._cmd_run(arguments)


def test_ready_agent_phase_has_success_exit_code_before_grading(tmp_path, monkeypatch):
    import json

    arguments = args(tmp_path)
    arguments.task_id = "alpha"
    arguments.agent_phase = True
    marker = tmp_path / "results/run-1-alpha/artifacts/agent-phase.json"
    marker.parent.mkdir(parents=True)
    marker.write_text(json.dumps({"ready_to_grade": True}))
    monkeypatch.setattr(cli, "_inside_container", lambda: True)
    monkeypatch.setattr(cli, "_resolve_auto_target", lambda a: SimpleNamespace(task_id="alpha"))
    monkeypatch.setattr(cli, "_run_single_task", lambda *a, **kw: SimpleNamespace(outcome="not_run"))
    monkeypatch.setattr(cli, "_print_auto_result", lambda result, **kw: None)
    assert cli._cmd_run(arguments) == 0
