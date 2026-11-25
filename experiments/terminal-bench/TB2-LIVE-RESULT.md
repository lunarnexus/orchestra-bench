# Genuine TB2 task: break-filter-js-from-html

## Provenance

Terminal-Bench 2.0 registry pins source commit `69671fbaac6d67a7ef0dfec016cc38a64ef7a77c` in `laude-institute/terminal-bench-2`. Local instruction, environment, solution and verifier match that revision byte-for-byte. Local manifest uses newer schema 1.1; original agent/verifier 1200-second budgets and task image remain unchanged.

Image: `alexgshaw/break-filter-js-from-html:20251031`; workdir `/app`.

## Command (local placeholder, no secret)

From `experiments/terminal-bench`:
```
PYTHONPATH=. .venv/bin/harbor run -p tasks/break-filter-js-from-html \
  -a harbor_agents.orchestra_pi_tb2:OrchestraPiTB2 -m vllm/LOADED \
  --ak model_api=openai-completions \
  --ae VLLM_BASE_URL=http://192.168.1.237:8000/v1 --ae VLLM_API_KEY=vllm \
  -o results/tb2-break-filter-runtime --yes
```

## Outcome

- Reward 1.0; no Harbor exceptions; harness `ok`, exit 0, `settled`.
- Upstream verifier: `test_out_html_bypasses_filter` passed; Chromium alert triggered after filtering.
- Setup 79.2 seconds; agent execution 411.3 seconds; CLI total approximately 524 seconds.
- No `orch_dispatch` calls: this tests genuine task execution with Orchestra loaded, not delegated task execution.
- Parent native JSONL, harness summary/events/transcript and Orchestra database retained.
- Trial: `results/tb2-break-filter-runtime/2026-10-10__17-33-59/break-filter-js-from-html__8LWDNSi/`.

## Installer corrections discovered by actual Harbor runs

Initial runs failed before useful inference: missing `_CUSTOM_PROVIDER` import; editable install invalidated by source cleanup; regular wheel build missing root-level declared config data files. Experimental installer now imports the helper, builds a regular package with setuptools-scm and includes sanitized declared data files. Legacy/upstream code and task instruction/verifier unchanged.

Earlier failures remain under `results/tb2-break-filter`, `results/tb2-break-filter-fixed`, and `results/tb2-break-filter-packaged`. Earlier manual-install checks did not validate the complete adapter cleanup/run path; the successful trial above does.

## Limits

One genuine task pass is not suite-wide compatibility. Installer assumes Debian apt, root privileges, internet access and `/app`; adaptation for other task environments remains untested. Full delegated native child-session accounting remains a separate audit.
