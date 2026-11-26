from __future__ import annotations

from pathlib import Path

import yaml

from bench.runtime import (
    DEFAULT_ORCHESTRA_REF,
    RuntimeEnvironment,
    _apply_orchestra_tools_override,
    _container_mounts,
    _orchestra_ref,
    _stage_orchestra_defaults,
    prepare_visible_tasks_root,
)


def _env(tmp_path: Path) -> RuntimeEnvironment:
    return RuntimeEnvironment(
        tasks_root=tmp_path / "tasks",
        results_root=tmp_path / "results",
        artifacts_root=tmp_path / "artifacts",
        workspace_root=tmp_path / "workspace",
        orchestra_config_src=tmp_path / "config" / "orchestra",
        lmstudio_config_src=tmp_path / "config" / "pi" / "lmstudio.json",
        pi_skills_src=tmp_path / "config" / "skills",
        orchestra_runtime_dir=tmp_path / "home" / ".pi" / "agent" / "orchestra",
        lmstudio_runtime_file=tmp_path / "home" / ".pi" / "agent" / "lmstudio.json",
        run_id="run-1",
    )


def _write_task(task_dir: Path, *, with_evaluate: bool = True) -> None:
    task_dir.mkdir(parents=True, exist_ok=True)
    (task_dir / "task.yaml").write_text(
        "task_id: alpha\n"
        "description: isolation contract\n"
        "family: smoke\n"
        "batch: smoke\n"
        "timeout_minutes: 5\n"
        "evaluator: evaluate/run.sh\n"
        "split: dev\n"
    )
    (task_dir / "PRD.md").write_text("prd\n")
    (task_dir / "Prompt.md").write_text("prompt\n")
    (task_dir / "fixture").mkdir(exist_ok=True)
    (task_dir / "fixture" / "seed.txt").write_text("fixture\n")
    (task_dir / "fixture" / "shop.py").write_text("def add_product():\n    pass\n")
    if with_evaluate:
        (task_dir / "evaluate").mkdir(exist_ok=True)
        (task_dir / "evaluate" / "run.sh").write_text("#!/bin/sh\nexit 0\n")
        (task_dir / "evaluate" / "solved").mkdir(exist_ok=True)
        (task_dir / "evaluate" / "solved" / "shop.py").write_text("# solution\n")


