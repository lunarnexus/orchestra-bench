"""OrchestraPiTB2 — Task-preserving experimental installer for genuine TB2 tasks.

Extends OrchestraPiRpc with a real install() that sets up Pi + Orchestra
inside the task's own Docker image, preserving all task files.

The existing smoke adapter (OrchestraPi / OrchestraPiRpc) is unchanged.
"""

import io
import os
import shlex
import subprocess
import tarfile
import tempfile
from pathlib import Path, PurePosixPath
from typing import override

from harbor.environments.base import BaseEnvironment

from harbor_agents.orchestra_pi_rpc import OrchestraPiRpc

# Orchestra source revision (tested, not host HEAD)
_ORCHESTRA_REVISION = "3256d303cec9ab29eacf89fd926e9ae35a407c9b"
# Default Orchestra repo path (overridable via env)
_ORCHESTRA_REPO = os.environ.get(
    "ORCHESTRA_REPO", "/home/james/workspace/orchestra"
)
_PI_VERSION = "0.99.2"
_NODE_MAJOR = "22"

# Paths inside the container
_PI_CONFIG = PurePosixPath("/opt/pi-agent")
_ORCH_CONFIG = PurePosixPath("/opt/orchestra-config")
_ORCH_STATE = PurePosixPath("/opt/orchestra-state")
_ORCH_LOGS = PurePosixPath("/opt/orchestra-logs")
_SRC_UPLOAD = PurePosixPath("/tmp/orchestra-src")
_VENV_DIR = PurePosixPath("/opt/orchestra-venv")

# NVM install (pinned)
_NVM_VERSION = "v0.40.3"
_NVM_INSTALL = (
    f"curl -fsSL https://raw.githubusercontent.com/nvm-sh/nvm/{_NVM_VERSION}/install.sh"
    f" | bash"
)
_NVM_SOURCE = ". ~/.nvm/nvm.sh"


