import pytest

from bench.reporting.orchestra_metrics import extract_orchestra_metrics
from tests.unit.test_orchestra2_metrics import saved_events, write_events


def assistant(text, *, role="assistant"):
    return {"type": "message", "message": {"role": role, "content": [{"type": "text", "text": text}]}}


def metric(root, events):
    write_events(root, events)
    return extract_orchestra_metrics(root)["parent"]["finalized_before_children"]


def test_interim_update_is_not_a_completion_declaration(tmp_path):
    events = saved_events()[:5] + [assistant("Final summary: done. Waiting for the reviewer.")]
    assert metric(tmp_path, events) is None


def test_premature_sentinel_is_flagged_without_needing_timestamps(tmp_path):
    assert metric(tmp_path, saved_events()[:5] + [assistant("BENCH_PARENT_DONE")]) is True


def test_premature_sentinel_stays_flagged_after_corrected_completion(tmp_path):
    events = saved_events()[:5] + [assistant("BENCH_PARENT_DONE"), saved_events()[5], assistant("BENCH_PARENT_DONE")]
    assert metric(tmp_path, events) is True


def test_sentinel_after_last_return_is_valid(tmp_path):
    assert metric(tmp_path, saved_events() + [assistant("BENCH_PARENT_DONE")]) is False


def test_rejected_dispatch_does_not_require_a_return(tmp_path):
    assert metric(tmp_path, saved_events()[:3] + [assistant("BENCH_PARENT_DONE")]) is False


def test_duplicate_return_cannot_clear_a_later_dispatch(tmp_path):
    events = saved_events()[:8] + [saved_events()[5], assistant("BENCH_PARENT_DONE")]
    assert metric(tmp_path, events) is True


def test_future_dispatch_does_not_make_an_earlier_completion_premature(tmp_path):
    events = saved_events()[:6] + [assistant("BENCH_PARENT_DONE")] + saved_events()[6:]
    assert metric(tmp_path, events) is False


@pytest.mark.parametrize("text", [
    "The final message must contain BENCH_PARENT_DONE.",
    "> BENCH_PARENT_DONE",
    "`BENCH_PARENT_DONE`",
    "Now emit `BENCH_PARENT_DONE` on its own line.",
    "```text\nBENCH_PARENT_DONE\n```",
    "~~~\nBENCH_PARENT_DONE\n~~~",
    "    ```\n    BENCH_PARENT_DONE\n    ```",
    "BENCH_PARENT_DONE.",
    "DONE BENCH_PARENT_DONE",
    "bench_parent_done",
    "Bench Parent Done",
    "bench-parent-done",
])
def test_quoted_sentinels_are_not_declarations(tmp_path, text):
    assert metric(tmp_path, saved_events()[:5] + [assistant(text)]) is None


@pytest.mark.parametrize("text", [
    "BENCH_PARENT_DONE",
    "  BENCH_PARENT_DONE  ",
    "Work complete.\nBENCH_PARENT_DONE",
    "BENCH_PARENT_DONE\nWork complete.",
])
def test_standalone_sentinel_is_a_declaration(tmp_path, text):
    assert metric(tmp_path, saved_events()[:5] + [assistant(text)]) is True


def test_user_and_thinking_sentinels_are_not_declarations(tmp_path):
    thinking = {"type": "message", "message": {"role": "assistant", "content": [{"type": "thinking", "thinking": "BENCH_PARENT_DONE"}]}}
    assert metric(tmp_path, saved_events()[:5] + [assistant("BENCH_PARENT_DONE", role="user"), thinking]) is None


def test_worker_completion_does_not_set_parent_metric(tmp_path):
    write_events(tmp_path, saved_events()[:5])
    worker = tmp_path / "artifacts/pi-sessions/orchestra-worker-child.jsonl"
    worker.write_text('{"type":"session","id":"orchestra-worker-child"}\n{"type":"message","message":{"role":"assistant","content":[{"type":"text","text":"BENCH_PARENT_DONE"}]}}\n')
    assert extract_orchestra_metrics(tmp_path)["parent"]["finalized_before_children"] is None


def test_harness_only_normalized_events_detect_early_completion(tmp_path):
    accepted = saved_events()[4]["message"]
    events = [
        {"type": "tool_execution_end", "toolName": "orch_dispatch", "toolCallId": accepted["toolCallId"], "isError": False, "result": {"content": accepted["content"]}},
        {"type": "message_end", "message": str(assistant("BENCH_PARENT_DONE")["message"])},
        {"type": "message_end", "message": str(saved_events()[5]["message"])},
    ]
    write_events(tmp_path, events, harness=True)
    assert extract_orchestra_metrics(tmp_path)["parent"]["finalized_before_children"] is True


def test_premature_sentinel_does_not_open_existing_grading_gate(tmp_path, monkeypatch):
    import json
    from bench.harnesses.pi_rpc import PiRpcHarness
    from tests.unit.test_pi_rpc_harness import _FakeJsonlProcess, _request

    monkeypatch.setenv("BENCH_PARENT_DONE_GRACE_SECONDS", "0")
    process = _FakeJsonlProcess()

    def on_send(command):
        if command.get("type") == "get_state":
            process.chunks.append('{"type":"response","command":"get_state","success":true,"data":{"sessionId":"parent"}}\n')
        if command.get("type") == "prompt":
            events = [
                {"type": "response", "command": "prompt", "success": True},
                {"type": "agent_start"},
                {"type": "tool_execution_end", "toolName": "orch_dispatch", "toolCallId": "accepted", "isError": False},
                assistant("BENCH_PARENT_DONE"),
                {"type": "agent_settled"},
            ]
            process.chunks.extend(json.dumps(e) + "\n" for e in events)
            process.alive = False

    process.on_send = on_send
    harness = PiRpcHarness(["pi"], process_factory=lambda **kwargs: process)
    monkeypatch.setattr(harness, "_status_from_orchestra_state", lambda session_id: {
        "state": "running", "active_runs": 1, "descendants_terminal": False,
        "session_report_delivered": False,
    })
    result = harness.run(_request(tmp_path, timeout_seconds=1))
    assert result.status == "lifecycle_failed"
    assert result.details["last_settle_status"] == "children_active_timeout"