def test_prepare_visible_tasks_root_preserves_task_schema_and_excludes_evaluate(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    _write_task(root / "tasks" / "alpha")

    visible = prepare_visible_tasks_root(root)

    assert visible == root / "visible-tasks"
    task_root = visible / "alpha"
    metadata = yaml.safe_load((task_root / "task.yaml").read_text(encoding="utf-8"))
    original = yaml.safe_load((root / "tasks" / "alpha" / "task.yaml").read_text())
    assert metadata == {key: value for key, value in original.items() if key != "evaluator"}
    assert original["evaluator"] == "evaluate/run.sh"
    assert (task_root / "PRD.md").read_text(encoding="utf-8") == "prd\n"
    assert (task_root / "Prompt.md").read_text(encoding="utf-8") == "prompt\n"
    # The visible copy keeps the original task schema: fixture files stay under
    # fixture/ so load_task() detects the fixture and workspace prep copies the
    # starter code (flattened fixture files made fixture_path=None).
    assert (task_root / "fixture" / "seed.txt").read_text(encoding="utf-8") == "fixture\n"
    assert (task_root / "fixture" / "shop.py").is_file()
    assert not (task_root / "seed.txt").exists()
    assert not (task_root / "shop.py").exists()
    assert not (task_root / "evaluate").exists()
    assert not any(path.name in ("evaluate", "solved") for path in visible.rglob("*"))


def test_visible_tasks_support_suite_selection_and_workdir_preparation(tmp_path: Path) -> None:
    import argparse
    from dataclasses import replace

    from bench.cli import _resolve_auto_target
    from bench.runtime import prepare_workdir
    from bench.tasks import list_suites

    root = tmp_path / "repo"
    for task_id, batch in (("alpha", "capability-normal"), ("beta", "smoke")):
        task_dir = root / "tasks" / task_id
        _write_task(task_dir)
        metadata_path = task_dir / "task.yaml"
        metadata = yaml.safe_load(metadata_path.read_text())
        metadata.update(task_id=task_id, batch=batch, timeout_minutes=90)
        metadata_path.write_text(yaml.safe_dump(metadata))
        # A fixture file with the same name must remain task material.
        (task_dir / "fixture" / "task.yaml").write_text("fixture: content\n")

    visible = prepare_visible_tasks_root(root)
    assert set(list_suites(visible)) == {"capability-normal", "smoke"}
    selected = _resolve_auto_target(
        argparse.Namespace(task_id="capability-normal", tasks_root=visible)
    )
    assert [task.task_id for task in selected] == ["alpha"]
    assert selected[0].timeout_minutes == 90
    assert selected[0].family == "smoke"
    assert "evaluator" not in yaml.safe_load((visible / "alpha" / "task.yaml").read_text())

    env = replace(_env(tmp_path), tasks_root=visible)
    workdir = prepare_workdir("alpha", env)
    assert (workdir / "shop.py").is_file()
    assert (workdir / "task.yaml").read_text() == "fixture: content\n"
    assert not (workdir / "evaluate").exists()


def test_prepare_visible_tasks_root_removes_pycache(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    _write_task(root / "tasks" / "alpha")
    pycache = root / "tasks" / "alpha" / "fixture" / "__pycache__"
    pycache.mkdir()
    (pycache / "shop.cpython-311.pyc").write_text("pyc\n")

    visible = prepare_visible_tasks_root(root)

    assert not any(path.name == "__pycache__" for path in visible.rglob("*"))


def test_prepare_visible_tasks_root_refuses_symlinked_sources(tmp_path: Path) -> None:
    import pytest

    from bench.workspace import WorkspaceError

    root = tmp_path / "repo"
    _write_task(root / "tasks" / "alpha")
    (root / "tasks" / "alpha" / "fixture" / "leak").symlink_to(
        root / "tasks" / "alpha" / "evaluate" / "solved" / "shop.py"
    )

    with pytest.raises(WorkspaceError):
        prepare_visible_tasks_root(root)


def test_container_mounts_mounts_visible_tree_without_evaluator_mount(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    _write_task(root / "tasks" / "alpha")

    mounts = _container_mounts(root, root / "config" / "orchestra" / "agent-catalog.yaml")

    assert f"{root / 'visible-tasks'}:/bench/task-materials-source:ro" in mounts
    # The evaluator is never mounted; it is docker cp'd into a run-scoped temp
    # dir only during host-initiated grading.
    assert not any("/bench/evaluator-tasks" in mount for mount in mounts)
    assert not any(
        mount.startswith(f"{root / 'tasks'}:") for mount in mounts
    )


def test_apply_orchestra_tools_override_disables_by_setting_default_mode_off(tmp_path: Path, monkeypatch) -> None:
    env = _env(tmp_path)
    config_path = env.orchestra_runtime_dir / "config.yaml"
    config_path.parent.mkdir(parents=True)
    config_path.write_text(
        "default_mode: 'on'\n"
        "default_timeout: 1500\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("BENCH_ORCHESTRA_TOOLS_DEFAULT", "0")

    result = _apply_orchestra_tools_override(env)

    assert result is False
    data = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    # Orchestra2 accepts only on/off and has no orchestrate mode.
    assert data["default_mode"] == "off"
    assert "mode" not in data
    assert data["default_timeout"] == 1500


def test_apply_orchestra_tools_override_enables_by_setting_default_mode_on(tmp_path: Path, monkeypatch) -> None:
    env = _env(tmp_path)
    config_path = env.orchestra_runtime_dir / "config.yaml"
    config_path.parent.mkdir(parents=True)
    config_path.write_text("default_mode: 'off'\ndefault_timeout: 1500\n", encoding="utf-8")
    monkeypatch.setenv("BENCH_ORCHESTRA_TOOLS_DEFAULT", "1")

    result = _apply_orchestra_tools_override(env)

    assert result is True
    data = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    assert data["default_mode"] == "on"
    assert "mode" not in data
    assert data["default_timeout"] == 1500


def test_default_orchestra_ref_is_orchestra2() -> None:
    assert DEFAULT_ORCHESTRA_REF == "orchestra2"


def test_orchestra_ref_in_container_defaults_to_orchestra2(monkeypatch) -> None:
    monkeypatch.delenv("BENCH_ORCHESTRA_REF", raising=False)
    monkeypatch.setenv("BENCH_IN_CONTAINER", "1")
    assert _orchestra_ref() == "orchestra2"


def test_orchestra_ref_unset_outside_container_is_none(monkeypatch) -> None:
    monkeypatch.delenv("BENCH_ORCHESTRA_REF", raising=False)
    monkeypatch.delenv("BENCH_IN_CONTAINER", raising=False)
    assert _orchestra_ref() is None


def test_stage_orchestra_defaults_copies_repo_default_configs(tmp_path: Path, monkeypatch) -> None:
    # Orchestra checkout root ships the authoritative default configs.
    orch_home = tmp_path / "orchestra"
    src = orch_home / "src"
    src.mkdir(parents=True)
    (src / "config.yaml").write_text("default_mode: 'on'\n", encoding="utf-8")
    (src / "agent-catalog.yaml").write_text("default_role: intern\n", encoding="utf-8")
    (src / "prompts.yaml").write_text("dispatch_ack: ok\n", encoding="utf-8")
    monkeypatch.setenv("ORCHESTRA_HOME", str(orch_home))

    env = _env(tmp_path)
    env.orchestra_runtime_dir.mkdir(parents=True)

    staged = _stage_orchestra_defaults(env)

    assert set(staged) == {"config.yaml", "agent-catalog.yaml", "prompts.yaml"}
    assert (env.orchestra_runtime_dir / "config.yaml").read_text() == "default_mode: 'on'\n"
    assert (env.orchestra_runtime_dir / "agent-catalog.yaml").read_text() == "default_role: intern\n"


def test_local_config_overrides_take_precedence_over_repo_defaults(tmp_path: Path, monkeypatch) -> None:
    orch_home = tmp_path / "orchestra"
    src = orch_home / "src"
    src.mkdir(parents=True)
    (src / "config.yaml").write_text("default_mode: 'on'\n", encoding="utf-8")
    (src / "agent-catalog.yaml").write_text("default_role: intern\n", encoding="utf-8")
    monkeypatch.setenv("ORCHESTRA_HOME", str(orch_home))

    env = _env(tmp_path)
    env.orchestra_runtime_dir.mkdir(parents=True)
    env.orchestra_config_src.mkdir(parents=True)
    (env.orchestra_config_src / "agent-catalog.yaml").write_text("# custom catalog\ndefault_role: builder\n", encoding="utf-8")
    (env.orchestra_config_src / "custom.txt").write_text("arbitrary file\n")
    (env.orchestra_config_src / "nested").mkdir()
    (env.orchestra_config_src / "nested" / "asset.bin").write_bytes(b"\x00\xff")

    _stage_orchestra_defaults(env)
    from bench.runtime import _copy_tree_overlay

    _copy_tree_overlay(env.orchestra_config_src, env.orchestra_runtime_dir)

    # Local override wins for the catalog; the repo default config.yaml remains.
    assert (env.orchestra_runtime_dir / "agent-catalog.yaml").read_text() == "# custom catalog\ndefault_role: builder\n"
    assert (env.orchestra_runtime_dir / "config.yaml").read_text() == "default_mode: 'on'\n"
    assert (env.orchestra_runtime_dir / "custom.txt").read_text() == "arbitrary file\n"
    assert (env.orchestra_runtime_dir / "nested" / "asset.bin").read_bytes() == b"\x00\xff"