class OrchestraPiTB2(OrchestraPiRpc):
    """Task-preserving installer for genuine Terminal-Bench 2.0 tasks.

    install() sets up Pi + Orchestra inside the task's own image.
    run() is inherited from OrchestraPiRpc (RPC harness with Orchestra
    lifecycle management).

    The task's original files (instruction, verifier, reward, workdir
    contents) are preserved unchanged.
    """

    @staticmethod
    @override
    def name() -> str:
        return "orchestra-pi-tb2"

    # ------------------------------------------------------------------
    # Source bundle
    # ------------------------------------------------------------------

    def _build_orchestra_bundle(self) -> Path:
        """Create a clean minimal Orchestra source bundle via git archive.

        Includes: src/, extensions/pi/orchestra/, selected skills/,
        pyproject.toml, README.md, and sanitized config/ from the smoke image.
        No credentials, state, git history, or host dirty catalog.
        """
        repo = Path(_ORCHESTRA_REPO)
        if not (repo / ".git").is_dir():
            raise FileNotFoundError(f"Orchestra repo not found: {repo}")

        bundle = Path(tempfile.mkdtemp(prefix="orchestra-tb2-bundle-"))
        rev = _ORCHESTRA_REVISION

        def _archive(target: str, dest: Path) -> None:
            result = subprocess.run(
                ["git", "archive", "--format=tar", rev, target],
                cwd=repo,
                capture_output=True,
            )
            if result.returncode != 0:
                raise RuntimeError(
                    f"git archive failed for {target}: {result.stderr.decode()}"
                )
            with tarfile.open(fileobj=io.BytesIO(result.stdout), mode="r") as tar:
                tar.extractall(path=dest, filter="data")

        # Core source
        _archive("src/orchestra", bundle)

        # Pi extension
        _archive("extensions/pi/orchestra", bundle)

        # Skills (orchestra-specific + generic)
        for skill in (
            "orch-builder",
            "orch-orchestrator",
            "orch-researcher",
            "orch-verifier",
            "builder",
            "researcher",
            "reviewer",
            "planner",
            "verifier",
            "appsec",
            "caveman",
        ):
            try:
                _archive(f"skills/{skill}", bundle)
            except RuntimeError:
                pass  # skill may not exist at this revision

        # Build metadata
        for fname in ("pyproject.toml", "README.md"):
            result = subprocess.run(
                ["git", "show", f"{rev}:{fname}"],
                cwd=repo,
                capture_output=True,
            )
            if result.returncode == 0:
                (bundle / fname).write_bytes(result.stdout)

        # Sanitized config from smoke image (extracted at build time)
        config_dir = bundle / "config"
        config_dir.mkdir(exist_ok=True)
        smoke_config = Path(__file__).resolve().parent.parent / "bundles" / "orchestra-config"
        if smoke_config.is_dir():
            for f in smoke_config.iterdir():
                if f.is_file():
                    (config_dir / f.name).write_bytes(f.read_bytes())
                    # The pinned package declares these root-level data files.
                    (bundle / f.name).write_bytes(f.read_bytes())
        else:
            # Fallback: write minimal config inline
            (config_dir / "config.yaml").write_text(
                "state_dir: /opt/orchestra-state\n"
                "log_dir: /opt/orchestra-logs\n"
                "default_timeout: 1500\n"
                "mode: 'orchestrate'\n"
                "turn_limit: 50\n"
                "soft_timeout: 1200\n"
                "retention_days: 90\n"
                "concurrency:\n"
                "  global: 6\n"
                "  per_session: 3\n"
                "auto_verify: false\n"
            )

        return bundle

    # ------------------------------------------------------------------
    # Install
    # ------------------------------------------------------------------

    @override
    async def install(self, environment: BaseEnvironment) -> None:
        """Install Pi + Orchestra into the task's own image.

        Preserves all existing task files. Adds:
        - nvm + Node.js
        - Pi coding agent (pinned version)
        - Orchestra (source + config)
        - Config/state/log directories
        """
        # 1. Upload Orchestra source bundle
        bundle = self._build_orchestra_bundle()
        try:
            await environment.upload_dir(bundle, str(_SRC_UPLOAD))
        finally:
            # Clean up host-side bundle
            import shutil
            shutil.rmtree(bundle, ignore_errors=True)

        # 2. Install curl (required by nvm install script)
        await self.exec_as_agent(
            environment,
            command="apt-get update && apt-get install -y curl",
            timeout_sec=120,
        )

        # 3. Install nvm + Node.js
        await self.exec_as_agent(
            environment,
            command=(
                f"{_NVM_INSTALL} && "
                f"{_NVM_SOURCE} && "
                f"nvm install {_NODE_MAJOR} && "
                f"nvm use {_NODE_MAJOR}"
            ),
            timeout_sec=300,
        )

        # 4. Install Pi (pinned version)
        await self.exec_as_agent(
            environment,
            command=(
                f"{_NVM_SOURCE} && "
                f"npm install -g @earendil-works/pi-coding-agent@{_PI_VERSION}"
            ),
            timeout_sec=120,
        )

        # 5. Install python3-venv (absent on ubuntu:24.04 by default),
        #    create isolated venv, install Orchestra into it, symlink CLI.
        await self.exec_as_agent(
            environment,
            command=(
                f"apt-get update -qq && "
                f"DEBIAN_FRONTEND=noninteractive apt-get install -y -qq python3-venv python3-yaml && "
                f"python3 -m venv {shlex.quote(str(_VENV_DIR))} && "
                f"{shlex.quote(str(_VENV_DIR))}/bin/pip install setuptools wheel setuptools-scm && "
                f"cd {shlex.quote(str(_SRC_UPLOAD))} && "
                f"SETUPTOOLS_SCM_PRETEND_VERSION_FOR_ORCHESTRA=0.1.0 "
                f"{shlex.quote(str(_VENV_DIR))}/bin/pip install --no-build-isolation . && "
                f"ln -sf {shlex.quote(str(_VENV_DIR))}/bin/orchestra /usr/local/bin/orchestra"
            ),
            timeout_sec=300,
        )

        # 6. Create config/state/log directories
        await self.exec_as_agent(
            environment,
            command=(
                f"mkdir -p {shlex.quote(str(_PI_CONFIG))} "
                f"{shlex.quote(str(_ORCH_CONFIG))} "
                f"{shlex.quote(str(_ORCH_STATE))} "
                f"{shlex.quote(str(_ORCH_LOGS))}"
            ),
        )

        # 7. Copy config files
        config_src = _SRC_UPLOAD / "config"
        for cfg in ("config.yaml", "agent-catalog.yaml", "prompts.yaml"):
            await self.exec_as_agent(
                environment,
                command=(
                    f"cp {shlex.quote(str(config_src / cfg))} "
                    f"{shlex.quote(str(_ORCH_CONFIG / cfg))} 2>/dev/null; true"
                ),
            )

        # 8. Copy Pi extension
        await self.exec_as_agent(
            environment,
            command=(
                f"mkdir -p {shlex.quote(str(_PI_CONFIG / 'extensions' / 'orchestra'))} && "
                f"cp {shlex.quote(str(_SRC_UPLOAD / 'extensions' / 'pi' / 'orchestra' / 'index.ts'))} "
                f"{shlex.quote(str(_PI_CONFIG / 'extensions' / 'orchestra' / 'index.ts'))}"
            ),
        )

        # 9. Copy skills
        await self.exec_as_agent(
            environment,
            command=(
                f"mkdir -p {shlex.quote(str(_PI_CONFIG / 'skills'))} && "
                f"cp -r {shlex.quote(str(_SRC_UPLOAD / 'skills'))}/* "
                f"{shlex.quote(str(_PI_CONFIG / 'skills'))}/ 2>/dev/null; true"
            ),
        )

        # 10. Clean up uploaded source
        await self.exec_as_agent(
            environment,
            command=f"rm -rf {shlex.quote(str(_SRC_UPLOAD))}",
        )


