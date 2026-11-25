# RPC slash and interactive-parent probes

## No-model slash probe

Executed `run_part1_no_model_slash()` in `probes/interaction-slash/test_interaction_slash.py` after correcting its test cleanup order (read stderr only after process shutdown).

Pi RPC registered `/orch`; `/orch doctor`, `/orch roles`, `/orch on`, `/orch orchestrate`, and `/orch off` each returned success with disposition `handled`. Zero `agent_start` events; elapsed 7.3 seconds. Raw command/response events and results: `probes/interaction-slash/part1-events.jsonl`, `part1-result.json`.

This validates handler execution without inference. It does not prove full human-visible notification text or durable per-command mode-state capture; command-only native session persistence is not guaranteed.

## User input during child work

Executed `probes/interaction-slash/test_part2_model.py` using `vllm/LOADED`, local endpoint and existing installed smoke image. Test success condition waits for acknowledgement, automatic child return, then settlement—not merely the first settled turn.

- Elapsed 60.46 seconds; no probe error.
- Same initial/final session: `01a128d5-83b9-764d-931f-22ae4083cb5a`.
- Authoritative CLI confirmed one active child at input injection.
- Second actual user prompt was queued through RPC, acknowledged as `interaction-check` while child work continued.
- Subagent `320355ef60e6` ran sleep20+file-write, completed successfully; automatic report reached parent; parent acknowledged result and settled.
- Parent/child native JSONL persisted separately via bind mounts under `probes/interaction-slash/parent-sessions` and `child-sessions`. These directories also retain the earlier incomplete probe attempt; identify the successful session by ID above.
- Evidence: `part2-events.jsonl`, `part2-results.json`, `part2-messages.json`.

The first interaction attempt stopped at initial settlement and was incomplete. The corrected attempt above proves the interaction requirement. Source summary parsing was corrected to use stored session IDs and full message-end acknowledgement/return records; no extra model rerun needed.

## Boundary

This is a direct in-container Pi RPC probe, not external interactive stdin through Harbor. Harbor can host that persistent in-container session; its current CLI wrapper does not expose a user-input bridge. Core/legacy/upstream code unchanged.
