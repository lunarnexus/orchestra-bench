from dataclasses import replace
import sqlite3

from bench.config import resolve_harness_for_role
from bench.harnesses.pi_rpc import PiRpcHarness
from tests.unit.test_pi_rpc_harness import _request


def test_split_harness_catalog(tmp_path):
    catalog = tmp_path / "agent-catalog.yaml"
    catalog.write_text("default_role: intern\nroles:\n  intern:\n    harness_config: pi\n    model: test/model\n    enabled: manual\n  planner:\n    harness_config: pi\n    model: test/model\n    enabled: disabled\n")
    (tmp_path / "harnesses.yaml").write_text("pi:\n  harness: pi\n  command: [pi, --mode, rpc]\n")
    assert resolve_harness_for_role(catalog)["command"] == ["pi", "--mode", "rpc"]
    assert resolve_harness_for_role(catalog, "planner")["enabled"] is False


def test_queue_status_is_session_scoped_and_read_only(tmp_path):
    (tmp_path / "config.yaml").write_text("state_dir: state\n")
    (tmp_path / "state").mkdir()
    with sqlite3.connect(tmp_path / "state/queue.db") as db:
        db.execute("CREATE TABLE jobs (parent_session TEXT, status TEXT)")
        db.executemany("INSERT INTO jobs VALUES (?, ?)", [("pi:parent", "pending"), ("pi:other", "running")])
    harness = PiRpcHarness(["pi"])
    harness._request = replace(_request(tmp_path), env={"ORCHESTRA_CONFIG": str(tmp_path)})
    assert harness._status_from_orchestra_state("parent")["active_runs"] == 1
    with sqlite3.connect(tmp_path / "state/queue.db") as db:
        db.execute("UPDATE jobs SET status='succeeded' WHERE parent_session='pi:parent'")
    assert harness._status_from_orchestra_state("parent")["descendants_terminal"] is True
    assert harness._status_from_orchestra_state("other")["active_runs"] == 1
    harness._state["sessionId"] = "parent"
    harness.events = [{"type": "tool_execution_end", "toolName": "orch_dispatch", "isError": False}]
    assert harness._children_cleared(harness._orchestra_status_snapshot()) is False
    harness.events = [
        {"type": "tool_execution_end", "toolName": "orch_dispatch", "isError": False},
        {"type": "message_end", "message": {"role": "user", "content": [{"type": "text", "text": "Orchestra return (success):"}]}},
    ]
    assert harness._children_cleared(harness._orchestra_status_snapshot()) is True
    harness._state["sessionId"] = "other"
    assert harness._children_cleared(harness._orchestra_status_snapshot()) is False
    assert harness._status_from_orchestra_state("unknown") is None


def test_missing_queue_does_not_get_created(tmp_path):
    (tmp_path / "config.yaml").write_text("state_dir: state\n")
    harness = PiRpcHarness(["pi"])
    harness._request = replace(_request(tmp_path), env={"ORCHESTRA_CONFIG": str(tmp_path)})
    assert harness._status_from_orchestra_state("parent") is None
    assert not (tmp_path / "state").exists()


def test_orchestra2_return_requires_user_message():
    from bench.harnesses.pi_rpc import _current_epoch_consolidated_report_seen
    def event(role, text="Orchestra return (success):\n- intern [succeeded]: done"):
        return {"type": "message_end", "message": {"role": role, "content": [{"type": "text", "text": text}]}}
    assert _current_epoch_consolidated_report_seen([event("user")])
    assert not _current_epoch_consolidated_report_seen([event("assistant")])
    dispatch = {"type": "tool_execution_end", "toolName": "orch_dispatch", "isError": False}
    assert not _current_epoch_consolidated_report_seen([event("user"), dispatch])
    # New core-owned report format (orchestra2 a797efc+)
    new_fmt = "Orchestra report (pi:parent-session) — all_succeeded\nRuns: run-1\n"
    assert _current_epoch_consolidated_report_seen([event("user", new_fmt)])
    assert not _current_epoch_consolidated_report_seen([event("assistant", new_fmt)])
    assert not _current_epoch_consolidated_report_seen([event("user", new_fmt), dispatch])


def test_effective_catalog_uses_runtime_overlay(tmp_path, monkeypatch):
    from argparse import Namespace
    from bench.cli import _resolve_catalog_and_harness
    catalog = tmp_path / "agent-catalog.yaml"
    catalog.write_text("default_role: intern\nroles:\n  intern:\n    harness_config: pi\n    model: test/model\n")
    (tmp_path / "harnesses.yaml").write_text("pi:\n  harness: pi\n  command: [pi, --mode, rpc]\n")
    monkeypatch.setenv("ORCHESTRA_CONFIG", str(tmp_path))
    path, resolved = _resolve_catalog_and_harness(Namespace(catalog="/bench/orchestra-config/agent-catalog.yaml", role=None, auto_harness=None))
    assert path == catalog
    assert resolved["role"] == "intern"


def test_orchestra2_return_lifecycle(tmp_path, monkeypatch):
    import json
    from tests.unit.test_pi_rpc_harness import _FakeJsonlProcess
    monkeypatch.setenv("BENCH_PARENT_DONE_GRACE_SECONDS", "0")
    monkeypatch.setenv("BENCH_ORCHESTRA_QUIET_SECONDS", "0")
    process = _FakeJsonlProcess()

    def on_send(command):
        if command.get("type") == "get_state":
            process.chunks.append('{"type":"response","command":"get_state","success":true,"data":{"sessionId":"parent"}}\n')
        if command.get("type") == "prompt":
            events = [
                {"type": "response", "command": "prompt", "success": True},
                {"type": "agent_start"},
                {"type": "tool_execution_end", "toolName": "orch_dispatch", "isError": False},
                {"type": "agent_settled"},
                {"type": "message_end", "message": {"role": "user", "content": [{"type": "text", "text": "Orchestra return (success):\n- intern [succeeded]: complete"}]}},
                {"type": "agent_start"},
                {"type": "message_end", "message": {"role": "assistant", "content": [{"type": "text", "text": "BENCH_PARENT_DONE"}]}},
                {"type": "agent_settled"},
            ]
            process.chunks.extend(json.dumps(e) + "\n" for e in events)

    process.on_send = on_send
    harness = PiRpcHarness(["pi"], process_factory=lambda **kwargs: process)
    result = harness.run(_request(tmp_path, timeout_seconds=2))
    assert result.status == "ok", (result.error, result.details)
    assert result.details["last_settle_status"] == "settled"
