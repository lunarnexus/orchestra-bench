"""OrchestraPi — Harbor agent for the prebuilt Orchestra-in-Pi image."""

import json
import shlex
from pathlib import PurePosixPath
from typing import Any, override

from harbor.agents.installed.base import with_prompt_template
from harbor.agents.installed.pi import Pi, _CUSTOM_PROVIDER
from harbor.agents.model_connection import ModelConnectionSpec, ResolvedModelConnection
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext


class OrchestraPi(Pi):
    """Harbor agent for the prebuilt Orchestra-in-Pi Docker image.

    Pi and Orchestra are baked into the image; install() is a no-op.
    run() uses the baked config dirs and captures Orchestra state/logs
    alongside native Pi sessions under /logs/agent/.
    """

    MODEL_CONNECTION = ModelConnectionSpec(
        passthrough=True,
        api_key_envs=("VLLM_API_KEY",),
        base_url_envs=("VLLM_BASE_URL",),
    )

    _BAKED_PI_CONFIG = PurePosixPath("/opt/pi-agent")
    _BAKED_ORCH_CONFIG = PurePosixPath("/opt/orchestra-config")
    _BAKED_ORCH_STATE = PurePosixPath("/opt/orchestra-state")
    _BAKED_ORCH_LOGS = PurePosixPath("/opt/orchestra-logs")
    _ORCH_ARTIFACT = PurePosixPath("orchestra")

    @staticmethod
    @override
    def name() -> str:
        return "orchestra-pi"

    @override
    def _build_custom_models_json(
        self,
        access: ResolvedModelConnection,
        model_id: str,
    ) -> dict[str, Any] | None:
        """Add vllm provider entry so subagent catalog (vllm/LOADED) resolves."""
        result = super()._build_custom_models_json(access, model_id)
        if result is None:
            return result
        endpoint = access.configured_base_url
        api_key_env = self._api_key_env_name(access)
        model_api = (self.options.model_api or "").strip() or None
        if endpoint is not None and api_key_env is not None and model_api is not None:
            result["providers"]["vllm"] = {
                "baseUrl": endpoint,
                "apiKey": f"${api_key_env}",
                "api": model_api,
                "models": [{"id": model_id}],
            }
        return result

    @override
    def get_version_command(self) -> str | None:
        return ". ~/.nvm/nvm.sh; pi --version"

    @override
    async def install(self, environment: BaseEnvironment) -> None:
        pass

    async def _write_baked_models_json(
        self,
        environment: BaseEnvironment,
        models_json: dict[str, Any],
    ) -> None:
        """Write models.json into the baked Pi config dir (preserves Orchestra extension)."""
        models_path = (self._BAKED_PI_CONFIG / "models.json").as_posix()
        await self._upload_config_text(
            environment,
            content=json.dumps(models_json, indent=2) + "\n",
            remote_path=models_path,
            filename="models.json",
        )
        await self.exec_as_agent(
            environment,
            command=f"chmod 600 {shlex.quote(models_path)}",
        )

    @override
    @with_prompt_template
    async def run(
        self,
        instruction: str,
        environment: BaseEnvironment,
        context: AgentContext,
    ) -> None:
        escaped_instruction = shlex.quote(instruction)

        if not self.model_name or "/" not in self.model_name:
            raise ValueError("Model name must be in the format provider/model_name")

        provider, model_id = self.model_name.split("/", 1)
        access = self.model_connection
        provider = access.provider or provider
        env = dict(access.env)

        # Build and write custom provider config into the baked config dir
        models_json = self._build_custom_models_json(access, model_id)
        if models_json is not None:
            await self._write_baked_models_json(environment, models_json)
            provider = _CUSTOM_PROVIDER

        pi_env = (
            f"PI_CODING_AGENT_DIR={shlex.quote(str(self._BAKED_PI_CONFIG))} "
            f"ORCHESTRA_CONFIG={shlex.quote(str(self._BAKED_ORCH_CONFIG))} "
        )

        output_path = self.environment_logs_dir / self._OUTPUT_FILENAME
        session_dir = self.environment_logs_dir / self._SESSIONS_DIRECTORY
        orch_dir = self.environment_logs_dir / self._ORCH_ARTIFACT

        cli_flags = self.build_cli_flags()
        if cli_flags:
            cli_flags += " "
        resume_flag = "--continue " if self._resume else ""

        await self.exec_as_agent(
            environment,
            command=(
                f". ~/.nvm/nvm.sh; "
                f"mkdir -p {shlex.quote(str(session_dir))} && "
                f"{pi_env}pi --print --mode json "
                f"--session-dir {shlex.quote(str(session_dir))} "
                f"{resume_flag}"
                f"--provider {provider} --model {model_id} "
                f"{cli_flags}"
                f"{escaped_instruction} "
                f"2>&1 </dev/null | grep -v '\"type\":\"message_update\"' "
                f"| stdbuf -oL tee {shlex.quote(str(output_path))}"
            ),
            env=env,
        )

        # Capture Orchestra state and logs (no secrets/config auth)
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
