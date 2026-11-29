"""OrchestraPiRpc — Harbor agent using Pi RPC mode with Orchestra lifecycle management.

Reuses the bench PiRpcHarness (10 stdlib-only modules) uploaded into the container.
Subclasses OrchestraPi retaining validated provider config / NVM / artifact setup.
"""

import base64
import io
import json
import shlex
import tarfile

import yaml
from pathlib import Path, PurePosixPath
from typing import Any, override

from harbor.agents.installed.base import with_prompt_template
from harbor.agents.installed.pi import _CUSTOM_PROVIDER
from harbor.agents.model_connection import ResolvedModelConnection
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

from harbor_agents.orchestra_pi import OrchestraPi

_BENCH_SOURCE = Path(__file__).resolve().parent.parent.parent.parent
_BENCH_MODULES = (
    "bench/__init__.py",
    "bench/paths.py",
    "bench/completion.py",
    "bench/ownership.py",
    "bench/result.py",
    "bench/tasks.py",
    "bench/workspace.py",
    "bench/harnesses/__init__.py",
    "bench/harnesses/base.py",
    "bench/harnesses/process.py",
    "bench/harnesses/pi_rpc.py",
)

_ENTRYPOINT = r'''#!/usr/bin/env python3
"""Thin in-container entrypoint for Pi RPC harness with Orchestra lifecycle."""
import json
import os
import signal
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, "/tmp")

from bench.harnesses.pi_rpc import PiRpcHarness, JsonlEventFramer, _SubprocessJsonlProcess
from bench.harnesses.base import HarnessRequest
from bench.harnesses.process import build_process_env
from bench.paths import RunPaths


class _GroupJsonlProcess(_SubprocessJsonlProcess):
    """Spawn the pi child in its own session/process group; kill the whole
    group on shutdown so descendants (subagent workers) are cleaned up too.

    Reuses _SubprocessJsonlProcess's RPC transport (stdin/read_chunk/poll/wait);
    only the spawn (start_new_session) and kill (process-group cleanup) change.
    """

    def __post_init__(self) -> None:
        stderr = subprocess.STDOUT if self.stderr_to_stdout else subprocess.PIPE
        self._proc = subprocess.Popen(
            list(self.command),
            cwd=None if self.cwd is None else str(self.cwd),
            env=None if self.env is None else dict(self.env),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=stderr,
            start_new_session=True,
        )
        # start_new_session makes the child a session+group leader: pgid == pid.
        self._group_pgid = self._proc.pid

    def kill(self) -> None:
        proc = self._proc
        if proc is None:
            return
        pgid = getattr(self, "_group_pgid", None)
        if pgid is not None:
            try:
                os.killpg(pgid, signal.SIGKILL)
                return
            except OSError:
                pass
        # Fallback: direct-kill if the group is already gone / not killable.
        try:
            proc.kill()
        except OSError:
            pass


class HarborPiRpcHarness(PiRpcHarness):
    """Override status/timeout reads to use /opt/orchestra-config.

    Preserves authoritative child-status (no silent degradation to event
    fallback): points status/timeout at the installed Orchestra config.
    """

    _ORCH_CONFIG_DIR = Path("/opt/orchestra-config")
    _ORCH_CLI = "/usr/local/bin/orchestra"

    def _status_from_orchestra_cli(self, session_id: str) -> dict | None:
        """Authoritative child-status via installed Orchestra CLI at /opt/orchestra-config."""
        request = self._request
        if request is None or not session_id:
            return None
        # Avoid starting a CLI subprocess for every buffered RPC event.
        # A new accepted dispatch invalidates the short-lived snapshot.
        generation = sum(
            1 for event in self.events
            if event.get("type") == "tool_execution_end"
            and event.get("toolName") == "orch_dispatch"
            and not event.get("isError")
        )
        cache_key = (session_id, generation)
        cached = getattr(self, "_harbor_status_cache", None)
        if cached and cached[0] == cache_key and time.monotonic() < cached[1]:
            return dict(cached[2])
        config_dir = self._ORCH_CONFIG_DIR
        if not config_dir.is_dir():
            return None
        task_cwd = getattr(self, "_task_workdir", None)
        try:
            completed = subprocess.run(
                [
                    self._ORCH_CLI,
                    "--config",
                    str(config_dir),
                    "status",
                    "--session-id",
                    session_id if session_id.startswith("pi:") else f"pi:{session_id}",
                    "--json",
                ],
                capture_output=True,
                text=True,
                timeout=10,
                cwd=task_cwd,
            )
        except Exception:
            return None
        if completed.returncode != 0 or not completed.stdout.strip():
            return None
        try:
            payload = json.loads(completed.stdout)
        except json.JSONDecodeError:
            return {"raw_text": completed.stdout}
        active_runs = payload.get("active_runs")
        active_count = active_runs.get("count") if isinstance(active_runs, dict) else active_runs
        descendants_terminal = payload.get("descendants_terminal")
        snapshot = {
            "state": "settled" if active_count == 0 or descendants_terminal is True else "running",
            "parsed": True,
            "active_runs": active_count,
            "descendants_terminal": descendants_terminal,
            "session_report_available": payload.get("session_report_available"),
            "session_report_delivered": payload.get("session_report_delivered"),
            "raw_text": completed.stdout.strip(),
        }
        self._harbor_status_cache = (cache_key, time.monotonic() + 1.0, snapshot)
        return dict(snapshot)

    def _orchestra_default_timeout_seconds(self) -> float | None:
        """Read default_timeout from /opt/orchestra-config/config.yaml."""
        import re
        config_path = self._ORCH_CONFIG_DIR / "config.yaml"
        if not config_path.is_file():
            return None
        match = re.search(
            r"^default_timeout:\s*(\d+)\s*$",
            config_path.read_text(encoding="utf-8"),
            re.MULTILINE,
        )
        if match is None:
            return None
        return float(match.group(1))

    def start(self, request: HarnessRequest) -> None:
        """Override cwd to the task's original working directory."""
        if self._process is not None:
            raise RuntimeError("Pi RPC harness already started")
        self._request = request
        self.events.clear()
        self._pending_events.clear()
        self._state.clear()
        self._framer = JsonlEventFramer()
        self._last_settle_status = "running"
        self._verbose_at_line_start = True
        request.artifacts.events_path.parent.mkdir(parents=True, exist_ok=True)
        request.artifacts.summary_path.parent.mkdir(parents=True, exist_ok=True)
        request.artifacts.transcript_path.parent.mkdir(parents=True, exist_ok=True)
        request.artifacts.log_path.parent.mkdir(parents=True, exist_ok=True)
        request.artifacts.events_path.write_text("", encoding="utf-8")
        request.artifacts.transcript_path.write_text("", encoding="utf-8")
        request.artifacts.log_path.write_text("", encoding="utf-8")
        env = build_process_env(configured_env=self.env, request_env=request.env)
        cwd = getattr(self, "_task_workdir", None)
        self._process = self.process_factory(
            command=list(self.command),
            cwd=cwd,
            env=env,
        )


def main() -> None:
    args = json.loads(sys.argv[1]) if len(sys.argv) > 1 else {}
    prompt = args.get("prompt", "").rstrip() + (
        "\n\nBenchmark completion protocol:\n"
        "After processing all subagent returns and completing all work, "
        "finish your final response by saying BENCH_PARENT_DONE.\n"
        "Do not emit BENCH_PARENT_DONE while subagents or follow-up work remain.\n"
    )
    session_dir = args.get("session_dir", "/logs/agent/pi/sessions")
    provider = args.get("provider", "harbor-endpoint")
    model = args.get("model", "LOADED")
    timeout = args.get("timeout_seconds", 1500)
    env_vars = args.get("env", {})
    task_workdir = args.get("cwd")

    # Signal propagation: forward SIGTERM/SIGINT to child process
    harness_ref: list = [None]

    def _forward_signal(signum, frame):
        h = harness_ref[0]
        if h is not None and h._process is not None:
            h._process.kill()

    signal.signal(signal.SIGTERM, _forward_signal)
    signal.signal(signal.SIGINT, _forward_signal)

    # Create RunPaths for artifact storage under /logs/agent/bench/
    root = Path("/logs/agent/bench")
    run_id = time.strftime("%Y%m%dT%H%M%S")
    task_id = "harbor"
    run_paths = RunPaths(root=root, run_id=run_id, task_id=task_id)

    request = HarnessRequest(
        run_paths=run_paths,
        prompt=prompt,
        model=f"{provider}/{model}",
        timeout_seconds=timeout,
        env=dict(env_vars),
    )

    # Build pi command (bash -c for NVM sourcing)
    pi_cmd = [
        "/bin/bash", "-c",
        ". ~/.nvm/nvm.sh; "
        "PI_CODING_AGENT_DIR=/opt/pi-agent "
        "ORCHESTRA_CONFIG=/opt/orchestra-config "
        f"pi --mode rpc "
        f"--session-dir {session_dir} "
        f"--provider {provider} --model {model}",
    ]

    harness = HarborPiRpcHarness(command=pi_cmd, env=dict(env_vars), process_factory=_GroupJsonlProcess)
    harness._task_workdir = task_workdir
    harness_ref[0] = harness

    result = harness.run(request)

    # Write summary to /logs/agent/harness/ for Harbor collection
    summary_dir = Path("/logs/agent/harness")
    summary_dir.mkdir(parents=True, exist_ok=True)
    summary = {
        "status": result.status,
        "exit_code": result.exit_code,
        "error": result.error,
        "details": result.details,
    }
    (summary_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")

    # Copy harness artifacts
    harness_artifacts = request.artifacts.root
    if harness_artifacts.is_dir():
        dest = summary_dir / "artifacts"
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(harness_artifacts, dest)

    # Capture Orchestra state and logs
    orch_dir = Path("/logs/agent/orchestra")
    for src, dst in [
        ("/opt/orchestra-state", orch_dir / "state"),
        ("/opt/orchestra-logs", orch_dir / "logs"),
    ]:
        src_p = Path(src)
        if src_p.is_dir():
            dst.mkdir(parents=True, exist_ok=True)
            for item in src_p.iterdir():
                try:
                    if item.is_dir():
                        shutil.copytree(item, dst / item.name, dirs_exist_ok=True)
                    else:
                        shutil.copy2(item, dst / item.name)
                except Exception:
                    pass

    # Ensure parent Pi sessions are preserved
    sessions = Path(session_dir)
    if sessions.is_dir():
        dest_sessions = Path("/logs/agent/pi/sessions")
        if not dest_sessions.exists():
            dest_sessions.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(sessions, dest_sessions, dirs_exist_ok=True)

    if result.status == "ok":
        sys.exit(0)
    else:
        print(f"RPC harness failed: {result.error}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
'''


