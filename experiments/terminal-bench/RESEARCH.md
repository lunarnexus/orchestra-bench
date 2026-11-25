# Integration research and session handoff

## Current state

Only a test/documentation area has been created. No Harbor installation, integration implementation, or live model evaluation has been performed. Earlier replies overclaimed the research depth and conflated benchmark trial concurrency with Orchestra subagent delegation; those claims should not guide implementation.

Branch: `terminal-bench`.

Existing uncommitted changes were present before creating this area:

- `bench/runtime.py`
- `config/orchestra/agent-catalog.yaml`
- `config/orchestra/config.yaml`
- `docker/Dockerfile`
- `scripts/run_temp.sh`
- `tests/unit/test_runtime.py`

Do not overwrite, revert, or assume ownership of those changes.

## Orchestra evidence

Local source: `/home/james/workspace/orchestra`.

Read completely in this session:

- `AGENTS.md`
- `README.md`
- `docs/ARCHITECTURE.md`
- `docs/DECISIONS.md`
- `docs/plugin_creation.md`
- `skills/orch-orchestrator/SKILL.md`
- `skills/orchestrator/SKILL.md`
- `config.yaml`
- `agent-catalog.yaml`
- `src/orchestra/harnesses/pi.py`
- `src/orchestra/harnesses/subprocess.py`
- `docs/research/orchestration_value_benchmarks.md`

The research document contains proposals that conflict with current approved decisions (such as selective rather than default structured delegation). Treat it as research, not product authority. `docs/DECISIONS.md` is authoritative. Some plugin-guide details also lag the architecture/decisions, notably simple `on` versus full `orchestrate` mode.

### Actual execution model

- Orchestra is an agent-agnostic Python control plane with thin host adapters.
- Parent owns decomposition, sequencing, approvals, artifacts, synthesis, and final judgment. Structured dispatch transfers bounded scope to subagents; the parent does not duplicate their assigned work.
- `off`, `on`, and `orchestrate` are distinct modes. `on` enables simple dispatch; `orchestrate` also injects main-session skills.
- SPSI injects role skills into request-time instruction material rather than persistent conversation messages.
- Role catalog selects harness/model/skills/environment. Parent-context handoff is opt-in.
- Independent read-only/file-disjoint slices can run concurrently; dependent work remains sequential.
- Dispatch acknowledges promptly. Detached supervisors manage subprocesses, limits, timeouts, and terminal state.
- Optional successful-builder chains launch a verifier. Returns consolidate by exact owning session after active subagents finish.
- Compact findings and Return Prompt Hints preserve parent context. Full returns and sessions are debugging artifacts.

### Concrete code evidence

`src/orchestra/harnesses/subprocess.py`: `SubprocessHarness.start()` calls an argv-list subprocess starter with inherited environment augmented by role/budget settings. It does not set `cwd`, so the child inherits its launcher's working directory. Pi specialization adds `--session-id orchestra-worker-<run-id>`.

`extensions/pi/orchestra/index.ts`, inspected live at approximately lines 942–1189:

- `dispatchWorker()` calls core `do --json`, starts progress/report watchers, and returns an acknowledgement.
- `watchSessionReport()` spawns `_await-session-report` and calls `pi.sendUserMessage(message, { deliverAs: "followUp" })` when a report becomes available.
- A `message_end` hook confirms matching user-message delivery before `_mark-session-report-delivered`.
- Session-start identity comes from Pi's runtime session manager, not model/user text.

Decision `D-RETURN-008` states that one-shot hosts needing end-to-end completion require a session-managed or RPC lifecycle alive for returns. This is a lifecycle requirement, not proof that RPC is mandatory or that current Pi print mode fails. Test actual behavior.

The CodeGraph index for Orchestra returned outdated locations and a removed `src/orchestra/app.py`. Raw reads above confirmed specific current details. Recheck live files if graph locations disagree.

## Harbor / Terminal-Bench 2.0 evidence

Official sources inspected through web extraction:

