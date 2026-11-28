from dataclasses import replace
import pytest

from bench import cli, runtime
from tests.unit.test_runtime import _env


def test_runtime_snapshots_are_isolated_between_runs(tmp_path):
    first = _env(tmp_path)
    second = replace(first, run_id="run-2")
    runtime._persist_runtime_config_summary(first, {"run_id": first.run_id, "home_dir": "first"})
    runtime._persist_runtime_config_summary(second, {"run_id": second.run_id, "home_dir": "second"})

    assert runtime.runtime_config_sync_path(first) != runtime.runtime_config_sync_path(second)
    assert runtime.load_runtime_config_summary(first)["home_dir"] == "first"
    assert runtime.load_runtime_config_summary(second)["home_dir"] == "second"


def test_explicit_run_never_loads_another_runs_shared_snapshot(tmp_path, monkeypatch):
    import json

    env = _env(tmp_path)
    env.artifacts_root.mkdir()
    (env.artifacts_root / "runtime-config-sync.json").write_text(json.dumps({"run_id": "other", "home_dir": "other"}))
    monkeypatch.setenv("BENCH_RUN_ID", env.run_id)
    assert runtime.load_runtime_config_summary(env) == {}


def test_runner_lock_rejects_overlap_and_releases_after_failure(tmp_path):
    with pytest.raises(ValueError, match="intentional"):
        with cli._runner_lock(tmp_path, "first"):
            with pytest.raises(RuntimeError, match="already active"):
                with cli._runner_lock(tmp_path, "second"):
                    pytest.fail("overlapping run acquired the runner")
            raise ValueError("intentional")
    with cli._runner_lock(tmp_path, "third"):
        pass


def test_runner_lock_is_exclusive_across_processes(tmp_path):
    import subprocess
    import sys

    script = (
        "import sys\n"
        "from bench.cli import _runner_lock\n"
        "try:\n"
        "    with _runner_lock(sys.argv[1], 'second'):\n"
        "        sys.exit(2)\n"
        "except RuntimeError as exc:\n"
        "    assert 'already active' in str(exc)\n"
    )
    with cli._runner_lock(tmp_path, "first"):
        result = subprocess.run([sys.executable, "-c", script, str(tmp_path)], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr


def test_container_lock_is_acquired_before_runtime_sync(tmp_path, monkeypatch):
    from argparse import Namespace

    monkeypatch.setattr(cli, "_inside_container", lambda: True)
    monkeypatch.setattr(cli, "init_runtime", lambda env: pytest.fail("runtime must not be modified"))
    monkeypatch.setenv("BENCH_INITIALIZE_RUNTIME", "1")
    args = Namespace(root=tmp_path, run_id="second", orchestra=None, auto=True, dry_run=False)
    with cli._runner_lock(tmp_path, "first"):
        with pytest.raises(RuntimeError, match="already active"):
            cli.cmd_run(args)


def test_host_lock_rejects_second_launch_before_docker_exec(tmp_path, monkeypatch):
    from argparse import Namespace

    monkeypatch.setattr(cli, "container_exec", lambda *args, **kwargs: pytest.fail("second run must not launch"))
    args = Namespace(root=tmp_path, run_id="second", orchestra=None)
    with cli._runner_lock(tmp_path, "first", filename="runner-launch.lock"):
        with pytest.raises(RuntimeError, match="already active"):
            cli._run_auto_inside_container(args)


@pytest.mark.parametrize("orchestra", [None, False])
def test_runtime_initialized_under_container_lock_and_used_for_task(tmp_path, monkeypatch, orchestra):
    from argparse import Namespace

    monkeypatch.setattr(cli, "_inside_container", lambda: True)
    monkeypatch.setenv("BENCH_INITIALIZE_RUNTIME", "1")
    monkeypatch.setenv("BENCH_WORKSPACE", str(tmp_path))
    monkeypatch.delenv("PI_CODING_AGENT_DIR", raising=False)
    args = Namespace(root=tmp_path, run_id="first", orchestra=orchestra, auto=True, dry_run=False)
    monkeypatch.setenv("BENCH_ORCHESTRA_TOOLS_DEFAULT", "1")
    home = tmp_path / ".pi/home/first"

    def initialize(env):
        import os
        assert env.run_id == "first"
        assert os.environ["BENCH_ORCHESTRA_TOOLS_DEFAULT"] == ("0" if orchestra is False else "1")
        with pytest.raises(RuntimeError, match="already active"):
            with cli._runner_lock(tmp_path, "other"):
                pass
        return {"home_dir": str(home), "pi_runtime_dir": str(home / ".pi/agent")}

    def run(inner_args):
        import os
        assert os.environ["HOME"] == str(home)
        assert os.environ["PI_CODING_AGENT_DIR"] == str(home / ".pi/agent")
        return 0

    monkeypatch.setattr(cli, "init_runtime", initialize)
    monkeypatch.setattr(cli, "_cmd_run", run)
    # Restore environment values changed by initialization after this test.
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("BENCH_RUN_ID", "before")
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(home / ".pi/agent"))
    assert cli.cmd_run(args) == 0
