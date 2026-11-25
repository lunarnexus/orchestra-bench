# TB2 Install Checks — break-filter-js-from-html

## Provenance
- Dataset: `terminal-bench` v2.0 (89 tasks, Harbor registry)
- Task: `terminal-bench/break-filter-js-from-html@latest` (schema_version 1.1)
- Image: `alexgshaw/break-filter-js-from-html:20251031` | Workdir: `/app`
- Note: registry has no per-task version tag; dataset-level version is 2.0

## Install validation (ONE container, original task image)
```
docker run --rm -v <bundle>:/tmp/orchestra-src:ro -v /tmp/rpc-test.sh:/tmp/rpc-test.sh:ro \
  alexgshaw/break-filter-js-from-html:20251031 bash /tmp/rpc-test.sh
```
Adapter `install()` steps (in order): apt-get curl → nvm+Node22 → npm pi@0.99.2 → pip setuptools wheel + orchestra (rev 3256d303) → mkdir/copy config+extension+skills

## Evidence
- `pi --version` → `0.99.2`
- Orchestra CLI installed (rev `3256d303cec9ab29eacf89fd926e9ae35a407c9b`)
- RPC `get_state` → `sessionId: 01a126cc-bf62-753f-87aa-948173072fc4`
- Extension loaded: `extension_ui_request widgetKey="orchestra"` in RPC output
- Task files unchanged: `filter.py` ddb2f57870fa1e3cf56d1db28b606164, `test_outputs.py` 8746e933c6fb76330b988c9edf1a82f1
- Clean teardown: process killed, container exited 0

## Next live command
```
PYTHONPATH=. .venv/bin/harbor run -p tasks/break-filter-js-from-html \
  -a harbor_agents.orchestra_pi_tb2:OrchestraPiTB2 -m vllm/LOADED \
  --ak model_api=openai-completions \
  --ae VLLM_BASE_URL=http://192.168.1.237:8000/v1 \
  --ae VLLM_API_KEY=vllm \
  -o results/tb2-break-filter --yes
```
