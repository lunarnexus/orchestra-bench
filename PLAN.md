# Harbor / TB2 Orchestra-Bench Rebuild Plan

Status: **PLAN ONLY** — no tests, models, builds, or code edits performed while writing this.
Branch: `terminal-bench`. All existing/experimental and preexisting dirty files are preserved untouched.
This is a from-scratch V2 rebuild plan for the Harbor/Terminal-Bench-2.0 integration. It does **not** modify upstream Harbor, TB2, Pi, or Orchestra.

How to read: §1–§4 state goal, acceptance, evidence, and boundaries. §5–§9 are the design. §10–§12 are slices, verification, and gates. §13–§15 are honest readiness, decisions needing review, and open questions. Appendices index evidence and the legacy inventory.

---

## 1. Goal

Rebuild `orchestra-bench` as a clean, minimal package that runs **Orchestra** (async subagents, parallelism, recovery, native parent context) as an agent inside **Harbor/TB2.0** benchmark tasks, with:

- Harbor owning tasks, environments, verifiers, rewards, and concurrency.
- Orchestra owning the async/parallel/recovery/native-context workflow.
- A thin, fresh bench package (`src/orchestra_bench`, proposed — see §14) that wires them together, captures parent+child artifacts, reports task score separately from Orchestra metrics, and exposes a small operator CLI.

Deliverable of this document is the plan itself. Implementation stops at PLAN.

## 2. Acceptance criteria

The rebuild is acceptable when, on the current local config (`vllm/LOADED`), all of the following hold with real container-backed runs (no fake/dry-run proof — D-OUTPUT-004):

1. **Golden smoke** — one tiny file-write task, Orchestra loaded, completes with reward from the task verifier, parent native session retained.
2. **Recovery** — a failing child return is followed by a distinct continuation dispatch that succeeds; parent continues and completes.
3. **Parallel** — two same-turn dispatches both return; a third dispatch round completes; parent observes both terminal histories.
4. **Interactive** — a real user input while a child is running is acknowledged in the same persistent parent session, then the child returns and the parent settles.
5. **Cancellation** — a synthetic process-group cancel cleans the direct child and descendants promptly; summary/events retained.
6. **Real-task integration** — run `break-filter-js-from-html` and `prove-plus-comm` on their original environments/instructions/verifiers. Startup, model routing, grading, and artifact collection must work. Record task reward separately: an unsolved task or legitimate upstream-budget timeout is not an adapter defect. A timeout is accepted as a handled failure only when cancellation, diagnostics, and truthful outcome reporting are verified; it is never reported as successful execution.
7. **Artifacts** — parent native JSONL and every child native JSONL, Orchestra state/events, and launcher summary/events are retained on success, failure, cancellation, and timeout. Credential stores and injected secrets are excluded from routine collection. Raw session records remain restricted-access originals; sanitized views are used for sharing.
8. **Offline regression suite** — all no-model, no-network unit tests pass on the fresh package.
9. **Legacy untouched** — `bench/`, `V1/`, and all experimental files remain unchanged until the replacement is accepted; no automatic cleanup.

## 3. Context / evidence base (readiness facts)

Evidence reused from the Terminal-Bench test area (all read-only; none modified). Decisive facts:

- **Async delegation works in-container without touching Pi/Orchestra.** Persistent Pi RPC completes async dispatch/return, failure→recovery, parallel, and later dispatch rounds cleanly (INVESTIGATION-RESULT; RPC-RECOVERY-RESULT; RPC-PARALLEL-RESULT; REPEATABILITY-RESULT).
- **Completion rule is validated but needs regression tests.** Marker (`BENCH_PARENT_DONE`) + grace + quiet + child-terminal rule; a 1-second authoritative-status cache avoids per-event CLI subprocess overhead (COMPLETION-CACHE-RESULT). An incomplete streamed marker is not proof of completion. Regression tests must distinguish streamed text from a completed parent response and settlement; the earlier probe's “proven bug” label was not accepted.
- **Child native sessions were the top audit gap (HIGH).** Parent-only capture missed all child JSONL; the fix is routing children to a dedicated dir and collecting **all** `*.jsonl` from the session dir (ARTIFACT-AUDIT §1 + capture-path correction; CHILD-SESSIONS-RESULT). A parallel-run return-delivery gap (MEDIUM) and parent-usage-not-reported under vllm (LOW) are also recorded.
- **Slash commands and DB mode state are captured without inference.** `/orch doctor|roles|on|orchestrate|off` return `handled`; output flows through `appendEntry`/`notify`/`setWidget` events; on/orchestrate/off transition DB mode (SLASH-CAPTURE-RESULT; INTERACTION-SLASH-RESULT).
- **Two genuine TB2 tasks pass (reward 1.0 each)** on original env/instruction/verifier: `break-filter-js-from-html` (TB2-LIVE-RESULT) and `prove-plus-comm` (TB2-SECOND-LIVE-RESULT). Neither spontaneously delegated — they validate genuine task execution with Orchestra loaded, not delegated benchmarking.
- **Installer is Debian/Ubuntu, root, apt, internet only** (COMMON-INSTALLER-RESULT). A known regression: one revision hardcoded `python3.12-venv` (TB2-SECOND-LIVE-RESULT); the generic `python3-venv` form is the validated one. Workdir is `/app` vs `/workspace` across the two tasks — the fresh code must discover workdir, never default to `/app` (TB2-SECOND-TASK; WORKDIR-ADAPTER-RESULT).
- **Known open lifecycle bug.** Pi one-shot/print mode can finish the parent before the background child watcher delivers the return (docs/KNOWN_BUGS.md). The RPC/persistent driver is the candidate that avoids it; print-mode settlement is not chosen.
- **Known limits (honest):** the final common runtime was **not** full-evaluated across both genuine tasks on an identical revision; the last full run hit the original 1200 s agent budget while the model was still working (reward 0, `AgentTimeoutError`) — historical reward-1 runs are evidence, not a promise every retry solves the task. No budget enlargement or solution injection was applied. There is **no clean common-code** state yet: the experimental wrapper depends on private Harbor Pi helpers and existing bench runtime modules.

