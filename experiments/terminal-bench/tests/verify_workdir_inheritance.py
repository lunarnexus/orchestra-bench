"""Focused offline verification for workdir parameterization and TB2 inheritance.

Run: cd experiments/terminal-bench && PYTHONPATH=. .venv/bin/python tests/verify_workdir_inheritance.py

Checks:
1. TB2 inherits OrchestraPiRpc.run() (catalog upload present, no duplicated run)
2. Workdir discovery: EnvironmentConfig.workdir metadata used first
3. Workdir discovery: exec pwd fallback when metadata is None
4. Workdir discovery: raises when both metadata and pwd fail (no /app default)
5. Entrypoint: cwd passed in args, used by harness start and status CLI
6. Adapter run(): cd uses discovered workdir, entrypoint_args includes cwd
7. No root override (adapter does not force user=root)
"""

from __future__ import annotations

import ast
import json
import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from harbor_agents.orchestra_pi_rpc import OrchestraPiRpc, _ENTRYPOINT
from harbor_agents.orchestra_pi_tb2 import OrchestraPiTB2


def _make_agent() -> OrchestraPiRpc:
    agent = OrchestraPiRpc(
        logs_dir=Path("/tmp/orchestra-pi-rpc-test-logs"),
        model_name="vllm/LOADED",
        extra_env={"VLLM_API_KEY": "test-vllm-key", "VLLM_BASE_URL": "http://192.168.1.237:8000/v1"},
        model_api="openai-completions",
    )
    agent.exec_as_agent = AsyncMock(return_value=MagicMock(stdout=""))
    agent.exec_as_root = AsyncMock(return_value=MagicMock(stdout=""))
    agent._upload_config_text = AsyncMock()
    agent.render_instruction = lambda x: x
    return agent


def check_tb2_inherits_rpc_run():
    """TB2 inherits OrchestraPiRpc.run() — catalog upload is present in the MRO."""
    # TB2 must NOT define its own run() in its __dict__
    assert "run" not in OrchestraPiTB2.__dict__, "TB2 defines its own run() — catalog upload would be missed"
    # The inherited run() is OrchestraPiRpc.run
    # Verify the inherited run() includes the catalog upload
    import inspect
    rpc_run = OrchestraPiRpc.__dict__["run"]
    source = inspect.getsource(rpc_run)
    assert "_build_child_session_catalog_text" in source, "Inherited run() missing catalog upload"
    assert "_CHILD_SESSION_DIR" in source, "Inherited run() missing child session dir"
    print("  PASS: TB2 inherits OrchestraPiRpc.run() with catalog upload")


def check_workdir_from_metadata():
    """Workdir discovery: EnvironmentConfig.workdir metadata used first."""
    agent = _make_agent()

    class FakeEnvConfig:
        workdir = "/workspace"

    class FakeEnv:
        task_env_config = FakeEnvConfig()

    result = asyncio_run(agent._discover_workdir(FakeEnv()))
    assert result == "/workspace", f"Expected /workspace, got {result!r}"
    print("  PASS: workdir from EnvironmentConfig.workdir metadata → /workspace")


def check_workdir_from_pwd():
    """Workdir discovery: exec pwd fallback when metadata is None."""
    agent = _make_agent()

    class FakeEnvConfig:
        workdir = None

    class FakeEnv:
        task_env_config = FakeEnvConfig()
        async def exec(self, command, timeout_sec=None, **kw):
            return MagicMock(stdout="/workspace\n")

    result = asyncio_run(agent._discover_workdir(FakeEnv()))
    assert result == "/workspace", f"Expected /workspace, got {result!r}"
    print("  PASS: workdir from exec pwd fallback → /workspace")


def check_workdir_no_default():
    """Workdir discovery: raises when both metadata and pwd fail (no /app default)."""
    agent = _make_agent()

    class FakeEnvConfig:
        workdir = None

    class FakeEnv:
        task_env_config = FakeEnvConfig()
        async def exec(self, command, timeout_sec=None, **kw):
            return MagicMock(stdout="")

    try:
        asyncio_run(agent._discover_workdir(FakeEnv()))
        assert False, "Should have raised RuntimeError"
    except RuntimeError as e:
        assert "/app" not in str(e), "Error message should not suggest /app default"
    print("  PASS: no /app default — raises when workdir unknown")


def check_entrypoint_workdir_flow():
    """Entrypoint: cwd from args → harness._task_workdir → start() and status CLI."""
    source = _ENTRYPOINT
    # cwd read from args
    assert 'task_workdir = args.get("cwd")' in source, "Missing cwd from args"
    # cwd set on harness instance
    assert "harness._task_workdir = task_workdir" in source, "Missing _task_workdir assignment"
    # start() uses the parameterized cwd
    assert "cwd = getattr(self, \"_task_workdir\", None)" in source, "start() missing workdir"
    # status CLI uses the parameterized cwd
    assert "task_cwd = getattr(self, \"_task_workdir\", None)" in source, "status CLI missing workdir"
    # No hardcoded /app as default
    assert 'cwd="/app"' not in source, "Hardcoded /app still in entrypoint"
    print("  PASS: entrypoint workdir flow → args → harness._task_workdir → start + status")


def check_adapter_run_uses_workdir():
    """Adapter run(): cd uses discovered workdir, entrypoint_args includes cwd."""
    import inspect
    source = inspect.getsource(OrchestraPiRpc.__dict__["run"])
    # cd uses the discovered workdir (shlex-quoted)
    assert "cd {shlex.quote(workdir)}" in source, "run() cd does not use discovered workdir"
    # entrypoint_args includes cwd
    assert '"cwd": workdir' in source, "entrypoint_args missing cwd"
    # No hardcoded cd /app
    assert "cd /app" not in source, "Hardcoded cd /app still in run()"
    print("  PASS: adapter run() → cd {workdir}, entrypoint_args['cwd'] = workdir")


def check_no_root_override():
    """Adapter does not force user=root for the entrypoint exec."""
    import inspect
    source = inspect.getsource(OrchestraPiRpc.__dict__["run"])
    # The entrypoint exec uses exec_as_agent (not exec_as_root)
    assert "exec_as_agent" in source
    assert "exec_as_root" not in source, "run() should not use exec_as_root"
    print("  PASS: no root override — entrypoint runs as agent user")


def asyncio_run(coro):
    """Minimal async runner for test coroutines."""
    import asyncio
    return asyncio.get_event_loop().run_until_complete(coro)


def main():
    print("Workdir parameterization + TB2 inheritance — offline verification\n")

    print("[1] TB2 inherits RPC run (catalog upload present)")
    check_tb2_inherits_rpc_run()

    print("\n[2] Workdir from EnvironmentConfig metadata")
    check_workdir_from_metadata()

    print("\n[3] Workdir from exec pwd fallback")
    check_workdir_from_pwd()

    print("\n[4] No /app default (raises when unknown)")
    check_workdir_no_default()

    print("\n[5] Entrypoint workdir flow")
    check_entrypoint_workdir_flow()

    print("\n[6] Adapter run() uses discovered workdir")
    check_adapter_run_uses_workdir()

    print("\n[7] No root override")
    check_no_root_override()

    print("\n\u2713 All workdir/inheritance checks passed.")


if __name__ == "__main__":
    main()