- https://github.com/harbor-framework/terminal-bench-2
- https://raw.githubusercontent.com/harbor-framework/terminal-bench-2/main/README.md
- https://raw.githubusercontent.com/harbor-framework/harbor/main/README.md
- https://raw.githubusercontent.com/harbor-framework/harbor/main/pyproject.toml
- https://raw.githubusercontent.com/harbor-framework/harbor/main/src/harbor/agents/installed/pi.py
- https://raw.githubusercontent.com/harbor-framework/harbor/main/src/harbor/agents/installed/base.py
- https://raw.githubusercontent.com/harbor-framework/harbor/main/docs-mintlify/agents/custom-agents.mdx
- https://raw.githubusercontent.com/harbor-framework/harbor/main/docs-mintlify/jobs/run-a-job.mdx
- https://raw.githubusercontent.com/harbor-framework/harbor/main/docs-mintlify/tasks/overview.mdx

### Established facts

- Harbor is the official harness for Terminal-Bench 2.0. The old Terminal-Bench harness was rewritten; do not research v1 further for this integration.
- Harbor already has a Pi installed-agent integration. Inspected main branch identifies package `@earendil-works/pi-coding-agent`, supports version selection, model/thinking options, native session capture, and ATIF conversion.
- Pi launch source includes `pi --print --mode json --session-dir ...`. Custom provider/MCP setup can select an isolated `PI_CODING_AGENT_DIR`. Check how Orchestra installation/config discovery interacts with that directory.
- The inspected Pi trajectory loader selects the newest native session file. Do not assume its default accounting covers Orchestra subagents; explicitly preserve and account for them.
- Custom agents can subclass `BaseInstalledAgent`, implementing `install(environment)` and `run(instruction, environment, context)`. `populate_context_post_run` can parse logs after sync. Custom classes are selected using importable `module.path:ClassName` in `--agent`.
- Harbor owns task environment startup, agent execution, verification, and results. Task verifiers produce `/logs/verifier/reward.txt` or `reward.json`.
- Harbor task format supports custom and multi-step tasks, but no custom long-horizon suite has been chosen.
- Inspected Harbor main `pyproject.toml` reports version 0.24.0 and Python >=3.12. This is a moving source snapshot, not a pinned released version verified locally.

### Task example, not suite-wide proof

Inspected TB 2.0 `adaptive-rejection-sampler` instruction and metadata:

- Modular adaptive rejection sampling implementation in R, input validation, log-concavity checks, formal statistical tests, and sample files.
- Expert estimate 180 minutes; junior estimate 480 minutes.
- Agent and verifier timeout each 900 seconds.
- Environment specifies 1 CPU, 2048 MB memory, and internet allowed.

This task exposes algorithm/design/testing scope but has not been executed. Timeout and human estimates are not observed agent duration. No suite-wide assessment of decomposition opportunities has been completed.

## Existing orchestra-bench value to evaluate for reuse

- `bench/harnesses/pi_rpc.py` and `tests/unit/test_pi_rpc_harness.py`: parent lifecycle, active descendants, missing returns, runtime errors, and premature exit regression cases. Preserve behavior specifications; do not assume the entire RPC implementation should be ported.
- Parent context/compaction and parent/subagent usage/cost reporting.
- Reproducible role/model/configuration capture.
- Orchestra status, return, and diagnostic artifacts.
- Custom long-horizon tasks if TB 2.0 does not expose enough context pressure.

Broad engine retirement is a proposal, not approved deletion work.

## Next bounded testing sequence

1. Inspect the full current Harbor Pi launch, native session syncing, custom-agent hooks, and slash-command behavior. Web extraction of Python was flattened/truncated; obtain reliable full source before implementation.
2. After approval for dependency installation and any paid/provider use, run a tiny plain-Pi task. Confirm complete native session is retained and slash commands can be exercised.
3. Install pinned Orchestra from its source checkout in the task environment, including canonical config/skills/extension assets; test discovery with Harbor's config-directory behavior.
4. Exercise requested Orchestra slash features and one complete delegated workflow: dispatch, subagent return, parent continuation, final task state, verifier execution.
5. Inspect retained parent/subagent artifacts and accounting. Choose launch/interaction method based on results, not a prior RPC assumption.
6. Move to an actual TB 2.0 task, then decide what old infrastructure can be retired.

Do not front-load timeout redesign, suite conversion, or project cleanup. No dependency installs or live runs are approved by the current request.