class OrchestraPiRpc(OrchestraPi):
    """Harbor agent using Pi RPC mode with Orchestra lifecycle management.

    Reuses OrchestraPi's validated provider config, NVM sourcing, and artifact
    capture. Adds PiRpcHarness-based lifecycle (authoritative child-status,
    grace/quiet timers, signal propagation) via an in-container entrypoint.
    """

    _BENCH_UPLOAD_DIR = PurePosixPath("/tmp")
    _ENTRYPOINT_PATH = PurePosixPath("/tmp/orchestra_pi_rpc_entry.py")
    _HARNESS_LOG_DIR = PurePosixPath("/logs/agent/harness")
    _CATALOG_SOURCE = Path(__file__).resolve().parent.parent / "bundles" / "orchestra-config" / "agent-catalog.yaml"
    _CATALOG_REMOTE_PATH = PurePosixPath("/opt/orchestra-config/agent-catalog.yaml")
    _CHILD_SESSION_DIR = PurePosixPath("/logs/agent/orchestra/child-sessions")

    def _build_child_session_catalog_text(self) -> str:
        """Narrow rewrite of the loaded catalog: route child sessions to a dedicated dir.

        Safe YAML file input: the source catalog is parsed and re-parsed; only the
        pi command list gains --session-dir. The entire remaining sanitized config
        (baked-identical) is preserved, and the child dir stays separate from the
        parent's session dir so Harbor's newest-trajectory pick keeps the parent.
        """
        source_text = self._CATALOG_SOURCE.read_text(encoding="utf-8")
        original = yaml.safe_load(source_text)
        pi_command = original["harness_configs"]["pi"]["command"]
        if pi_command != ["pi", "--model", "{model}", "-p", "{prompt}"] or "--session-dir" in pi_command:
            raise ValueError(f"unexpected pi command template: {pi_command}")
        old_block = "    - pi\n    - --model\n"
        new_block = (
            "    - pi\n"
            "    - --session-dir\n"
            f"    - {self._CHILD_SESSION_DIR.as_posix()}\n"
            "    - --model\n"
        )
        if source_text.count(old_block) != 1:
            raise ValueError("pi command block not found exactly once")
        rewritten = source_text.replace(old_block, new_block)
        updated = yaml.safe_load(rewritten)
        expected_command = [
            "pi",
            "--session-dir",
            self._CHILD_SESSION_DIR.as_posix(),
            "--model",
            "{model}",
            "-p",
            "{prompt}",
        ]
        if updated["harness_configs"]["pi"]["command"] != expected_command:
            raise ValueError(f"rewritten pi command wrong: {updated['harness_configs']['pi']['command']}")
        original["harness_configs"]["pi"]["command"] = expected_command
        if updated != original:
            raise ValueError("catalog rewrite changed content beyond the pi command")
        return rewritten

    @staticmethod
    @override
    def name() -> str:
        return "orchestra-pi-rpc"

    def _build_bench_tarball(self) -> bytes:
        """Create a tar.gz of the 10 bench modules for upload."""
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tar:
            for rel_path in _BENCH_MODULES:
                full_path = _BENCH_SOURCE / rel_path
                if not full_path.is_file():
                    raise FileNotFoundError(f"bench module not found: {full_path}")
                tar.add(full_path, arcname=rel_path)
        return buf.getvalue()

    async def _discover_workdir(self, environment: BaseEnvironment) -> str:
        """Discover the task's original working directory.

        Uses Harbor's EnvironmentConfig.workdir metadata when available;
        falls back to exec pwd. Never defaults to /app.
        """
        # 1. Harbor metadata (EnvironmentConfig.workdir)
        workdir = getattr(environment, "task_env_config", None)
        if workdir is not None:
            workdir = getattr(workdir, "workdir", None)
            if workdir:
                return workdir
        # 2. Environment exec pwd
        result = await environment.exec("pwd", timeout_sec=10)
        cwd = (result.stdout or "").strip()
        if not cwd:
            raise RuntimeError(
                "Cannot determine task working directory: "
                "EnvironmentConfig.workdir is unset and exec pwd returned empty."
            )
        return cwd

    @override
    @with_prompt_template
    async def run(
        self,
        instruction: str,
        environment: BaseEnvironment,
        context: AgentContext,
    ) -> None:
        if not self.model_name or "/" not in self.model_name:
            raise ValueError("Model name must be in the format provider/model_name")

        provider, model_id = self.model_name.split("/", 1)
        access = self.model_connection
        provider = access.provider or provider
        env = dict(access.env)

        # Discover the task's original working directory (never default /app)
        workdir = await self._discover_workdir(environment)

        # Build and write custom provider config into the baked config dir
        models_json = self._build_custom_models_json(access, model_id)
        if models_json is not None:
            await self._write_baked_models_json(environment, models_json)
            provider = _CUSTOM_PROVIDER

        # Upload bench modules as tarball
        bench_tar = self._build_bench_tarball()
        bench_tar_b64 = base64.b64encode(bench_tar).decode("ascii")
        chunk_size = 65536
        chunks = [bench_tar_b64[i : i + chunk_size] for i in range(0, len(bench_tar_b64), chunk_size)]

        await self.exec_as_agent(
            environment,
            command=f"mkdir -p {shlex.quote(str(self._BENCH_UPLOAD_DIR))}",
        )
        tar_remote = "/tmp/bench.tar.gz.b64"
        await self.exec_as_agent(
            environment,
            command=f"printf '%s' '{chunks[0]}' > {shlex.quote(tar_remote)}",
        )
        for chunk in chunks[1:]:
            await self.exec_as_agent(
                environment,
                command=f"printf '%s' '{chunk}' >> {shlex.quote(tar_remote)}",
            )
        await self.exec_as_agent(
            environment,
            command=(
                f"base64 -d {shlex.quote(tar_remote)} > /tmp/bench.tar.gz && "
                f"tar xzf /tmp/bench.tar.gz -C /tmp/ && "
                f"rm -f {shlex.quote(tar_remote)} /tmp/bench.tar.gz"
            ),
        )

        # Upload rewritten agent catalog (child --session-dir routing)
        catalog_text = self._build_child_session_catalog_text()
        catalog_b64 = base64.b64encode(catalog_text.encode("utf-8")).decode("ascii")
        await self.exec_as_agent(
            environment,
            command=(
                f"mkdir -p {shlex.quote(str(self._CHILD_SESSION_DIR))} && "
                f"printf '%s' '{catalog_b64}' | base64 -d > {shlex.quote(str(self._CATALOG_REMOTE_PATH))}"
            ),
        )

        # Upload entrypoint
        entrypoint_b64 = base64.b64encode(_ENTRYPOINT.encode("utf-8")).decode("ascii")
        entrypoint_remote = str(self._ENTRYPOINT_PATH)
        await self.exec_as_agent(
            environment,
            command=(
                f"printf '%s' '{entrypoint_b64}' | base64 -d > {shlex.quote(entrypoint_remote)} && "
                f"chmod +x {shlex.quote(entrypoint_remote)}"
            ),
        )

        # Build the entrypoint args
        session_dir = str(self.environment_logs_dir / self._SESSIONS_DIRECTORY)
        entrypoint_args = {
            "prompt": instruction,
            "session_dir": session_dir,
            "provider": provider,
            "model": model_id,
            "timeout_seconds": 1500,
            "env": env,
            "cwd": workdir,
        }
        args_json = json.dumps(entrypoint_args)

        # Run the entrypoint
        await self.exec_as_agent(
            environment,
            command=(
                f"cd {shlex.quote(workdir)} && "
                "rpc_python=python3; "
                "if [ -x /opt/orchestra-venv/bin/python ]; then "
                "rpc_python=/opt/orchestra-venv/bin/python; fi; "
                f'"$rpc_python" {shlex.quote(str(self._ENTRYPOINT_PATH))} '
                f"{shlex.quote(args_json)} "
                f"2>&1 </dev/null | stdbuf -oL tee {shlex.quote(str(self.environment_logs_dir / self._OUTPUT_FILENAME))}"
            ),
            env=env,
            timeout_sec=1800,
        )

        # Capture Orchestra state and logs (reuse parent pattern)
        orch_dir = self.environment_logs_dir / self._ORCH_ARTIFACT
        await self.exec_as_agent(
            environment,
            command=(
                f"mkdir -p {shlex.quote(str(orch_dir / 'state'))} "
                f"{shlex.quote(str(orch_dir / 'logs'))} && "
                f"cp -r {shlex.quote(str(self._BAKED_ORCH_STATE))}/* "
                f"{shlex.quote(str(orch_dir / 'state'))}/ 2>/dev/null; "
                f"cp -r {shlex.quote(str(self._BAKED_ORCH_LOGS))}/* "
                f"{shlex.quote(str(orch_dir / 'logs'))}/ 2>/dev/null; true"
            ),
        )
