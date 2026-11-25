# RPC delegated smoke with 180-second Harbor budget

- Fixture: `tasks/orchestra-dispatch-smoke/task.toml`, agent timeout 180 seconds.
- Adapter: `harbor_agents.orchestra_pi_rpc:OrchestraPiRpc`; existing completion timers retained.
- Model: `vllm/LOADED`, local endpoint `http://192.168.1.237:8000/v1`, API `openai-completions`.
- Command from test-area CWD:
  `PYTHONPATH=. .venv/bin/harbor run -p tasks/orchestra-dispatch-smoke -a harbor_agents.orchestra_pi_rpc:OrchestraPiRpc -m vllm/LOADED --ak model_api=openai-completions --ae VLLM_BASE_URL=http://192.168.1.237:8000/v1 --ae VLLM_API_KEY=<local-placeholder> -o results/orchestra-rpc-180 --yes`
- Reward 1.0; no Harbor exceptions; harness status `ok`, exit 0, settle status `settled`.
- Total CLI runtime approximately 126 seconds; agent phase 107.2 seconds.
- Subagent `f3a3c7f5966b` success return recorded at 13:56:01.571Z; parent subsequently responded with completion marker at 13:56:05.638Z.
- Parent also emitted an earlier marker just before the return message appeared in native JSONL. This demonstrates why the marker alone is not sufficient; child-status and wait checks remain important.
- Parent native session, harness summary/events/transcript, and Orchestra database collected.
- Trial: `results/orchestra-rpc-180/2026-10-10__13-55-10/orchestra-dispatch-smoke__5Uc8dnt/`.
- This proves one successful delegated workflow and clean shutdown with the reused RPC harness. Failure recovery and repeated delegation rounds remain untested live.
