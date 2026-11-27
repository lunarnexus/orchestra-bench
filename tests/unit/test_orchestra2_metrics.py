import json
from pathlib import Path
import pytest

from bench.reporting.orchestra_metrics import extract_orchestra_metrics

FIXTURE = Path(__file__).parents[1] / "fixtures/orchestra2/events.jsonl"


def write_events(root, events, *, harness=False):
    path = root / ("artifacts/harness/events.jsonl" if harness else "artifacts/pi-sessions/parent.jsonl")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(e) + "\n" for e in events))
    return path


def saved_events():
    return [json.loads(line) for line in FIXTURE.read_text().splitlines()]


def test_saved_orchestra2_events_count_dispatches_and_automatic_verifiers(tmp_path):
    write_events(tmp_path, saved_events())
    m = extract_orchestra_metrics(tmp_path)
    assert (m["dispatch_attempts"], m["dispatch_accepted"], m["dispatch_rejected"]) == (3, 2, 1)
    assert m["child_sessions"]["completed"] == 4
    assert m["child_sessions"]["active"] == 0
    assert m["child_sessions"]["inferred_active"] == 0
    assert m["roles_returned"] == ["builder", "verifier"]
    assert m["dispatch_rejection_reasons"] == {"orchestra dispatch failed (see stderr).": 1}


def test_copied_harness_start_end_and_parent_messages_count_once(tmp_path):
    events = saved_events()
    write_events(tmp_path, events)
    harness = []
    for event in events[1:]:
        message = event["message"]
        if message["role"] == "toolResult":
            harness.append({"type": "tool_execution_end", "toolName": "orch_dispatch", "toolCallId": message["toolCallId"], "isError": message["isError"], "result": {"content": message["content"]}})
        elif message["role"] == "assistant":
            call = message["content"][0]
            harness.append({"type": "tool_execution_start", "toolName": "orch_dispatch", "toolCallId": call["id"], "args": call["arguments"]})
        else:
            for kind in ("message_start", "message_end"):
                harness.append({"type": kind, "message": str(message)})
    write_events(tmp_path, harness, harness=True)
    m = extract_orchestra_metrics(tmp_path)
    assert m["dispatch_attempts"] == 3
    assert m["dispatch_accepted"] == 2
    assert m["dispatch_rejected"] == 1
    assert m["child_sessions"]["completed"] == 4


def test_failed_and_skipped_jobs_are_terminal_not_success(tmp_path):
    events = saved_events()[:5]
    events.append({"type": "message", "message": {"role": "user", "timestamp": 1, "content": [{"type": "text", "text": "Orchestra return (failed):\n\nStep 1 — builder [failed]\nTests failed.\n\nStep 2 — verifier [skipped]\nPrerequisite failed."}]}})
    write_events(tmp_path, events)
    m = extract_orchestra_metrics(tmp_path)
    assert m["dispatch_accepted"] == 1
    assert m["child_sessions"]["completed"] == 0
    assert m["child_sessions"]["failed"] == 1
    assert m["child_sessions"]["skipped"] == 1
    assert m["child_sessions"]["active"] == 0
    assert m["child_failure_reasons"] == {"Tests failed.": 1}


def test_pending_auto_verifier_counts_as_outstanding_job(tmp_path):
    write_events(tmp_path, saved_events()[:5])
    m = extract_orchestra_metrics(tmp_path)
    assert m["child_sessions"]["inferred_active"] == 2


def test_quoted_return_in_assistant_output_is_not_completion(tmp_path):
    events = saved_events()[:6]
    events[-1]["message"]["role"] = "assistant"
    write_events(tmp_path, events)
    assert extract_orchestra_metrics(tmp_path)["child_sessions"]["completed"] == 0


def test_identical_returns_in_different_messages_are_distinct_jobs(tmp_path):
    events = saved_events()
    events[-1]["message"]["content"] = events[5]["message"]["content"]
    write_events(tmp_path, events)
    assert extract_orchestra_metrics(tmp_path)["child_sessions"]["completed"] == 4


def test_reports_recompute_stale_snapshots_from_saved_events(tmp_path):
    from types import SimpleNamespace
    from bench.reporting.queries import _extract_orchestra
    write_events(tmp_path, saved_events())
    result = SimpleNamespace(details={"orchestra": {"dispatch_accepted": 0}}, orchestra={})
    assert _extract_orchestra(result, tmp_path)["dispatch_accepted"] == 2


@pytest.mark.parametrize("harness", [False, True])
def test_structured_flag_wins_over_misleading_text(tmp_path, harness):
    message = {"role": "toolResult", "toolName": "orch_dispatch", "toolCallId": "call", "isError": True, "content": [{"type": "text", "text": "Assignment accepted but execution rejected."}]}
    e = {"type": "tool_execution_end", "toolName": "orch_dispatch", "toolCallId": "call", "isError": True, "result": message} if harness else {"type": "message", "message": message}
    write_events(tmp_path, [e], harness=harness)
    m = extract_orchestra_metrics(tmp_path)
    assert m["dispatch_accepted"] == 0
    assert m["dispatch_rejected"] == 1


@pytest.mark.parametrize("harness", [False, True])
def test_core_report_counts_distinct_jobs_and_ignores_nested_headings(tmp_path, harness):
    text = """Orchestra report (pi:parent) — all_succeeded
Runs: run-a, run-b

  #1 builder [succeeded] run-a:1
      Implementation complete.
        #99 verifier [failed] fake:99
  #2 verifier [succeeded] run-a:2
      Verified.
  #1 builder [succeeded] run-b:1
      Implementation complete.
  #2 verifier [succeeded] run-b:2
      Verified.
"""
    event = {"type": "message_end" if harness else "message", "message": {"role": "user", "content": [{"type": "text", "text": text}]}}
    write_events(tmp_path, [event, event], harness=harness)
    metrics = extract_orchestra_metrics(tmp_path)
    assert metrics["child_sessions"]["completed"] == 4
    assert metrics["child_sessions"]["failed"] == 0
    assert metrics["roles_returned"] == ["builder", "verifier"]


def test_core_report_failed_and_skipped_jobs(tmp_path):
    text = """Orchestra report (pi:parent) — failed
Runs: run-a

  #1 builder [failed] run-a:1
      Tests failed.
  #2 verifier [skipped] run-a:2
      Prerequisite failed.
"""
    write_events(tmp_path, [{"type": "message", "message": {"role": "user", "content": [{"type": "text", "text": text}]}}])
    metrics = extract_orchestra_metrics(tmp_path)
    assert metrics["child_sessions"]["failed"] == 1
    assert metrics["child_sessions"]["skipped"] == 1
    assert metrics["child_failure_reasons"] == {"Tests failed.": 1}