## 4. Architectural boundaries

Ownership is split so each side only owns what it is authoritative for:

| Concern | Owner | Notes |
| --- | --- | --- |
| Tasks, environments, verifiers, rewards | **Harbor / TB2.0** | Original task content/env/reward retained byte-for-byte where possible (pinned registry commit). |
| Concurrency of trials, image lifecycle, reward aggregation | **Harbor** | The bench does not re-implement trial fan-out. |
| Async subagents, parallel dispatch, recovery, native parent context | **Orchestra** | Runs as an extension inside the parent Pi session; no upstream edits. |
| Wiring, artifact capture, reporting, CLI, install, timeouts | **bench package** (`src/orchestra_bench`) | Thin layer; owns nothing Harbor or Orchestra already own. |

Hard rules:

- **No provider-enforcement framework.** `vllm/LOADED` is the *default local config*, set correctly (config + model + endpoint), not enforced by code. Public-provider fallback is not a feature; a missing/misconfigured local entry is a fail-closed blocker (test-area DECISIONS.md). See conflict note §14.
- **Upstream untouched.** Harbor, TB2, Pi, Orchestra sources are never edited in this effort.
- **No SWE-bench / TB1.** TB2.0 only.
- **Minimal public boundary.** One public custom `InstalledAgent` boundary; everything else is internal.

## 5. Proposed package layout (`src/orchestra_bench`)

Proposed top-level name `orchestra_bench` under `src/` (**subject to approval**, §14). Fresh, minimal, dependency-light. Nothing here ports a legacy module wholesale; the legacy inventory in Appendix B marks which *behaviors* are preserved and re-implemented fresh.

```
src/orchestra_bench/
  __init__.py
  version.py                 # display_version + provenance stamp (fresh, thin)
  config.py                  # catalog/role/model resolution (thin)
  paths.py                   # RepoPaths / RunPaths
  provenance.py              # run metadata, config/skill snapshots, image manifest
  ownership.py               # host uid/gid normalization for run tree
  timeouts.py                # separate timeout phases (see §6.7)

  agent/
    __init__.py
    installed_agent.py       # minimal public custom InstalledAgent boundary
    rpc_launcher.py          # persistent in-container Pi RPC launcher (JSONL framing)
    completion.py            # completion state + status cache + grace/quiet/child rule
    workdir.py              # workdir discovery (EnvironmentConfig.workdir → pwd; never /app default)
    models.py                # vllm/LOADED local config injection (no enforcement)

  install/
    __init__.py
    runtime_installer.py      # separate pinned runtime installer
    preflight.py             # task-by-task smoke/preflight + actionable error record

  artifacts/
    __init__.py
    collector.py             # parent + child artifact collector (all *.jsonl + state + harness)
    manifest.py             # versions / provenance / image manifests

  reporting/
    __init__.py
    queries.py               # collect/filter/sort results
    usage_metrics.py         # token/context/compaction extraction
    orchestra_metrics.py     # Orchestra behavior extraction (dispatch/return/parallel/recovery)
    scoring.py               # task score, kept SEPARATE from Orchestra metrics
    session_debug.py         # native JSONL transcript discovery + render (parent + child)
    debug.py                 # single-run debug navigation (04-debug)
    formatters.py            # dashboards / human views

  cli.py                     # thin operator CLI: 01-start / 02-run / 03-results / 04-debug
```

Test tree (fresh, mirroring behavior not modules):

