import argparse
import json

import pytest

from bench.cli import _resolve_auto_target, main
from tests.unit.test_cli import _write_task


def test_substring_matches_task_ids_and_suite_names_once(tmp_path):
    _write_task(tmp_path / "alpha", task_id="alpha", batch="capability-normal")
    _write_task(tmp_path / "normal-beta", task_id="normal-beta", batch="capability-normal")
    _write_task(tmp_path / "gamma", task_id="gamma", batch="smoke")
    tasks = _resolve_auto_target(argparse.Namespace(task_id="normal", tasks_root=tmp_path))
    assert [task.task_id for task in tasks] == ["alpha", "normal-beta"]


def test_exact_task_match_takes_precedence(tmp_path):
    _write_task(tmp_path / "alpha", task_id="alpha")
    _write_task(tmp_path / "alpha-extra", task_id="alpha-extra")
    task = _resolve_auto_target(argparse.Namespace(task_id="alpha", tasks_root=tmp_path))
    assert task.task_id == "alpha"


def test_unmatched_substring_is_an_error(tmp_path):
    _write_task(tmp_path / "alpha", task_id="alpha")
    with pytest.raises(ValueError, match="unknown target"):
        _resolve_auto_target(argparse.Namespace(task_id="absent", tasks_root=tmp_path))


def test_substring_dry_run_lists_selected_tasks(tmp_path, monkeypatch, capsys):
    _write_task(tmp_path / "alpha", task_id="alpha", batch="capability-normal")
    _write_task(tmp_path / "beta", task_id="beta", batch="smoke")
    monkeypatch.setattr("bench.cli._inside_container", lambda: True)
    assert main(["run", "--tasks-root", str(tmp_path), "--auto", "normal", "--dry-run"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["task_count"] == 1
    assert [task["task_id"] for task in payload["tasks"]] == ["alpha"]
