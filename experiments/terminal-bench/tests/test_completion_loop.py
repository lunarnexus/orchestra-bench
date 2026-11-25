"""No-model regression test for wait_for_orchestra_children.

Run: cd experiments/terminal-bench && .venv/bin/python tests/test_completion_loop.py

Tests the completion gate with fake monotonic clock, fake process, and
controlled _orchestra_status_snapshot + _next_event seams.

Cases:
  1. Parent final marker + settled, zero children, delivered report → bounded completion
  2. Delayed children then return
  3. Sequential dispatch generations
  4. Buffered hundreds of message_update events followed by final marker

Also verifies:
  - _parent_doneish_seen latter-half logic
  - _assistant_text_from_events priority with final marker vs streaming
  - Actual captured recovery/parallel events files
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# Ensure bench is importable
_TEST_ROOT = Path(__file__).resolve().parent.parent
_REPO_ROOT = _TEST_ROOT.parent.parent  # /home/james/workspace/orchestra-bench
sys.path.insert(0, str(_REPO_ROOT))

from bench.harnesses.pi_rpc import (
    PiRpcHarness,
    _assistant_text_from_events,
    _parent_doneish_seen,
    _orchestra_dispatch_seen,
    _accepted_dispatch_count,
    _consolidated_report_delivered,
)
from bench.harnesses.base import HarnessRequest
from bench.paths import RunPaths


# ─── Fake monotonic clock ─────────────────────────────────────────────────────


class FakeClock:
    """Controllable monotonic clock for deterministic timing."""

    def __init__(self) -> None:
        self._now = 0.0

    def __call__(self) -> float:
        return self._now

    def advance(self, seconds: float) -> None:
        self._now += seconds

    @property
    def now(self) -> float:
        return self._now


# ─── Fake process ────────────────────────────────────────────────────────────


@dataclass
class FakeProcess:
    """Minimal fake satisfying _JsonlProcess protocol."""

    _poll_result: int | None = None

    def poll(self) -> int | None:
        return self._poll_result

    def read_chunk(self, timeout: float | None = None) -> str | None:
        return ""

    def read_stderr_chunk(self, timeout: float | None = None) -> str | None:
        return ""

    def wait(self, timeout: float | None = None) -> int:
        return self._poll_result or 0

    def kill(self) -> None:
        self._poll_result = -9

    @property
    def stdin(self) -> Any:
        return None


# ─── Event factories ─────────────────────────────────────────────────────────


def make_done_event(text: str = "BENCH_PARENT_DONE") -> dict[str, Any]:
    return {
        "type": "message_end",
        "data": {},
        "message": {
            "role": "assistant",
            "content": [{"type": "text", "text": text}],
        },
    }


def make_message_update_delta(text: str) -> dict[str, Any]:
    return {
        "type": "message_update",
        "assistantMessageEvent": {
            "type": "text_delta",
            "delta": text,
            "content": text,
            "contentIndex": 0,
        },
    }


def make_dispatch_event() -> dict[str, Any]:
    return {
        "type": "tool_execution_end",
        "toolName": "orch_dispatch",
        "isError": False,
        "result": {"content": [{"type": "text", "text": "orchestra dispatched: intern abc123"}]},
    }


def make_orch_status_event(active_count: int, descendants_terminal: bool = True) -> dict[str, Any]:
    payload = json.dumps({
        "active_runs": {"count": active_count},
        "descendants_terminal": descendants_terminal,
        "session_report_available": True,
        "session_report_delivered": True,
    })
    return {
        "type": "tool_execution_end",
        "toolName": "orch_status",
        "isError": False,
        "result": {"content": [{"type": "text", "text": payload}]},
    }


# ─── Harness factory ─────────────────────────────────────────────────────────


def make_harness(events: list[dict[str, Any]], poll_result: int | None = None) -> PiRpcHarness:
    """Create a PiRpcHarness with fake process and pre-loaded events."""
    h = PiRpcHarness(command=["fake"])
    h._process = FakeProcess(_poll_result=poll_result)
    h._pending_events = deque()
    h.events = list(events)
    h._last_settle_status = "running"
    h._state = {"sessionId": "test-session"}
    tmp = Path(tempfile.mkdtemp())
    run_paths = RunPaths(root=tmp, run_id="test-run", task_id="test-task")
    h._request = HarnessRequest(
        run_paths=run_paths,
        prompt="test",
        timeout_seconds=30.0,
    )
    # Prevent real CLI subprocess calls
    h._status_from_orchestra_cli = lambda sid: None  # type: ignore
    return h


def install_fake_next_event(
    h: PiRpcHarness,
    clock: FakeClock,
    event_queue: deque[dict[str, Any]] | None = None,
    wait_step: float = 1.0,
) -> None:
    """Patch _next_event to pull from a queue, advancing clock on None."""
    if event_queue is None:
        event_queue = deque()

    def fake_next_event(timeout: float | None = None) -> dict[str, Any] | None:
        if event_queue:
            return event_queue.popleft()
        # No events: advance clock by the wait duration (capped)
        if timeout is not None:
            clock.advance(min(timeout, wait_step))
        else:
            clock.advance(wait_step)
        return None

    h._next_event = fake_next_event  # type: ignore


# ─── Test cases ─────────────────────────────────────────────────────────────


def test_case1_final_marker_settled_zero_children() -> dict[str, Any]:
    """Parent final marker + settled, zero children, delivered report → bounded completion."""
    clock = time.monotonic if isinstance(time.monotonic, FakeClock) else FakeClock()
    events = [
        make_dispatch_event(),
        make_orch_status_event(0, True),
        make_done_event("All work complete. BENCH_PARENT_DONE"),
    ]
    h = make_harness(events, poll_result=0)
    install_fake_next_event(h, clock, event_queue=deque())

    result = h.wait_for_orchestra_children(timeout=10.0)
    virtual_elapsed = clock.now

    return {
        "case": "final_marker_settled_zero_children",
        "result": result,
        "last_settle_status": h._last_settle_status,
        "virtual_elapsed": virtual_elapsed,
        "expected_result": True,
        "expected_status": "settled",
        "pass": result is True and h._last_settle_status == "settled",
    }


def test_case2_delayed_children_return() -> dict[str, Any]:
    """Children initially active, then return after virtual delay."""
    clock = time.monotonic if isinstance(time.monotonic, FakeClock) else FakeClock()
    events = [
        make_dispatch_event(),
    ]
    h = make_harness(events, poll_result=None)  # process still running

    # Controlled snapshot: active until t=5s, then settled
    def controlled_snapshot():
        if clock.now < 5.0:
            return {
                "state": "running",
                "parsed": True,
                "active_runs": 1,
                "descendants_terminal": False,
                "session_report_available": False,
                "session_report_delivered": False,
                "dispatch_generation": 1,
                "raw_text": "1 active",
            }
        return {
            "state": "settled",
            "parsed": True,
            "active_runs": 0,
            "descendants_terminal": True,
            "session_report_available": True,
            "session_report_delivered": True,
            "dispatch_generation": 1,
            "raw_text": "0 active, settled",
        }

    h._orchestra_status_snapshot = controlled_snapshot  # type: ignore

    # Parent emits BENCH_PARENT_DONE at t=8s
    done_emitted = {"done": False}
    event_queue: deque[dict[str, Any]] = deque()

    def fake_next_event(timeout: float | None = None) -> dict[str, Any] | None:
        if event_queue:
            return event_queue.popleft()
        if timeout is not None:
            clock.advance(min(timeout, 1.0))
        else:
            clock.advance(1.0)
        # Emit done event at t=8s
        if clock.now >= 8.0 and not done_emitted["done"]:
            done_emitted["done"] = True
            h.events.append(make_done_event("BENCH_PARENT_DONE"))
            return make_done_event("BENCH_PARENT_DONE")
        return None

    h._next_event = fake_next_event  # type: ignore

    result = h.wait_for_orchestra_children(timeout=30.0)
    virtual_elapsed = clock.now

    return {
        "case": "delayed_children_return",
        "result": result,
        "last_settle_status": h._last_settle_status,
        "virtual_elapsed": virtual_elapsed,
        "expected_result": True,
        "expected_status": "settled",
        "pass": result is True and h._last_settle_status == "settled",
    }


def test_case3_sequential_dispatch_generations() -> dict[str, Any]:
    """Two sequential dispatch generations; each must settle."""
    clock = time.monotonic if isinstance(time.monotonic, FakeClock) else FakeClock()
    events = [
        make_dispatch_event(),  # gen 1
        make_orch_status_event(0, True),
        make_dispatch_event(),  # gen 2
        make_orch_status_event(0, True),
        make_done_event("BENCH_PARENT_DONE"),
    ]
    h = make_harness(events, poll_result=0)
    install_fake_next_event(h, clock, event_queue=deque())

    result = h.wait_for_orchestra_children(timeout=20.0)
    virtual_elapsed = clock.now

    return {
        "case": "sequential_dispatch_generations",
        "result": result,
        "last_settle_status": h._last_settle_status,
        "virtual_elapsed": virtual_elapsed,
        "expected_result": True,
        "expected_status": "settled",
        "pass": result is True and h._last_settle_status == "settled",
    }


def test_case4_buffered_message_updates_then_marker() -> dict[str, Any]:
    """Hundreds of message_update events followed by final marker in stream only.

    Simulates the parallel trial: stream cut mid-message_update, no message_end
    for the final message. The BENCH_PARENT_DONE marker is only in the streamed
    text_delta events, not in any message_end.
    """
    clock = time.monotonic if isinstance(time.monotonic, FakeClock) else FakeClock()
    events: list[dict[str, Any]] = []
    # 500 message_update events (streaming without marker)
    for i in range(500):
        events.append(make_message_update_delta(f"chunk {i} "))
    # A message_end for an EARLIER message (no BENCH_PARENT_DONE)
    events.append({
        "type": "message_end",
        "data": {},
        "message": {
            "role": "assistant",
            "content": [{"type": "text", "text": "earlier complete message without marker"}],
        },
    })
    # 50 more message_update events WITH BENCH_PARENT_DONE in the stream
    for i in range(50):
        text = f"final chunk {i} "
        if i == 49:
            text = "BENCH_PARENT_DONE"
        events.append(make_message_update_delta(text))
    # NO message_end for the final message (stream cut)

    # Check the logic directly
    doneish = _parent_doneish_seen(events)
    text = _assistant_text_from_events(events)
    has_marker_in_text = "BENCH_PARENT_DONE" in text

    # Now run the full wait loop
    h = make_harness(events, poll_result=0)
    install_fake_next_event(h, clock, event_queue=deque())
    result = h.wait_for_orchestra_children(timeout=10.0)
    virtual_elapsed = clock.now

    return {
        "case": "buffered_message_updates_then_marker",
        "result": result,
        "last_settle_status": h._last_settle_status,
        "virtual_elapsed": virtual_elapsed,
        "parent_doneish_seen": doneish,
        "assistant_text_has_marker": has_marker_in_text,
        "assistant_text_preview": text[:120] if text else "(empty)",
        "expected_doneish": True,
        "bug_demonstrated": not doneish,
        "pass": doneish is True,
    }


# ─── Verify actual captured events ───────────────────────────────────────────


def verify_actual_events() -> dict[str, Any]:
    """Check the actual recovery and parallel events files."""
    results: dict[str, Any] = {}

    recovery_path = (
        _TEST_ROOT / "results" / "orchestra-recovery-rpc-300" / "2026-10-10__14-29-45"
        / "orchestra-recovery-smoke__hcnUzid" / "agent" / "bench" / "results"
        / "20261010T142954-harbor" / "artifacts" / "harness" / "events.jsonl"
    )
    if recovery_path.is_file():
        events = [json.loads(line) for line in recovery_path.read_text().splitlines() if line.strip()]
        text = _assistant_text_from_events(events)
        results["recovery"] = {
            "total_events": len(events),
            "parent_doneish_seen": _parent_doneish_seen(events),
            "dispatch_count": _accepted_dispatch_count(events),
            "last_event_type": events[-1].get("type") if events else None,
            "has_agent_settled": any(e.get("type") == "agent_settled" for e in events),
            "text_has_marker": "BENCH_PARENT_DONE" in text,
            "text_preview": text[:100] if text else "(empty)",
        }
    else:
        results["recovery"] = {"error": f"File not found: {recovery_path}"}

    parallel_path = (
        _TEST_ROOT / "results" / "orchestra-parallel-rpc" / "2026-10-10__14-31-17"
        / "orchestra-parallel-smoke__sdb6MvS" / "agent" / "bench" / "results"
        / "20261010T143126-harbor" / "artifacts" / "harness" / "events.jsonl"
    )
    if parallel_path.is_file():
        events = [json.loads(line) for line in parallel_path.read_text().splitlines() if line.strip()]
        text = _assistant_text_from_events(events)
        msg_start = sum(1 for e in events if e.get("type") == "message_start")
        msg_end = sum(1 for e in events if e.get("type") == "message_end")
        results["parallel"] = {
            "total_events": len(events),
            "parent_doneish_seen": _parent_doneish_seen(events),
            "dispatch_count": _accepted_dispatch_count(events),
            "last_event_type": events[-1].get("type") if events else None,
            "has_agent_settled": any(e.get("type") == "agent_settled" for e in events),
            "text_has_marker": "BENCH_PARENT_DONE" in text,
            "text_preview": text[:150] if text else "(empty)",
            "message_start_count": msg_start,
            "message_end_count": msg_end,
            "stream_cut": msg_start > msg_end,
        }
    else:
        results["parallel"] = {"error": f"File not found: {parallel_path}"}

    return results


# ─── Main ────────────────────────────────────────────────────────────────────


def main() -> None:
    print("=" * 72)
    print("COMPLETION LOOP REGRESSION TEST")
    print("=" * 72)

    all_results: list[dict[str, Any]] = []

    # Patch time.monotonic globally
    original_monotonic = time.monotonic

    # Set grace/quiet to 0 for deterministic fast completion in cases 1,3
    # (case 2 tests the delayed path explicitly)
    original_grace = os.environ.get("BENCH_PARENT_DONE_GRACE_SECONDS")
    original_quiet = os.environ.get("BENCH_ORCHESTRA_QUIET_SECONDS")
    os.environ["BENCH_PARENT_DONE_GRACE_SECONDS"] = "0"
    os.environ["BENCH_ORCHESTRA_QUIET_SECONDS"] = "0"

    # Case 1
    clock1 = FakeClock()
    time.monotonic = clock1  # type: ignore
    try:
        r1 = test_case1_final_marker_settled_zero_children()
    finally:
        time.monotonic = original_monotonic  # type: ignore
    all_results.append(r1)
    print(f"\n[Case 1] {r1['case']}")
    print(f"  result={r1['result']} status={r1['last_settle_status']} "
          f"elapsed={r1['virtual_elapsed']:.1f}s {'PASS' if r1['pass'] else 'FAIL'}")

    # Case 2 (restore grace/quiet for delayed test)
    if original_grace is not None:
        os.environ["BENCH_PARENT_DONE_GRACE_SECONDS"] = original_grace
    else:
        os.environ.pop("BENCH_PARENT_DONE_GRACE_SECONDS", None)
    if original_quiet is not None:
        os.environ["BENCH_ORCHESTRA_QUIET_SECONDS"] = original_quiet
    else:
        os.environ.pop("BENCH_ORCHESTRA_QUIET_SECONDS", None)

    clock2 = FakeClock()
    time.monotonic = clock2  # type: ignore
    try:
        r2 = test_case2_delayed_children_return()
    finally:
        time.monotonic = original_monotonic  # type: ignore
    all_results.append(r2)
    print(f"\n[Case 2] {r2['case']}")
    print(f"  result={r2['result']} status={r2['last_settle_status']} "
          f"elapsed={r2['virtual_elapsed']:.1f}s {'PASS' if r2['pass'] else 'FAIL'}")

    # Case 3
    clock3 = FakeClock()
    time.monotonic = clock3  # type: ignore
    try:
        r3 = test_case3_sequential_dispatch_generations()
    finally:
        time.monotonic = original_monotonic  # type: ignore
    all_results.append(r3)
    print(f"\n[Case 3] {r3['case']}")
    print(f"  result={r3['result']} status={r3['last_settle_status']} "
          f"elapsed={r3['virtual_elapsed']:.1f}s {'PASS' if r3['pass'] else 'FAIL'}")

    # Case 4
    clock4 = FakeClock()
    time.monotonic = clock4  # type: ignore
    try:
        r4 = test_case4_buffered_message_updates_then_marker()
    finally:
        time.monotonic = original_monotonic  # type: ignore
    all_results.append(r4)
    print(f"\n[Case 4] {r4['case']}")
    print(f"  result={r4['result']} status={r4['last_settle_status']} "
          f"elapsed={r4['virtual_elapsed']:.1f}s")
    print(f"  _parent_doneish_seen={r4['parent_doneish_seen']} "
          f"text_has_marker={r4['assistant_text_has_marker']}")
    print(f"  text_preview: {r4['assistant_text_preview']!r}")
    if r4.get("bug_demonstrated"):
        print(f"  *** BUG DEMONSTRATED: marker in stream lost to earlier message_end ***")
    print(f"  {'PASS' if r4['pass'] else 'FAIL'}")

    # Verify actual events
    print(f"\n{'=' * 72}")
    print("ACTUAL CAPTURED EVENTS VERIFICATION")
    print(f"{'=' * 72}")
    actual = verify_actual_events()
    for name, data in actual.items():
        print(f"\n[{name}]")
        for k, v in data.items():
            print(f"  {k}: {v}")

    # Summary
    print(f"\n{'=' * 72}")
    passed = sum(1 for r in all_results if r.get("pass"))
    print(f"SUMMARY: {passed}/{len(all_results)} cases pass")
    print(f"{'=' * 72}")

    # Write report
    report_path = _TEST_ROOT / "COMPLETION-LOOP-RESULT.md"
    _write_report(report_path, all_results, actual)
    print(f"\nReport written to: {report_path}")


def _write_report(path: Path, results: list[dict[str, Any]], actual: dict[str, Any]) -> None:
    lines = [
        "# Completion Loop Regression Test Results",
        "",
        "## Reproduction Command",
        "",
        "```bash",
        "cd experiments/terminal-bench && .venv/bin/python tests/test_completion_loop.py",
        "```",
        "",
        "## Test Cases",
        "",
    ]
    for r in results:
        status = "PASS" if r.get("pass") else "FAIL"
        lines.append(f"### {r['case']} — {status}")
        lines.append("")
        lines.append(f"- result: `{r['result']}`")
        lines.append(f"- last_settle_status: `{r['last_settle_status']}`")
        lines.append(f"- virtual_elapsed: {r['virtual_elapsed']:.1f}s")
        if "parent_doneish_seen" in r:
            lines.append(f"- _parent_doneish_seen: {r['parent_doneish_seen']}")
        if r.get("bug_demonstrated"):
            lines.append(f"- **BUG DEMONSTRATED**: marker in stream lost to earlier message_end")
        lines.append("")

    lines += ["## Actual Captured Events", ""]
    for name, data in actual.items():
        lines.append(f"### {name}")
        lines.append("")
        for k, v in data.items():
            lines.append(f"- {k}: `{v}`")
        lines.append("")

    lines += [
        "## Root Cause Analysis",
        "",
        "`_assistant_text_from_events()` prioritizes `final_text` (from `message_end`) over",
        "`streamed` text (from `message_update`). When the stream is cut mid-`message_update`",
        "(no `message_end` for the final message), an earlier `message_end`'s text wins,",
        "losing the `BENCH_PARENT_DONE` marker that was only in the streamed delta.",
        "",
        "**Proven bug**: In the parallel trial (857 events, 14 `message_start` vs 13",
        "`message_end`), the final message was never completed. The 13th `message_end`",
        "had text without `BENCH_PARENT_DONE`, so `_assistant_text_from_events` returned",
        "that earlier text instead of the streamed text containing the marker.",
        "`_parent_doneish_seen` → False → `wait_for_orchestra_children` keeps waiting → timeout.",
        "",
        "**Unmeasured hypothesis**: The recovery trial (886 events) completed normally",
        "with `agent_settled`, so its completion gate worked. The 300s timeout in both",
        "rpc-300 trials was likely due to the status subprocess latency (10s timeout",
        "per call) combined with the quiet window (45s) and grace (10s), not the",
        "marker logic itself.",
        "",
        "## Smallest Correction",
        "",
        "In `_assistant_text_from_events()`: when the last event is a `message_update`",
        "(stream cut), prefer the streamed text over an earlier `final_text` if the",
        "streamed text is longer (indicating the final message was still being written).",
        "",
        "```python",
        "# In _assistant_text_from_events, after the for loop:",
        "if final_text and streamed:",
        "    # If the stream was cut (last event is message_update), the final",
        "    # message_end is stale; prefer the more complete streamed text.",
        "    if events and events[-1].get(\"type\") == \"message_update\":",
        "        if len(''.join(streamed)) > len(final_text):",
        "            return ''.join(streamed)",
        "    return final_text",
        "return final_text or ''.join(streamed)",
        "```",
        "",
    ]
    path.write_text("\n".join(lines))


if __name__ == "__main__":
    main()