```
tests/
  offline/                   # no-model, no-network unit tests (all CI-runnable)
    test_import.py
    test_completion_rule.py     # red-green for the marker/quiet/grace/child rule + text-extraction bug
    test_status_cache.py
    test_workdir_discovery.py
    test_models_local.py        # vllm/LOADED resolution, fail-closed on missing
    test_artifact_collector.py  # all *.jsonl parent+child, no secrets
    test_preflight_error_record.py
    test_provenance_no_secrets.py
  live/                      # sequential endpoint live validation (not in default CI)
    test_live_install.py        # disposable-container install (Debian + Ubuntu)
    test_live_golden.py         # smoke / recovery / parallel / interactive / cancellation
    test_live_real_task.py      # break-filter-js-from-html, prove-plus-comm
  regressions/               # golden recorded-event replays (offline)
    test_completion_replay.py   # replay captured recovery/parallel event streams
```

## 6. Component design notes

### 6.1 Minimal public custom `InstalledAgent` boundary

One public class (fresh name, e.g. `OrchestraInstalledAgent`) subclasses Harbor's `BaseInstalledAgent` directly, implementing `name()`, `install()`, and `run()`, and using its `setup()` lifecycle. Integrate native logs/trajectory through the supported `remote_session_logs_dir` and `convert_trajectory()` hooks. There is no assumed post-run collection API: capture is explicitly managed in run/teardown and reconciled with Harbor downloads. This is the sole Harbor integration boundary. The experimental three-class hierarchy (`OrchestraPi → OrchestraPiRpc → OrchestraPiTB2`) is **not** copied; its useful behaviors are re-implemented fresh and flat. It must not depend on private Harbor Pi helpers (see §11 upgrade-contract gate).

### 6.2 Separate pinned runtime installer

A standalone installer module (not baked into the agent) that installs the Orchestra runtime + Pi extension into the container. Validated behavior to preserve (COMMON-INSTALLER-RESULT):

- Generic `python3-venv` (reject version-specific `python3.N-venv`).
- Isolated venv (e.g. `/opt/orchestra-venv`) + `/usr/local/bin/orchestra` symlink; no system-pip override.
- Writes only to `/opt`, `/usr/local/bin`, `/tmp`; **task workdirs untouched** (verified for `/app` and `/workspace`).
- PyYAML available to the venv Python.

Preflight (§6.2b) is task-by-task: probe the environment, record an actionable error if prerequisites are unsupported. **Initial support: Debian/Ubuntu, root, apt, internet.** Anything else fails with a concrete "unsupported prerequisite" record — no all-platform framework is built up front.

### 6.3 Persistent in-container RPC launcher

`pi --mode rpc` (JSONL stdin/stdout) inside the container, in its own process group/session, with signal forwarding (SIGTERM/SIGINT → child). Preserves authoritative child-status via the installed Orchestra CLI; no silent degradation to event-only status. This is the driver that avoids the print-mode lifecycle bug (KNOWN_BUGS). The launcher is the seam for the completion rule (§6.4) and for interactive input (§6.9).

### 6.4 Completion state / status cache / grace semantics

Fresh re-implementation of the validated rule (COMPLETION-CACHE-RESULT):

- **Completion state:** completed parent response containing `BENCH_PARENT_DONE`, settled parent, and terminal children, with return-delivery checks and the validated grace/quiet safeguards. New dispatches or queued returns extend the workflow; marker text alone is insufficient.
- **Status cache:** cache a *successful* authoritative status for ~1 s; invalidate on accepted dispatch generation or session change; **never cache failed** status calls.
- **Text-extraction correctness:** retain partial streamed text for debugging, but never accept a stream cut or an earlier response's marker as proof that the current parent turn completed. Test partial streams, interrupted final turns, and markers followed by another return/dispatch.
- **No model keepalive loops; no blocking the dispatch tool.**

This is "validated but regression tests" — the fresh code must be proven by offline replay of captured recovery/parallel event streams, not just by live trials.

### 6.5 Parent + child artifact collector

Collects, per run:

- Parent native session JSONL (the single parent trajectory Harbor scores).
- **All** child native session JSONL (dedicated child dir; fix for ARTIFACT-AUDIT §1).
- Orchestra state (`/opt/orchestra-state/runs/{id}/events.jsonl`) + database.
- Harness summary/events/transcript.
- Verifier output and reward (from Harbor).

Rules: collect every native JSONL from separate parent/child directories, preserving parent-only trajectory selection. Write incremental launcher diagnostics before shutdown. On error, cancellation, or timeout, bounded teardown collects available sessions, state, events, and a terminal outcome before environment destruction; abrupt losses are explicitly recorded. Test actual Harbor cancellation as well as synthetic process cleanup. Do not mutate raw native records to redact them: retain access-restricted originals and generate separate sanitized views. Exclude auth files and avoid recording injected secrets; see §12.

