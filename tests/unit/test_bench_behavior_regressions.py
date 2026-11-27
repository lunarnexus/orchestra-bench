import json

import pytest

from bench.harnesses.pi_rpc import PiRpcHarness
from bench.reporting.orchestra_metrics import extract_orchestra_metrics
from tests.unit.test_orchestra2_metrics import saved_events, write_events
from tests.unit.test_pi_rpc_harness import _FakeJsonlProcess, _request


def settled_harness(text):
    process = _FakeJsonlProcess()

    def on_send(command):
        if command.get("type") == "get_state":
            process.chunks.append('{"type":"response","command":"get_state","success":true,"data":{"sessionId":"parent"}}\n')
        if command.get("type") == "prompt":
            events = [
                {"type": "response", "command": "prompt", "success": True},
                {"type": "agent_start"},
                {"type": "message_end", "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}},
                {"type": "agent_settled"},
            ]
            process.chunks.extend(json.dumps(e) + "\n" for e in events)

    process.on_send = on_send
    return PiRpcHarness(["pi"], process_factory=lambda **kwargs: process)


def test_settled_without_dispatch_or_sentinel_is_incomplete(tmp_path):
    harness = settled_harness('<tool_call><function name="write">unfinished implementation</function></tool_call>')
    result = harness.run(_request(tmp_path, timeout_seconds=1))
    assert result.status == "lifecycle_failed"
    assert result.details["last_settle_status"] == "missing_parent_done"
    assert "BENCH_PARENT_DONE" in result.error


def test_settled_without_dispatch_with_sentinel_is_complete(tmp_path):
    result = settled_harness("Work complete.\nBENCH_PARENT_DONE").run(_request(tmp_path, timeout_seconds=1))
    assert result.status == "ok"


@pytest.mark.parametrize("defer_grading", [False, True])
def test_missing_sentinel_cannot_be_graded_as_stable_failure(tmp_path, monkeypatch, defer_grading):
    from bench.runner import prepare_run, run_and_grade
    from bench.tasks import load_task
    from tests.unit.test_runner import _write_task

    _write_task(tmp_path / "tasks/alpha-run")
    task = load_task("alpha-run", tmp_path / "tasks")
    prepared = prepare_run(task, root=tmp_path, run_id="20260101T010101", provenance={"auto": True, "orchestra": False})

    def unexpected_grading(*args, **kwargs):
        pytest.fail("incomplete parent output must not reach the evaluator")

    monkeypatch.setattr("bench.runner.grade_run", unexpected_grading)
    result = run_and_grade(task, settled_harness("Now implementing the app."), prepared=prepared, defer_grading=defer_grading)
    assert result.harness.status == "lifecycle_failed"
    assert result.evaluation.status == "not_run"
    if defer_grading:
        marker = json.loads((prepared.run_paths.artifacts_dir / "agent-phase.json").read_text())
        assert marker["ready_to_grade"] is False


def message(text, *, role="assistant", kind="text"):
    block = {"type": kind, "thinking" if kind == "thinking" else "text": text}
    return {"type": "message", "timestamp": "2026-11-25T18:48:00Z", "message": {"role": role, "content": [block]}}


@pytest.mark.parametrize("event", [
    message("While awaiting subagents, you may end your turn with an interim update.", role="user"),
    message("I did not delegate, so no waiting needed."),
    message("I am not waiting for results."),
    message("I will not wait for results."),
    message("I am waiting for the reviewer.", kind="thinking"),
    message("I am waiting for the reviewer.", role="toolResult"),
])
def test_instructions_negations_and_non_output_are_not_waiting(tmp_path, event):
    write_events(tmp_path, saved_events()[:5] + [event])
    assert extract_orchestra_metrics(tmp_path)["parent"]["waited"] is not True


def test_waiting_claim_without_dispatch_is_not_waiting_on_children(tmp_path):
    write_events(tmp_path, [message("I am waiting for the reviewer.")])
    assert extract_orchestra_metrics(tmp_path)["parent"]["waited"] is not True


def test_parent_waiting_with_pending_dispatch_is_counted(tmp_path):
    write_events(tmp_path, saved_events()[:5] + [message("I am waiting for the reviewer.")])
    assert extract_orchestra_metrics(tmp_path)["parent"]["waited"] is True


def test_waiting_text_after_consolidated_return_is_not_pending_wait(tmp_path):
    write_events(tmp_path, saved_events()[:6] + [message("I am waiting for the reviewer.")])
    assert extract_orchestra_metrics(tmp_path)["parent"]["waited"] is not True


def test_worker_waiting_is_not_parent_waiting(tmp_path):
    events = saved_events()[:5] + [message("I am waiting for the reviewer.")]
    path = write_events(tmp_path, events)
    path.rename(path.with_name("orchestra-worker-child.jsonl"))
    assert extract_orchestra_metrics(tmp_path)["parent"]["waited"] is not True
