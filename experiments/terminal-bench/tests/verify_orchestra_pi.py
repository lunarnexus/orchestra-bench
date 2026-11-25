"""Focused offline verification for OrchestraPi adapter fix.

Run: cd experiments/terminal-bench && PYTHONPATH=. .venv/bin/python tests/verify_orchestra_pi.py
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from harbor_agents.orchestra_pi import OrchestraPi
from harbor.agents.installed.pi import _CUSTOM_PROVIDER

# Constants matching the adapter
VLLM_KEY = "test-vllm-key"
VLLM_URL = "http://192.168.1.237:8000/v1"
MODEL_NAME = "vllm/LOADED"
MODEL_API = "openai-completions"


def _make_agent(
    extra_env: dict[str, str] | None = None,
    model_api: str | None = MODEL_API,
    model_name: str = MODEL_NAME,
) -> OrchestraPi:
    """Instantiate the real adapter with extra_env; no property patching."""
    if extra_env is None:
        extra_env = {"VLLM_API_KEY": VLLM_KEY, "VLLM_BASE_URL": VLLM_URL}
    agent = OrchestraPi(
        logs_dir=Path("/tmp/orchestra-pi-test-logs"),
        model_name=model_name,
        extra_env=extra_env,
        model_api=model_api,
    )
    # Mock I/O boundaries only
    agent.exec_as_agent = AsyncMock(return_value=MagicMock(stdout=""))
    agent.exec_as_root = AsyncMock(return_value=MagicMock(stdout=""))
    agent._upload_config_text = AsyncMock()
    agent.render_instruction = lambda x: x
    return agent


def check_resolver_full():
    """Actual model_connection property resolves VLLM env via the spec."""
    agent = _make_agent()
    access = agent.model_connection  # real resolver, no patching

    assert access.provider == "vllm", f"provider={access.provider!r}"
    assert access.api_key == VLLM_KEY, f"api_key={access.api_key!r}"
    assert access.configured_base_url == VLLM_URL, f"configured_base_url={access.configured_base_url!r}"
    assert access.env == {"VLLM_API_KEY": VLLM_KEY, "VLLM_BASE_URL": VLLM_URL}, f"env={access.env!r}"
    print(f"  PASS: resolver → provider=vllm, api_key={VLLM_KEY!r}, base_url={VLLM_URL!r}")
    print(f"  PASS: env={access.env!r}")
    return access


def check_models_json(access):
    """_build_custom_models_json produces exact harbor-endpoint config."""
    agent = _make_agent()
    models_json = agent._build_custom_models_json(access, "LOADED")
    assert models_json is not None, "models_json is None"

    providers = models_json["providers"]
    assert _CUSTOM_PROVIDER in providers, f"Missing {_CUSTOM_PROVIDER}: {list(providers)}"

    cfg = providers[_CUSTOM_PROVIDER]
    assert cfg["baseUrl"] == VLLM_URL, f"baseUrl={cfg['baseUrl']!r}"
    assert cfg["apiKey"] == "$VLLM_API_KEY", f"apiKey={cfg['apiKey']!r}"
    assert cfg["api"] == MODEL_API, f"api={cfg['api']!r}"
    assert cfg["models"][0]["id"] == "LOADED", f"models={cfg['models']!r}"

    # No public provider or endpoint
    assert "openai" not in providers, "Built-in 'openai' provider present"
    assert "api.openai.com" not in json.dumps(models_json), "Public endpoint detected"
    print(f"  PASS: models.json → {_CUSTOM_PROVIDER}, baseUrl={VLLM_URL}, apiKey=$VLLM_API_KEY, api={MODEL_API}")


async def check_upload_and_launch():
    """run() uploads to /opt/pi-agent/models.json and launches with exact flags."""
    agent = _make_agent()
    env = MagicMock()

    captured: list[tuple[str, dict[str, str] | None]] = []

    async def capture_exec(environment, command="", **kwargs):
        captured.append((command, kwargs.get("env")))
        return MagicMock(stdout="")

    agent.exec_as_agent = capture_exec

    upload_calls: list[dict] = []

    async def capture_upload(environment, content="", remote_path="", filename=""):
        upload_calls.append({"content": content, "remote_path": remote_path, "filename": filename})
        return None

    agent._upload_config_text = capture_upload

    await agent.run(instruction="test", environment=env, context=MagicMock())

    # Upload boundary: exact target
    assert len(upload_calls) == 1, f"Expected 1 upload, got {len(upload_calls)}"
    up = upload_calls[0]
    assert up["remote_path"] == "/opt/pi-agent/models.json", f"upload remote_path={up['remote_path']!r}"
    assert up["filename"] == "models.json"
    uploaded_json = json.loads(up["content"])
    assert uploaded_json["providers"]["harbor-endpoint"]["apiKey"] == "$VLLM_API_KEY"
    assert uploaded_json["providers"]["harbor-endpoint"]["api"] == MODEL_API
    print(f"  PASS: upload → /opt/pi-agent/models.json (apiKey=$VLLM_API_KEY, api={MODEL_API})")

    # Launch command: NVM + provider + model + config dir
    pi_calls = [c for c, e in captured if "pi --print" in c]
    assert pi_calls, f"No pi --print call. Captured: {[c[:60] for c, e in captured]}"
    cmd = pi_calls[0]
    launch_env = next(e for c, e in captured if c == cmd)

    assert cmd.startswith(". ~/.nvm/nvm.sh; "), f"Missing NVM: {cmd[:60]!r}"
    assert f"--provider {_CUSTOM_PROVIDER}" in cmd, f"Missing provider: {cmd[:120]!r}"
    assert "--model LOADED" in cmd, f"Missing model: {cmd[:120]!r}"
    assert "PI_CODING_AGENT_DIR=/opt/pi-agent" in cmd, f"Missing config dir: {cmd[:120]!r}"
    assert "ORCHESTRA_CONFIG=/opt/orchestra-config" in cmd, f"Missing orch config: {cmd[:120]!r}"
    # env passed to exec
    assert launch_env is not None
    assert launch_env.get("VLLM_API_KEY") == VLLM_KEY, f"launch env VLLM_API_KEY={launch_env.get('VLLM_API_KEY')!r}"
    assert launch_env.get("VLLM_BASE_URL") == VLLM_URL, f"launch env VLLM_BASE_URL={launch_env.get('VLLM_BASE_URL')!r}"
    print(f"  PASS: launch → NVM, --provider {_CUSTOM_PROVIDER} --model LOADED, PI_CODING_AGENT_DIR=/opt/pi-agent")
    print(f"  PASS: launch env → VLLM_API_KEY, VLLM_BASE_URL")

    # Artifact capture command (separate exec call)
    orch_calls = [c for c, e in captured if "cp -r" in c]
    assert orch_calls, f"No artifact capture call. Captured: {[c[:60] for c, e in captured]}"
    orch_cmd = orch_calls[0]
    assert "cp -r /opt/orchestra-state/*" in orch_cmd, f"Missing state cp: {orch_cmd[:120]!r}"
    assert "cp -r /opt/orchestra-logs/*" in orch_cmd, f"Missing logs cp: {orch_cmd[:120]!r}"
    assert "2>/dev/null" in orch_cmd, "Missing error suppression (2>/dev/null)"
    assert orch_cmd.rstrip().endswith("true"), "Missing trailing 'true' for non-fatal capture"
    print(f"  PASS: artifact capture → cp -r state+logs with 2>/dev/null; true")


def check_missing_key():
    """Missing VLLM_API_KEY → api_key is None → _build_custom_models_json raises."""
    with patch.dict(os.environ, {}, clear=False):
        # Ensure VLLM_API_KEY is not in os.environ
        saved = os.environ.pop("VLLM_API_KEY", None)
        try:
            agent = _make_agent(extra_env={"VLLM_BASE_URL": VLLM_URL})
            access = agent.model_connection
            assert access.api_key is None, f"api_key should be None, got {access.api_key!r}"
            assert access.configured_base_url == VLLM_URL
            try:
                agent._build_custom_models_json(access, "LOADED")
                assert False, "Should have raised ValueError"
            except ValueError as e:
                assert "API-key environment-variable reference" in str(e), f"Unexpected: {e}"
            print(f"  PASS: missing key → api_key=None → ValueError (API-key env ref required)")
        finally:
            if saved is not None:
                os.environ["VLLM_API_KEY"] = saved


def check_missing_url():
    """Missing VLLM_BASE_URL → configured_base_url is None → raises when model_api set."""
    with patch.dict(os.environ, {}, clear=False):
        saved = os.environ.pop("VLLM_BASE_URL", None)
        try:
            agent = _make_agent(extra_env={"VLLM_API_KEY": VLLM_KEY})
            access = agent.model_connection
            assert access.configured_base_url is None, f"configured_base_url={access.configured_base_url!r}"
            assert access.api_key == VLLM_KEY
            try:
                agent._build_custom_models_json(access, "LOADED")
                assert False, "Should have raised ValueError"
            except ValueError as e:
                assert "explicitly configured base URL" in str(e), f"Unexpected: {e}"
            print(f"  PASS: missing URL → configured_base_url=None → ValueError (base URL required)")
        finally:
            if saved is not None:
                os.environ["VLLM_BASE_URL"] = saved


def check_extension_dir():
    """Isolated extension dir: PI_CODING_AGENT_DIR stays /opt/pi-agent."""
    agent = _make_agent()
    assert str(agent._BAKED_PI_CONFIG) == "/opt/pi-agent"
    assert str(agent._BAKED_ORCH_CONFIG) == "/opt/orchestra-config"
    assert str(agent._BAKED_ORCH_STATE) == "/opt/orchestra-state"
    assert str(agent._BAKED_ORCH_LOGS) == "/opt/orchestra-logs"
    print(f"  PASS: baked dirs → /opt/pi-agent, /opt/orchestra-config, /opt/orchestra-state, /opt/orchestra-logs")


def check_version_command():
    """get_version_command sources NVM."""
    agent = _make_agent()
    cmd = agent.get_version_command()
    assert cmd is not None
    assert cmd.startswith(". ~/.nvm/nvm.sh; "), f"Missing NVM: {cmd!r}"
    assert "pi --version" in cmd
    print(f"  PASS: get_version_command = {cmd!r}")


def main():
    print("OrchestraPi adapter — offline verification (real resolver, no property patching)\n")

    print("[1] Resolver (actual model_connection property)")
    access = check_resolver_full()

    print("\n[2] models.json (exact content)")
    check_models_json(access)

    print("\n[3] Upload target + launch command")
    asyncio.run(check_upload_and_launch())

    print("\n[4] Missing endpoint/key outcomes")
    check_missing_key()
    check_missing_url()

    print("\n[5] Isolated extension dir")
    check_extension_dir()

    print("\n[6] Version command")
    check_version_command()

    print("\n\u2713 All offline checks passed.")


if __name__ == "__main__":
    main()