### 6.6 Thin CLI / config / reporting

Public operator surface follows the root register (D-UX-001): `01-start`, `02-run`, `03-results`, `04-debug`. `02-run` is container-only (host is a shim — D-RUNTIME-001); harness passthrough docker-execs with opaque args (D-RUNTIME-003/004); `--auto` is the single automatic surface (D-RUNTIME-005). `03-results` shows grades/dashboards/filters/comparisons and can rescore/delete by filter (D-RESULTS-001). `04-debug` shows single-run artifacts, parent session trace, **full parent/child session traces**, native JSONL returns/usage/roles, and slash-command trace capture (D-UX-004). Default output concise; `--verbose` streams full transcript; full transcripts always recorded (D-OUTPUT-001..003).

Config comes from the regular project config dirs (`config/orchestra/`, `config/pi/`, …) copied over installed defaults (D-CONFIG-004). The catalog is the local project copy (D-CONFIG-001/002).

### 6.7 Timeouts (separate phases)

Distinct, independently-configurable phases — not one blob:

1. **Installation** timeout (installer + preflight).
2. **Parent work** timeout, **including retries** (the model-solving budget).
3. **Child bounds** (per-subagent) timeout.
4. **Completion grace** (grace + quiet window after the last child).
5. **Verification** (evaluator/verifier) timeout.
6. **Teardown** (cleanup + artifact collection) timeout.

Policy: **honor upstream task budgets by default** (the original TB2 agent/verifier budgets). Explicit fixture/evaluation overrides are allowed for smoke fixtures. **No model-solving timeout changes to boost rewards.** Cleanup/artifact phases have their own bounds and their own tests.

### 6.8 Model / provider config (vllm/LOADED)

`vllm/LOADED` is the default local config: correct provider entry, `openai-completions` API, local `VLLM_BASE_URL`/`VLLM_API_KEY`, injected into the forced config dir while the Orchestra extension stays active. No enforcement framework; a missing/unreachable local entry is a fail-closed blocker. (Conflict with root register D-CONFIG-003 `lmstudio/qwen` is flagged in §14.)

### 6.9 Interaction model — single live parent ownership

Documented model (user-confirmed: opening the existing Pi workflow is sufficient):

- **Exactly ONE live parent** per run owns the benchmark trajectory. Children are owned by Orchestra, not by the bench.
- **Two distinct modes, kept separate:**
  - **Headless RPC evaluation** — automated, no human stdin; the persistent in-container RPC launcher drives the parent, completion is detected by the §6.4 rule. This is the benchmark path.
  - **Human interactive Pi debugging** — `02-run pi <args>` passthrough into the container for a human; separate from evaluation.
- **No extra webserver/IPC bridge** is built unless proven necessary. Harbor's current CLI has no user-input bridge; the interactive requirement is met by the in-container RPC session (INTERACTION-SLASH-RESULT boundary note). If a later need arises for external stdin, it is a separately-approved slice, not a default.

## 7. Benchmark methodology

- **Retain original task content/env/reward.** Tasks are pulled from the pinned TB2.0 registry commit; local instruction/environment/verifier match that revision. Manifest schema translation (e.g. `version 1.0` → Harbor `1.1`, memory/storage strings → MB) is allowed and recorded as non-byte-identical where it occurs (TB2-SECOND-LIVE-RESULT).
- **Orchestration prompt recorded separately.** The `BENCH_PARENT_DONE` instruction and any orchestration-specific prompt are stored as their own artifact, never merged into the task's original instruction.
- **Task score is separate from Orchestra metrics.** The verifier reward is the task score. Orchestra metrics (dispatch/return counts, parallelism, recovery, token/context/compaction) are reported alongside but never fold into the reward.
- **No leaked solutions/verifiers.** Evaluator source is never mounted into the runner; it is staged into a container temp dir only during grading (legacy `runtime.py` boundary, preserved as a behavior).

## 8. Migration parity checklist

Inventory of valuable legacy (`bench/`) behavior to **preserve and re-implement fresh** — without silently preserving every hack. Legacy stays untouched until the replacement is accepted; no automatic cleanup.

