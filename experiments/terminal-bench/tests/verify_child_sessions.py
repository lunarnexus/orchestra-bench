"""Focused offline verification for child-session routing (catalog --session-dir).

Run: cd experiments/terminal-bench && PYTHONPATH=. .venv/bin/python tests/verify_child_sessions.py

Checks:
1. Source catalog: safe YAML, pi command has no --session-dir
2. Rewrite: pi command gains --session-dir, entire config preserved
3. Parent session path preserved (parent dir != child dir, child not under parent)
4. Upload seam: remote catalog path + child dir mkdir in adapter source
5. Pinned child launch: _with_pi_worker_session + expand_command_template keep flags
"""

from __future__ import annotations

import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from harbor_agents.orchestra_pi_rpc import OrchestraPiRpc, _BENCH_SOURCE, _ENTRYPOINT

CHILD_SESSION_DIR = "/logs/agent/orchestra/child-sessions"
PARENT_SESSION_DIR = "/logs/agent/pi/sessions"
REMOTE_CATALOG = "/opt/orchestra-config/agent-catalog.yaml"


def _make_agent() -> OrchestraPiRpc:
    agent = OrchestraPiRpc(
        logs_dir=Path("/tmp/orchestra-pi-rpc-test-logs"),
        model_name="vllm/LOADED",
        extra_env={"VLLM_API_KEY": "test-vllm-key", "VLLM_BASE_URL": "http://192.168.1.237:8000/v1"},
        model_api="openai-completions",
    )
    return agent


def check_source_catalog():
    """[1] Source catalog is safe YAML; pi command has no --session-dir."""
    agent = _make_agent()
    source = agent._CATALOG_SOURCE.read_text(encoding="utf-8")
    doc = yaml.safe_load(source)
    pi_command = doc["harness_configs"]["pi"]["command"]
    assert pi_command == ["pi", "--model", "{model}", "-p", "{prompt}"], pi_command
    assert "--session-dir" not in pi_command
    # Full config shape present (sanitized, no secrets)
    for key in ("default_role", "model_limits", "harness_configs", "roles"):
        assert key in doc, f"missing {key}"
    print(f"  PASS: source catalog safe YAML, pi command clean, full config present")


def check_rewrite():
    """[2] Rewrite adds --session-dir to pi command only; rest preserved."""
    agent = _make_agent()
    rewritten = agent._build_child_session_catalog_text()
    doc = yaml.safe_load(rewritten)
    pi_command = doc["harness_configs"]["pi"]["command"]
    assert pi_command == [
        "pi",
        "--session-dir",
        CHILD_SESSION_DIR,
        "--model",
        "{model}",
        "-p",
        "{prompt}",
    ], pi_command
    # Entire config preserved: only the pi command may differ
    original = yaml.safe_load(agent._CATALOG_SOURCE.read_text(encoding="utf-8"))
    original["harness_configs"]["pi"]["command"] = pi_command
    assert doc == original, "rewrite changed content beyond the pi command"
    print(f"  PASS: pi command -> {pi_command}")
    print(f"  PASS: entire sanitized config preserved (only pi command changed)")


def check_parent_path_preserved():
    """[3] Parent session dir unchanged; child dir separate and not nested."""
    agent = _make_agent()
    parent_dir = str(agent.environment_logs_dir / agent._SESSIONS_DIRECTORY)
    assert parent_dir == PARENT_SESSION_DIR, parent_dir
    assert CHILD_SESSION_DIR != parent_dir
    assert not Path(CHILD_SESSION_DIR).is_relative_to(Path(PARENT_SESSION_DIR))
    # Entrypoint still routes the parent via --session-dir {session_dir}
    assert "pi --mode rpc" in _ENTRYPOINT
    assert "--session-dir {session_dir}" in _ENTRYPOINT
    # Parent capture still targets the parent dir only
    assert '"/logs/agent/pi/sessions"' in _ENTRYPOINT
    print(f"  PASS: parent {parent_dir} preserved; child {CHILD_SESSION_DIR} separate")


def check_upload_seam():
    """[4] Adapter uploads rewritten catalog to the baked config path."""
    adapter_source = (
        Path(__file__).resolve().parent.parent / "harbor_agents" / "orchestra_pi_rpc.py"
    ).read_text()
    assert REMOTE_CATALOG in adapter_source, "remote catalog path missing"
    assert 'mkdir -p {shlex.quote(str(self._CHILD_SESSION_DIR))}' in adapter_source, "child dir mkdir missing"
    assert "base64 -d" in adapter_source
    # The uploaded text must be the rewritten catalog (not the raw source)
    assert "_build_child_session_catalog_text" in adapter_source
    print(f"  PASS: upload seam -> {REMOTE_CATALOG}, child dir pre-created")


def check_pinned_child_launch():
    """[5] Pinned Orchestra harness keeps extra command flags and injects --session-id."""
    orchestra_src = _BENCH_SOURCE.parent / "orchestra" / "src"
    sys.path.insert(0, str(orchestra_src))
    from orchestra.config import RoleConfig
    from orchestra.harnesses.common import expand_command_template
    from orchestra.harnesses.subprocess import _with_pi_worker_session

    agent = _make_agent()
    doc = yaml.safe_load(agent._build_child_session_catalog_text())
    pi_command = list(doc["harness_configs"]["pi"]["command"])
    role = RoleConfig(command=pi_command, model="vllm/LOADED")
    command = expand_command_template(role, "test prompt")
    command = _with_pi_worker_session(command, "orchestra-worker-abc123")
    assert command == [
        "pi",
        "--session-id",
        "orchestra-worker-abc123",
        "--session-dir",
        CHILD_SESSION_DIR,
        "--model",
        "vllm/LOADED",
        "-p",
        "test prompt",
    ], command
    print(f"  PASS: pinned launch -> {command}")


def main() -> None:
    print("Child-session routing — offline verification\n")
    print("[1] Source catalog")
    check_source_catalog()
    print("\n[2] Narrow rewrite")
    check_rewrite()
    print("\n[3] Parent session path")
    check_parent_path_preserved()
    print("\n[4] Upload seam")
    check_upload_seam()
    print("\n[5] Pinned child launch")
    check_pinned_child_launch()
    print("\n\u2713 All child-session checks passed.")


if __name__ == "__main__":
    main()
