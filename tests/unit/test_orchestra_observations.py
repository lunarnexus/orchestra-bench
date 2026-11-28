import json

from bench.reporting.orchestra_metrics import extract_orchestra_metrics


RUN = "a" * 32
JOBS = [f"{RUN}:1", f"{RUN}:2"]


def message(role, content, **kwargs):
    return {"type": "message", "timestamp": "2026-11-27T05:00:00Z", "message": {"role": role, "content": content, **kwargs}}


def call(name, arguments, call_id="call"):
    return message("assistant", [{"type": "toolCall", "id": call_id, "name": name, "arguments": arguments}])


def ack(*, is_error=False, text=None, call_id="dispatch"):
    return message("toolResult", [{"type": "text", "text": text if text is not None else f"Accepted. Jobs: {JOBS[0]} (builder), {JOBS[1]} (verifier)."}], toolName="orch_dispatch", toolCallId=call_id, isError=is_error)


def sentinel():
    return message("assistant", [{"type": "text", "text": "BENCH_PARENT_DONE"}])


def report(jobs):
    text = f"Orchestra report (pi:parent) — all_succeeded\nRuns: {RUN}\n\n"
    text += "\n".join(f"  #{index} {role} [succeeded] {job}" for index, (job, role) in enumerate(jobs, 1))
    return message("user", [{"type": "text", "text": text}])


def write(root, events, path="artifacts/pi-sessions/parent.jsonl"):
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("".join(json.dumps(event) + "\n" for event in events))
    return target


def observations(root):
    return extract_orchestra_metrics(root)["observations"]


def test_parent_counts_and_completion_order_include_automatic_verifier(tmp_path):
    write(tmp_path, [call("orch_dispatch", {}, "dispatch"), ack(), call("orch_status", {"action": "status"}, "status"), call("orch_status", {"action": "history"}, "history"), report([(JOBS[0], "builder")]), sentinel(), report([(JOBS[1], "verifier")]), sentinel()])
    observed = observations(tmp_path)
    assert observed["dispatch_accepted"] == 1
    assert observed["status_actions"] == {"status": 1, "history": 1}
    completions = [event for event in observed["events"] if event["kind"] == "completion_sentinel"]
    assert completions[0]["jobs_without_recorded_return"] == [JOBS[1]]
    assert completions[1]["jobs_without_recorded_return"] == []
    assert completions[0]["reference"] == "artifacts/pi-sessions/parent.jsonl:6"
    assert completions[0]["timestamp"] == "2026-11-27T05:00:00+00:00"


def test_rejections_and_unidentified_dispatches_are_not_guessed(tmp_path):
    write(tmp_path, [ack(is_error=True, text="Rejected"), ack(text="Accepted without job identifiers", call_id="second"), sentinel()])
    observed = observations(tmp_path)
    assert observed["dispatch_accepted"] == 1
    completion = observed["events"][-1]
    assert completion["jobs_without_recorded_return"] is None


def test_parent_evidence_is_not_double_counted_with_harness_or_children(tmp_path):
    events = [call("orch_status", {"action": "status"}), ack()]
    write(tmp_path, events)
    write(tmp_path, events, "artifacts/harness/events.jsonl")
    write(tmp_path, events, "artifacts/pi-sessions/orchestra-worker-child.jsonl")
    observed = observations(tmp_path)
    assert observed["dispatch_accepted"] == 1
    assert observed["status_actions"] == {"status": 1}
    assert observed["sources"] == ["artifacts/pi-sessions/parent.jsonl"]


def test_harness_fallback_preserves_line_references_without_inventing_timing(tmp_path):
    write(tmp_path, [
        {"type": "tool_execution_start", "toolName": "orch_status", "toolCallId": "status", "args": {"action": "history"}},
        {"type": "tool_execution_end", "toolName": "orch_dispatch", "toolCallId": "dispatch", "isError": False, "result": {"content": [{"type": "text", "text": f"Jobs: {JOBS[0]} (builder)"}]}},
        {"type": "message_end", "message": str(sentinel()["message"])},
    ], "artifacts/harness/events.jsonl")
    observed = observations(tmp_path)
    assert observed["status_actions"] == {"history": 1}
    assert observed["events"][0]["timestamp"] is None
    assert observed["events"][-1]["reference"] == "artifacts/harness/events.jsonl:3"
    assert observed["events"][-1]["jobs_without_recorded_return"] == [JOBS[0]]


def test_missing_evidence_is_unavailable_not_zero(tmp_path):
    observed = observations(tmp_path)
    assert observed["available"] is False
    assert observed["dispatch_accepted"] is None
    assert observed["status_actions"] is None


def test_completion_requires_standalone_visible_parent_sentinel(tmp_path):
    write(tmp_path, [message("assistant", [
        {"type": "thinking", "thinking": "BENCH_PARENT_DONE"},
        {"type": "text", "text": "Example:\n```\nBENCH_PARENT_DONE\n```\n> BENCH_PARENT_DONE\nNot yet BENCH_PARENT_DONE"},
    ])])
    assert observations(tmp_path)["events"] == []


def test_copied_parent_sessions_and_repeated_tool_events_count_once(tmp_path):
    events = [{"type": "session", "id": "parent"}, call("orch_status", {"action": "status"}, "one"), call("orch_status", {"action": "status"}, "one"), call("orch_status", {"action": "status"}, "two"), ack(), ack()]
    write(tmp_path, events)
    write(tmp_path, events, "artifacts/pi-sessions/copied-parent.jsonl")
    observed = observations(tmp_path)
    assert observed["status_actions"] == {"status": 2}
    assert observed["dispatch_accepted"] == 1
    assert len(observed["sources"]) == 1


def test_unparseable_record_makes_completion_order_unknown(tmp_path):
    path = write(tmp_path, [ack(), sentinel()])
    lines = path.read_text().splitlines()
    path.write_text(lines[0] + "\nmalformed JSON\n\n" + lines[1] + "\n")
    observed = observations(tmp_path)
    assert observed["unparsed_records"] == ["artifacts/pi-sessions/parent.jsonl:2"]
    assert observed["events"][-1]["reference"] == "artifacts/pi-sessions/parent.jsonl:4"
    assert observed["events"][-1]["jobs_without_recorded_return"] is None


def test_formatter_shows_facts_references_and_unknowns_without_a_grade(tmp_path):
    from bench.reporting.formatters import _format_recorded_observations

    write(tmp_path, [call("orch_status", {"action": "history"}), ack(text="Accepted without job identifiers"), sentinel()])
    text = "\n".join(_format_recorded_observations(observations(tmp_path)))
    assert "accepted dispatches: 1" in text
    assert "history=1" in text
    assert "2026-11-27T05:00:00+00:00" in text
    assert "parent.jsonl:3" in text
    assert "jobs without recorded return=unknown" in text
    assert "grade" not in text.lower()
    assert "score" not in text.lower()
    assert "unavailable" in "\n".join(_format_recorded_observations({}))