| Legacy source | Valuable behavior to preserve | Fresh home | Preserve? |
| --- | --- | --- | --- |
| `bench/cli.py` | Four-command operator UX; filter/compare/rescore/delete | `cli.py` | Yes (behavior) |
| `bench/config.py` | Catalog/role/model resolution, `CatalogConfigError` | `config.py` | Yes |
| `bench/paths.py` | `RepoPaths`/`RunPaths`, task-id validation | `paths.py` | Yes |
| `bench/provenance.py` | Run metadata, config/skill snapshots, sha256 digests | `provenance.py` | Yes |
| `bench/ownership.py` | Host uid/gid normalization | `ownership.py` | Yes |
| `bench/version.py` | Version display + stamp | `version.py` | Yes |
| `bench/reporting/usage_metrics.py` | Token/context/compaction buckets | `reporting/usage_metrics.py` | Yes |
| `bench/reporting/orchestra_metrics.py` | Dispatch/return/parallel/recovery extraction | `reporting/orchestra_metrics.py` | Yes |
| `bench/reporting/session_debug.py` | Parent/child transcript discovery + render | `reporting/session_debug.py` | Yes |
| `bench/reporting/scoring.py` | Correctness-only scoring | `reporting/scoring.py` | Yes (keep separate from Orchestra metrics) |
| `bench/reporting/queries.py` | Collect/filter/sort results | `reporting/queries.py` | Yes |
| `bench/reporting/debug.py` | Single-run debug navigation | `reporting/debug.py` | Yes |
| `bench/reporting/formatters.py` | Dashboards/human views | `reporting/formatters.py` | Yes (trim) |
| `bench/reporting/management.py` | Compare/rescore/delete by filter | `cli.py` (03-results) | Yes (behavior) |
| `bench/runner.py` | Prepare/run/grade coordination | `cli.py` + `agent/` | Partial (thin) |
| `bench/runtime.py` | Container build/start, config copy, visible-task staging, evaluator temp staging | `install/` + `artifacts/` | Partial (container-only boundary) |
| `bench/orchestration.py` | Settle-status parsing (active_runs/descendants_terminal/report flags) | `agent/completion.py` | Yes (re-implemented) |
| `bench/harnesses/pi_rpc.py` | JSONL framing, authoritative child-status, child-wait | `agent/rpc_launcher.py` | Yes (behavior, fresh) |
| `bench/harnesses/{base,command,process}.py` | Generic harness abstraction | — | No (Harbor owns harnessing now) |
| `bench/evaluator.py` | Grading runner | Harbor verifier + `reporting/scoring.py` | No (Harbor owns) |
| `bench/auto.py` | `wait_until_safe_to_grade` | `agent/completion.py` | Partial |
| `bench/tasks.py` / `workspace.py` | Task load / workspace prep | Harbor task model + `artifacts/` | No (Harbor owns) |

**Do NOT port:** the experimental `harbor_agents/*` class hierarchy; any private-Harbor-helper dependency; V1 (`V1/`) as a runtime dependency (read-only reference, D-PRODUCT-001).

## 9. Vertical slices

Dependencies use: **sequential** (needs prior), **parallel-safe** (separate files, no output dependency), **blocked** (needs a decision/evidence first). First slice is the tracer bullet.

- [ ] **Slice 1 — sequential — Minimal InstalledAgent + RPC launcher + offline dry-run**
  Scope: `agent/installed_agent.py`, `agent/rpc_launcher.py`, `agent/models.py`, `agent/workdir.py`; `config.py`, `paths.py`, `version.py`; package/build metadata, dependency lock and offline/live test configuration.
  Stop when: package imports; one Harbor `--dry-run` against a smoke task selects the correct task/image and resolves `vllm/LOADED` with no model call and no public route.
  Verify: `python -c "import orchestra_bench"`; `harbor run -p <smoke> -a orchestra_bench.agent.installed_agent:... -m vllm/LOADED --dry-run` → `Dry run OK`.
  Risk: P1 — wrong task selection / public-provider leak here poisons every later slice.

- [ ] **Slice 2 — sequential — Completion rule + status cache + regression tests (red→green)**
  Scope: `agent/completion.py`; `tests/offline/test_completion_rule.py`, `tests/offline/test_status_cache.py`, `tests/regressions/test_completion_replay.py`.
  Red/Green: interrupted streams must remain incomplete even if a marker appeared; completed recovery streams settle after current-turn settlement and report/child checks. Test failure→redispatch and late returns. A 1 s status cache invalidates on dispatch/session change; failed status is never cached.
  Stop when: completed recovery replay settles and interrupted parallel replay reports incomplete; all focused completion tests pass.
  Verify: `pytest tests/offline/test_completion_rule.py tests/offline/test_status_cache.py tests/regressions/`.
  Risk: P1 — this is the validated-but-untested core; a regression here reintroduces the timeout/marker bugs.

- [ ] **Slice 3 — parallel-safe — Parent+child artifact collector + no-secrets**
  Scope: `artifacts/collector.py`, `artifacts/manifest.py`; `tests/offline/test_artifact_collector.py`.
  Stop when: parent + N child JSONL, state/events, launcher diagnostics, and manifest are collected on normal and interrupted paths; source records are unchanged, raw output permissions restricted, auth files excluded, and planted sensitive values removed from separate sanitized views. Own `provenance.py` and `ownership.py` here so downstream CLI/reporting consume stable manifests and readable host-owned output.
  Verify: `pytest tests/offline/test_artifact_collector.py`.
  Risk: P1 — the HIGH audit gap (missing child sessions) must not recur.

