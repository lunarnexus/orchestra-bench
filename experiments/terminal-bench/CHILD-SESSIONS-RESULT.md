# Child Sessions — Separate Collection (config/capture correction)

Children now write native Pi sessions to `/logs/agent/orchestra/child-sessions`,
separate from parent `/logs/agent/pi/sessions`, collected separately. No child files
in the parent folder, so Harbor's newest-trajectory pick keeps the parent.

## Change (config-only; no image rebuild, no upstream edits, `_ENTRYPOINT` untouched)

- pi command in `bundles/orchestra-config/agent-catalog.yaml` gains
  `--session-dir /logs/agent/orchestra/child-sessions` via narrow runtime rewrite;
  `harbor_agents/orchestra_pi_rpc.py` seam `_build_child_session_catalog_text()`
  safe-YAML-parses the loaded catalog, rewrites only the pi command list, verifies
  whole-config preservation, uploads to `/opt/orchestra-config/agent-catalog.yaml`
  (baked-identical source) after pre-creating the child dir.

## Pinned-launch verification

- Pi 0.99.2 (image) `pi --help`: `--session-dir <dir>` supported; session file =
  `{timestamp}_{session-id}.jsonl`. Pinned `_with_pi_worker_session` +
  `expand_command_template` pass the command list through verbatim; functional
  check produced `pi --session-id orchestra-worker-abc123 --session-dir /logs/agent/orchestra/child-sessions --model vllm/LOADED -p test prompt`.

## Trial (one, sequential, cached RPC adapter, vllm/LOADED, existing 300s budget)

`PYTHONPATH=. .venv/bin/harbor run -p tasks/orchestra-parallel-smoke -a harbor_agents.orchestra_pi_rpc:OrchestraPiRpc -m vllm/LOADED --ak model_api=openai-completions --ae VLLM_BASE_URL=http://192.168.1.237:8000/v1 --ae VLLM_API_KEY=vllm -o results/orchestra-child-sessions --yes`

Reward 1.0; harness ok / exit 0 / settled; CLI wall 2m50s.

## Evidence — `results/orchestra-child-sessions/2026-10-11__01-54-30/orchestra-parallel-smoke__jQQNB7G/`

- 3 child JSONL in `agent/orchestra/child-sessions/`, session ids map 1:1 to DB
  `runs.worker_session_id` (all `done`): 16f2c4b5d945, bdd7f2e78090, f0f5473ec852;
  each with thinking (3), toolCalls (2/2/3), toolResults (2/2/3), usage (3 each).
- Parent `agent/pi/sessions/`: exactly 1 file (parent only); trajectory `session_id`
  = parent `01a128ab-5a9e-72db-a6a7-1eba71f4fcf4`. All 3 returns delivered:
  `[orchestra: 2 subagents returned]` (16f2c4b5d945 + bdd7f2e78090) + individual
  `[orchestra: intern f0f5473ec852 success]`.

## Offline checks

- `tests/verify_child_sessions.py`: 5/5 PASS (source catalog, narrow rewrite + whole-config
  preservation, parent path preserved, upload seam, pinned launch).
- `tests/verify_orchestra_pi_rpc.py`: 13/13 PASS (no regression).
