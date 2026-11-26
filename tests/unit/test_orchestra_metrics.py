"""Orchestra2 behavior metrics; legacy bracket summaries are not completion evidence."""
import json
from pathlib import Path

from bench.reporting.orchestra_metrics import extract_orchestra_metrics
from tests.unit.test_orchestra2_metrics import saved_events, write_events


def test_missing_artifacts_leave_metrics_unknown(tmp_path):
    m = extract_orchestra_metrics(tmp_path)
    assert m["dispatch_attempts"] is None
    assert m["child_sessions"]["completed"] is None


def test_unknown_dispatch_outcome_is_not_accepted(tmp_path):
    events = saved_events()[:3]
    del events[-1]["message"]["isError"]
    write_events(tmp_path, events)
    m = extract_orchestra_metrics(tmp_path)
    assert m["dispatch_attempts"] == 1
    assert m["dispatch_accepted"] == 0
    assert m["dispatch_rejected"] == 0


def test_rejected_dispatch_does_not_start_children(tmp_path):
    write_events(tmp_path, saved_events()[:3])
    m = extract_orchestra_metrics(tmp_path)
    assert m["dispatch_rejected"] == 1
    assert m["roles_started"] == []
    assert m["child_sessions"]["active"] == 0
    assert m["child_sessions"]["inferred_active"] == 0


def test_empty_rejection_uses_fallback_reason(tmp_path):
    events = saved_events()[:3]
    events[-1]["message"]["content"] = []
    write_events(tmp_path, events)
    assert extract_orchestra_metrics(tmp_path)["dispatch_rejection_reasons"] == {"dispatch was not accepted": 1}


def test_concrete_rejection_reason_is_preserved(tmp_path):
    events = saved_events()[:3]
    events[-1]["message"]["content"][0]["text"] = "dispatch was not accepted: model concurrency limit exceeded"
    write_events(tmp_path, events)
    assert extract_orchestra_metrics(tmp_path)["dispatch_rejection_reasons"] == {"model concurrency limit exceeded": 1}


def test_same_source_repeat_is_a_real_attempt(tmp_path):
    events = saved_events()[:5]
    write_events(tmp_path, events)
    m = extract_orchestra_metrics(tmp_path)
    assert m["dispatch_attempts"] == 2
    assert m["duplicate_same_slice_dispatches"] == 1


def test_copied_worker_transcripts_do_not_stay_active_after_return(tmp_path):
    write_events(tmp_path, saved_events())
    root = tmp_path / "artifacts/pi-sessions"
    for number in range(4):
        event = {"type": "session", "id": f"orchestra-worker-job-{number}"}
        (root / f"orchestra-worker-job-{number}.jsonl").write_text(json.dumps(event) + "\n")
    (root / "copied").mkdir()
    (root / "copied/orchestra-worker-job-0.jsonl").write_bytes((root / "orchestra-worker-job-0.jsonl").read_bytes())
    m = extract_orchestra_metrics(tmp_path)
    assert m["child_sessions"]["completed"] == 4
    assert m["child_sessions"]["active"] == 0


def test_outstanding_job_not_hidden_by_other_automatic_returns(tmp_path):
    events = saved_events()[:-1]
    write_events(tmp_path, events)
    m = extract_orchestra_metrics(tmp_path)
    assert m["dispatch_accepted"] == 2
    assert m["child_sessions"]["completed"] == 2
    assert m["child_sessions"]["inferred_active"] == 2


def test_two_jobs_with_same_role_in_one_return_are_distinct(tmp_path):
    events = saved_events()[:6]
    events[-1]["message"]["content"][0]["text"] = "Orchestra return (all_succeeded):\n\nStep 1 — intern [succeeded]\nOK\n\nStep 2 — intern [succeeded]\nOK"
    write_events(tmp_path, events)
    assert extract_orchestra_metrics(tmp_path)["child_sessions"]["completed"] == 2


def test_failure_header_is_not_overridden_by_pass_in_child_prose(tmp_path):
    write_events(tmp_path, [{"type": "message", "message": {"role": "user", "content": [{"type": "text", "text": "Orchestra return (failed):\n\nStep 1 — verifier [failed]\nverdict: PASS\nstatus: done"}]}}])
    m = extract_orchestra_metrics(tmp_path)
    assert m["child_sessions"]["failed"] == 1
    assert m["child_sessions"]["completed"] == 0


def test_legacy_bracket_summary_is_not_completion(tmp_path):
    events = saved_events()[:5]
    events.append({"type": "message", "message": {"role": "user", "content": [{"type": "text", "text": "[orchestra: builder abc123 success]"}]}})
    write_events(tmp_path, events)
    assert extract_orchestra_metrics(tmp_path)["child_sessions"]["completed"] == 0


def test_nested_metric_aliases_match(tmp_path):
    write_events(tmp_path, saved_events())
    m = extract_orchestra_metrics(tmp_path)
    assert m["dispatch"]["accepted"] == m["dispatch_accepted"]
    assert m["children"]["sessions"] == m["child_sessions"]
    assert m["children"]["returns"] == m["child_returns"]
    assert m["roles"]["returned"] == m["roles_returned"]


def test_tool_activity_is_reported_when_orchestra_disabled(tmp_path):
    write_events(tmp_path, saved_events())
    (tmp_path / "result.json").write_text(json.dumps({"details": {"provenance": {"orchestra": False}}}))
    assert extract_orchestra_metrics(tmp_path)["tool_activity"]["detected"] is True