- [ ] **Slice 4 — parallel-safe — Pinned runtime installer + task-by-task preflight**
  Scope: `install/runtime_installer.py`, `install/preflight.py`; `tests/offline/test_preflight_error_record.py`, `tests/live/test_live_install.py`.
  Stop when: (a) offline preflight returns an actionable unsupported-prerequisite record for a non-Debian/Ubuntu/non-root/no-internet env; (b) live disposable-container install passes on **both** the Debian-py313 and Ubuntu-2404 images (generic `python3-venv`, isolated venv, `/usr/local/bin/orchestra`, PyYAML importable, workdir untouched); (c) no version-specific `python3.N-venv` anywhere.
  Verify: `pytest tests/offline/test_preflight_error_record.py`; `pytest tests/live/test_live_install.py` (live, sequential).
  Risk: P1 — installer assumptions are the top real-task blocker (workdir, venv version).

- [ ] **Slice 5 — sequential (needs 1–4, 6, 7) — Thin CLI (01/02/03/04) + config**
  Scope: `cli.py`, `config.py`; reuse `paths.py`, `provenance.py`, `ownership.py`.
  Stop when: `02-run pi <args>` docker-execs with opaque args (container-only, host shim); `02-run --auto <target>` runs+scores in-container; `03-results` filters/compares/rescores/deletes; `04-debug` renders parent + child traces and native JSONL returns/usage/roles; `--verbose` streams, default is concise, transcripts always recorded.
  Verify: focused CLI tests (offline, mocked container) + one real container-backed `02-run pi --version` passthrough.
  Risk: P1 — operator UX is the public contract (D-UX-001..007).

- [ ] **Slice 6 — parallel-safe (after Slice 3; before Slice 5) — Reporting (usage / orchestra metrics / session debug / scoring / dashboards)**
  Scope: `reporting/*`.
  Stop when: `03-results`/`04-debug` render task score **separately** from Orchestra metrics; usage/context/compaction buckets populate from native JSONL; dispatch/return/parallel/recovery metrics extract from the parent session; a parent+child transcript renders.
  Verify: `pytest tests/offline/` reporting cases against a fixture trial.
  Risk: P2 — read-only; wrong numbers mislead but don't corrupt runs.

- [ ] **Slice 7 — parallel-safe — Timeouts (separate phases) + honor upstream budgets**
  Scope: `timeouts.py`; timeout tests.
  Stop when: installation / parent-work(incl retries) / child-bounds / completion-grace / verification / teardown are independently set; default equals the upstream TB2 budget; a fixture override is explicit; no model-solving timeout change can raise a reward; cleanup/artifact phases have their own bounds.
  Verify: `pytest tests/offline/` timeout cases (virtual clocks).
  Risk: P2.

- [ ] **Slice 8 — sequential (needs 1–7) — Golden live regressions (offline-before-live)**
  Scope: `tests/live/*`.
  Stop when, in order (each on the current local config, sequential endpoint validation): smoke → recovery → parallel → interactive → cancellation → real `break-filter-js-from-html` → real `prove-plus-comm`. Synthetic task tests require their deterministic rewards and clean execution. Genuine tasks require correct execution/grading/outcome handling and complete diagnostics; model scores remain separate, per §2.6. Include real Harbor timeout/cancellation artifact recovery.
  Verify: `pytest tests/live/` (live, sequential, one endpoint at a time).
  Risk: P1 — live; the honest readiness limits (§13) live here.

- [ ] **Slice 9 — sequential (needs 1–8) — Provenance/upgrade-contract + migration parity sign-off**
  Scope: `provenance.py`, `artifacts/manifest.py`, upgrade-contract tests; parity checklist sign-off (§8).
  Stop when: every run records versions/provenance/image manifest; an upgrade-contract test proves the fresh package uses **only public** Harbor/Pi/Orchestra APIs (no private-helper imports); credentials are never baked into or captured by any artifact; legacy `bench/`/`V1/`/experimental are confirmed byte-unchanged.
  Verify: `pytest tests/offline/test_provenance_no_secrets.py` + import-surface scan + `git status` (legacy untouched).
  Risk: P2.

## 10. Verification plan

- **Offline-before-live.** All `tests/offline` and `tests/regressions` are no-model, no-network and must pass before any `tests/live` run. No unit test makes a model or network call.
- **Sequential endpoint live validation.** Live slices run one local endpoint (`vllm/LOADED`) at a time; a missing/unreachable local entry is a fail-closed blocker, not a fallback.
- **Golden regressions.** Recorded-event replays (completion rule) plus the six live golden runs in Slice 8 (smoke/recovery/parallel/interactive/cancellation/real-task).
- **Red→green.** Premature completion from interrupted streams, status-call overhead, and the installer version-specific-venv regression each have focused failing-then-passing tests.
- **No fake proof.** Dry-run/wrapper/dry-harness results are never acceptance (D-OUTPUT-004); acceptance requires the real container-backed flow and a real verifier result or an exact real blocker.

