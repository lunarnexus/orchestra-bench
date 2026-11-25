# Completion Loop Regression Test Results

## Reproduction Command

```bash
cd experiments/terminal-bench && .venv/bin/python tests/test_completion_loop.py
```

## Test Cases

### final_marker_settled_zero_children — PASS

- result: `True`
- last_settle_status: `settled`
- virtual_elapsed: 0.0s

### delayed_children_return — PASS

- result: `True`
- last_settle_status: `settled`
- virtual_elapsed: 73.0s

### sequential_dispatch_generations — PASS

- result: `True`
- last_settle_status: `settled`
- virtual_elapsed: 10.0s

### buffered_message_updates_then_marker — FAIL

- result: `False`
- last_settle_status: `parent_not_done`
- virtual_elapsed: 1.0s
- _parent_doneish_seen: False
- **BUG DEMONSTRATED**: marker in stream lost to earlier message_end

## Actual Captured Events

### recovery

- total_events: `886`
- parent_doneish_seen: `True`
- dispatch_count: `2`
- last_event_type: `agent_settled`
- has_agent_settled: `True`
- text_has_marker: `True`
- text_preview: `

Completion report:

1. **First subagent (intern `4c83176bfd7b`)** — dispatched to read `/app/recov`

### parallel

- total_events: `857`
- parent_doneish_seen: `False`
- dispatch_count: `3`
- last_event_type: `message_update`
- has_agent_settled: `True`
- text_has_marker: `False`
- text_preview: `

The third subagent returned successfully. Let me verify the final result myself.

`
- message_start_count: `14`
- message_end_count: `13`
- stream_cut: `True`

## Root Cause Analysis

`_assistant_text_from_events()` prioritizes `final_text` (from `message_end`) over
`streamed` text (from `message_update`). When the stream is cut mid-`message_update`
(no `message_end` for the final message), an earlier `message_end`'s text wins,
losing the `BENCH_PARENT_DONE` marker that was only in the streamed delta.

**Proven bug**: In the parallel trial (857 events, 14 `message_start` vs 13
`message_end`), the final message was never completed. The 13th `message_end`
had text without `BENCH_PARENT_DONE`, so `_assistant_text_from_events` returned
that earlier text instead of the streamed text containing the marker.
`_parent_doneish_seen` → False → `wait_for_orchestra_children` keeps waiting → timeout.

**Unmeasured hypothesis**: The recovery trial (886 events) completed normally
with `agent_settled`, so its completion gate worked. The 300s timeout in both
rpc-300 trials was likely due to the status subprocess latency (10s timeout
per call) combined with the quiet window (45s) and grace (10s), not the
marker logic itself.

## Smallest Correction

In `_assistant_text_from_events()`: when the last event is a `message_update`
(stream cut), prefer the streamed text over an earlier `final_text` if the
streamed text is longer (indicating the final message was still being written).

```python
# In _assistant_text_from_events, after the for loop:
if final_text and streamed:
    # If the stream was cut (last event is message_update), the final
    # message_end is stale; prefer the more complete streamed text.
    if events and events[-1].get("type") == "message_update":
        if len(''.join(streamed)) > len(final_text):
            return ''.join(streamed)
    return final_text
return final_text or ''.join(streamed)
```