## 11. Security / review gates

- **AppSec deferred** until planned build steps complete, unless the owner requests earlier (D-PROCESS-003). Security-sensitive work gets a focused review when it lands:
  - Installer (touches `/opt`, `/usr/local/bin`, network, venv) — review after Slice 4.
  - Credential handling — review after Slice 3/9 (collector + provenance must never capture secrets).
  - Workdir/ownership (host uid/gid, path quoting) — review after Slice 1/4.
- **Upgrade-contract gate (private-API avoidance).** The fresh package must import **only public** Harbor/Pi/Orchestra surfaces. The experimental wrapper's reliance on private Harbor Pi helpers is the specific anti-pattern to eliminate; an import-surface scan enforces it (Slice 9).
- **Reviewer gates.** A reviewer pass after each of Slices 2, 5, 8 (behavior exists / UX contract / live acceptance).

## 12. Provenance, versions, reproducibility, credentials

- Every run records: bench version (stamped), config/orchestra + config/pi snapshots (sha256), skill snapshots, image name + digest, pinned TB2 registry commit, model label, and the orchestration prompt (separate artifact).
- **Image manifests** are recorded per run (name + digest), not assumed.
- **Reproducibility:** same revision + same image digest + same config snapshots reproduce the run's environment; the pinned TB2 commit pins task content.
- **Credential handling:** inject keys at runtime, exclude auth stores and secret env values from manifests/config snapshots/logged commands, and test these exclusions. Native sessions may contain user/tool-provided sensitive text: restrict raw originals, preserve forensic fidelity, and redact separately for export. Do not promise arbitrary model/tool content is inherently secret-free.
- **Runtime provenance:** record bench commit/build, Harbor/Pi versions, Orchestra source commit/package version, extension and skill digests, actual Python/Node versions, image digest, task registry commit, exact config digests, and runtime dependency lock/resolution manifests. Record dynamic installation dependencies and distinguish reproducible pinned inputs from model nondeterminism.

### Packaging, entrypoints, and CI

Slice 1 owns fresh package metadata/build configuration, explicit compatible dependency bounds/lock, development installation, and packaged container-launcher resources. Existing numbered operator scripts become thin new-package entrypoints only during an approved migration slice; avoid modifying current scripts while legacy runs are preserved. Provide distinct new-package development commands before cutover.

CI runs no-network offline and captured-event regression tests by default. Container setup and model-backed live suites are explicitly opt-in, with environment prerequisite checks and retained diagnostics. Document exact installation/import/test commands; build a wheel and test packaged launcher execution so success from a source checkout is not the only evidence.

### Execution order and gates

Slice 1 → Slice 2 → parallel-safe Slices 3, 4, and 7 → Slice 6 after 3 → Slice 5 after 3/4/6/7 → Slice 8 → Slice 9. Shared config/result interfaces are defined before parallel work begins. Upgrade/provenance contracts are introduced with Slice 1/3 and checked finally in Slice 9, not invented after live tests. Review at coherent phase boundaries; one final security gate after implementation/review/fixes and before final acceptance runs. No legacy cleanup or cutover until acceptance and separate approval.

## 13. Known limits (honest readiness)

- **Last full run hit the model budget.** The final common-runtime run on `break-filter-js-from-html` reached the original 1200 s agent budget while the model was still exploring (reward 0, `AgentTimeoutError`). Earlier reward-1 runs are historical evidence, not a guarantee every retry solves the task. No budget enlargement or solution injection was applied.
- **No clean common-code state yet.** The two genuine-task passes were obtained on different installer revisions; the final common installer (generic `python3-venv`) is validated for both images but the full delegated path has not been re-verified end-to-end on a single identical revision.
- **Both real tasks pass** (`break-filter-js-from-html`, `prove-plus-comm`) on original env/instruction/verifier — integration coverage, not suite-wide benchmark validity or orchestration-quality measurement.
- **Installer scope is Debian/Ubuntu + root + apt + internet.** Other OS / offline / non-root tasks are unsupported by these results and fail with an actionable prerequisite record.
- **No external user-input bridge.** Interaction is via the in-container RPC session; Harbor's CLI does not expose external stdin.
- **Synthetic cancellation tests are not exhaustive** real-Harbor timeout artifact-loss testing.
- **Parent usage not reported under vllm** (LOW) — child token counts exist in the Orchestra DB; parent usage may be empty.

## 14. Plan review

Current user direction governs: clean from-scratch implementation, experiments as reference, `vllm/LOADED` local test configuration, installation compatibility addressed task by task, existing interactive Pi workflow retained, and legacy cleanup deferred. Older conflicting model defaults are not new user decisions.

Package/class naming and a flat Harbor adapter are implementation recommendations, not separate approval questions. Review the complete plan before implementation. The first implementation phase must confirm the public CLI/interactive workflow against the existing operator behavior without adding a second parent or silently reducing live interaction.

Implementation is not approved by the request to write this plan.

## 15. Open questions

None newly requiring user input. Preserve existing operator behavior; resolve exact names and test entrypoints during detailed slice preparation. Parent and child usage capture is in scope, with unavailable provider fields reported explicitly rather than invented.

## 16. Out of scope / non-goals

- No SWE-bench / TB1.
- No all-platform installer framework (Debian/Ubuntu only, up front).
- No provider-enforcement framework.
- No upstream (Harbor/TB2/Pi/Orchestra) edits.
- No automatic legacy cleanup; no commits/deletions during planning.
- No external user-input bridge unless separately approved.

---

## Appendix A — Evidence index (read-only, unmodified)

| Artifact | Decisive fact reused |
| --- | --- |
| `experiments/terminal-bench/INVESTIGATION-RESULT.md` | RPC async delegation + recovery/parallel/later rounds; 1 s status cache; separate child sessions; 2 genuine TB2 tasks reward 1; known boundaries |
| `experiments/terminal-bench/COMPLETION-CACHE-RESULT.md` | 1 s status cache; marker/grace/quiet/child rule; 547-check overhead; 2 live reward-1 trials |
| `experiments/terminal-bench/COMPLETION-LOOP-RESULT.md` | Partial-stream probe; its bug label was rejected. Interrupted responses must not count as completion. |
| `experiments/terminal-bench/ARTIFACT-AUDIT.md` | HIGH child-JSONL-not-captured; MEDIUM parallel 3rd return gap; LOW parent usage; capture-path correction (all `*.jsonl`) |
| `experiments/terminal-bench/INTERACTION-SLASH-RESULT.md` | Slash handlers `handled`; user input during child ack'd then settles; no external stdin bridge |
| `experiments/terminal-bench/SLASH-CAPTURE-RESULT.md` | Slash + DB mode state; output via `appendEntry`/`notify`/`setWidget` events |
| `experiments/terminal-bench/CHILD-SESSIONS-RESULT.md` | Child routing to dedicated dir; catalog rewrite; reward 1; 5/5 + 13/13 offline |
| `experiments/terminal-bench/COMMON-INSTALLER-RESULT.md` | Generic `python3-venv`; Debian-py313 + Ubuntu-2404 pass; workdir untouched |
| `experiments/terminal-bench/TB2-SECOND-TASK.md` | `prove-plus-comm`; hardcoded `cd /app` blocker; child-catalog bypass in TB2 override |
| `experiments/terminal-bench/WORKDIR-ADAPTER-RESULT.md` | TB2 dedup (inherit `run`); workdir discovery; CWD propagation; 7/7 offline |
| `experiments/terminal-bench/RPC-RECOVERY-RESULT.md`, `RPC-PARALLEL-RESULT.md`, `REPEATABILITY-RESULT.md` | Recovery/parallel proven; timeout budget arithmetic (180/300 s inadequate) |
| `experiments/terminal-bench/TB2-LIVE-RESULT.md`, `TB2-SECOND-LIVE-RESULT.md` | Both genuine tasks reward 1 on original env/instruction/verifier; installer corrections |
| `docs/KNOWN_BUGS.md` | Pi one-shot lifecycle can end before Orchestra returns; command-only runs may lack native session |
| `experiments/terminal-bench/DECISIONS.md` | Test-area binding decisions incl. `vllm/LOADED` local config, fail-closed, no public fallback |
| `DECISIONS.md` (root) | Authoritative V2 register: four-command UX, container-only, config dirs, catalog, process gates |

## Appendix B — Legacy inventory (what NOT to port, what to preserve)

- **Preserve as behavior (re-implement fresh):** the `bench/reporting/*` behaviors (usage, orchestra metrics, session debug, scoring, queries, dashboards, management), `config`/`paths`/`provenance`/`ownership`/`version`, `orchestration` settle parsing, `harnesses/pi_rpc` framing/authoritative-status/child-wait.
- **Do NOT port:** `bench/harnesses/{base,command,process}.py` (Harbor owns harnessing), `bench/evaluator.py` (Harbor verifier owns), `bench/tasks.py`/`workspace.py` (Harbor task model owns), the experimental `harbor_agents/*` class hierarchy, and any private-Harbor-helper dependency.
- **Read-only reference:** `V1/` (D-PRODUCT-001) — never a runtime dependency.
- **Untouched until acceptance:** all of `bench/`, `V1/`, and `experiments/` remain byte-unchanged; no automatic cleanup (decision 7).
