# Pi deferred-settlement API vs Orchestra report lifecycle (resolved)

Status: complete. Read-only. No code changes, no model calls, no install.
Resolves the open question in `PI-LIFECYCLE.md` ("whether that waiting interval is
registered with Pi's deferred-settlement lifecycle remains unresolved").

Evidence basis:
- Installed Pi 0.99.2 source at
  `/home/james/.hermes/node/lib/node_modules/@earendil-works/pi-coding-agent`
  (`dist/`, `docs/`). Source evidence, not runtime confirmation.
- Upstream Orchestra source at `/home/james/workspace/orchestra`
  (`extensions/pi/orchestra/index.ts`, `src/orchestra/*.py`, `agent-catalog.yaml`).
- Prior researcher artifact `PI-LIFECYCLE.md` (run `adf1191d90e0`) — reused, not edited.

## 1. Decision

Pi's extension/SDK settlement API does **not** expose a non-blocking
"register pending background report work that completes later" primitive. The
existing Orchestra report watcher is registered with Pi's deferred-settlement
lifecycle **only once its followUp is queued**; it does **not** hold a
print-mode parent open while the worker is still running. Under the stated
constraints (no grace sleep, no blocking dispatch, preserve async dispatch /
parallel children / parent interaction) there is **no minimal change via Pi's
settlement API alone** that closes the print-mode gap. The viable path is the
**persistent driver (SDK or RPC)** completion contract, which the existing
followUp mechanism already satisfies.

## 2. Pi settlement API (exact surface)

Settle loop — `dist/core/agent-session.js:1321-1392` (`_runAgentPrompt`):
```
await this.agent.prompt(messages);
while (!this._agentRunAbortRequested) {
  if (await this._handlePostAgentRun()) { await this.agent.continue(); continue; }
  if (this._agentRunAbortRequested || !(await this._runBeforeSettleBoundary())) break;
  await this.agent.continue();
}
// finally:
await this._emitAgentSettled();   // resolves only after this
```
- `_runBeforeSettleBoundary` — `dist/core/agent-session.js:1386-1407`.
  `shouldContinue = result.continue || this.agent.hasQueuedMessages()`.
  A **queued followUp/steer keeps the loop alive** (`hasQueuedMessages()`); a
  `continue: true` from `agent_before_settle` triggers one more `agent.continue()`.
- `_emitAgentSettled` — `dist/core/agent-session.js:665-689`. Emits
  `agent_settled`, then runs internal `_deferredSettledActions`, then resolves
  the idle wait. `prompt()` (and thus the print process) resolves only after this.
- `_deferredSettledActions` is **internal** — populated only at
  `dist/core/agent-session.js:1456-1457,1742-1743` when a prompt arrives while
  `agent_settled` is being emitted. **Not an extension API.**

Extension events — `dist/core/extensions/types.d.ts`:
- `AgentBeforeSettleEvent` (line 759) extends `BoundaryState` (747-756:
  `entries`, `continue`, `context.canContinue`, `outcome`).
- `AgentSettledEvent` (line 763) — notification-only.
- `AgentBeforeSettleEventResult = BoundaryResult` (line 1043):
  `{ entries?: SessionBoundaryDraft[]; continue?: boolean }`.
- `pi.on("agent_before_settle", handler)` (1167), `pi.on("agent_settled", handler)` (1168).
- `pi.sendMessage(msg, { deliverAs?: "steer"|"followUp"|"nextTurn" })` (330-334, 1213-1216).
- `pi.sendUserMessage(content, { deliverAs?: "steer"|"followUp" })` (334-335, 1222-1224).
- `pi.appendEntry(customType, data?)` (1227).
- `ctx.shutdown()` (245-246) — *requests* orderly shutdown; `ctx.waitForIdle()` (290);
  `ctx.abort()` (242).

Docs:
- `docs/extensions.md` — "agent_before_settle is the final actionable boundary: it
  can append entries and request **one** continuation. agent_settled is final and
  notification-only."
- `docs/sdk.md` — "`agent_settled` when the host needs to know that Pi will not
  continue automatically." `steer()`/`followUp()` return `"queued"` or `"handled"`.
- `docs/rpc.md` — "Wait for `agent_settled` when the client needs to know Pi will
  not continue automatically." "Pi completes shutdown after the current command or
  after the active run emits `agent_settled`."
- `docs/rpc-commands.md:40,87,90` — `prompt`/`follow_up`/`steer` disposition:
  `"handled"` | `"queued"` | (`"started"` for prompt).

SDK `AgentSession` — `dist/core/agent-session.d.ts`:
- `prompt(text, opts?): Promise<void>` (497) — resolves after settle.
- `steer(...)`, `followUp(...)`: `Promise<QueuedInputDisposition>` (518-529).
- `abort(): Promise<void>` (598), `waitForIdle(): Promise<void>` (599).

## 3. Print-mode lifecycle (the gap)

`dist/modes/print-mode.js:105-138` (`runPrintMode`):
```
await session.prompt(initialMessage, { images });   // resolves after agent_settled
// ... read last assistant text, write to stdout ...
return exitCode;
// finally:
await disposeRuntime();   // process exits here
```
Because `prompt()` resolves only after `_emitAgentSettled()`, and the settle loop
breaks when there is **no** queued message and **no** `continue` requested, a
print process exits as soon as the run settles. A followUp that is **not yet
queued** at settle time does not hold the process open.

## 4. Orchestra report delivery (existing)

Worker launch (one-shot print mode): `agent-catalog.yaml:14-18`
`pi --model {model} -p {prompt}`; `src/orchestra/harnesses/subprocess.py` appends
`--session-id orchestra-worker-{run_id}`.

Parent-side extension — `extensions/pi/orchestra/index.ts`:
- `dispatchWorker` (941-1010): runs `orchestra do ... --json`, then starts
  `watchRunProgress(...)` (999) and `watchSessionReport(...)` (1000), then returns
  the ack. **Dispatch is async** — the tool returns immediately.
- `watchSessionReport` (1032-1119): spawns `orchestra _await-session-report
  --session-id ... --run-id ... --json` (a store poller). On the poller's `close`,
  if the report is present it calls
  **`pi.sendUserMessage(message, { deliverAs: "followUp" })` (line 1112)** and records
  it in `pendingSessionReports`.
- `pi.on("message_end", ...)` (1136-1163): when a user message matching
  `pending.message` appears in the transcript, sets `confirmed = true` and calls
  `orchestra _mark-session-report-delivered`.
- `pi.on("session_start", ...)` (1165-1189) and `pi.on("session_shutdown", ...)`
  (1190-1198): both `bumpSessionGeneration`; shutdown also `stopSessionWatchers`.
- Race/cancel guards: `ensureSessionGeneration`/`bumpSessionGeneration`/
  `isCurrentSessionGeneration` (764-789); `stopSessionWatchers` (806-820);
  `scheduleSessionReportRetry` (1016-1030, max 3 attempts, 500 ms backoff).

Poller — `src/orchestra/reports.py:568-607` (`await_session_report_payload`):
loops `_reconcile_stale_queued_runs` + `store.get_run(run_id)` with
`time.sleep(poll_interval)` until the run is terminal **and**
`store.count_active_runs(session_id) == 0`, then returns
`pending_session_report`. `src/orchestra/cli.py:895-908` wires
`_await-session-report`. This poller is the worker-completion detector; it is a
separate async process and does **not** block the parent.

## 5. The race (resolved)

The followUp is queued by the watcher's `close` handler **when the worker
finishes**. The parent's run settles independently. Two orderings:

- **Worker finishes before parent settles** → followUp is queued while the settle
  loop is still live → `hasQueuedMessages()` keeps the loop open → the run that
  processes the report settles → `agent_settled`. Works in interactive **and**
  print mode.
- **Parent settles before worker finishes** → settle loop breaks,
  `_emitAgentSettled()` runs, `prompt()` resolves, print process exits. The later
  `pi.sendUserMessage(followUp)` (index.ts:1112) targets a disposed session →
  **report lost.** This is the gap. Interactive/TUI mode does not hit it because
  the session stays alive.

There is no non-blocking Pi call to keep the print process open until the worker
completes: `agent_before_settle` + `continue` is either a **spin** (one model
request per iteration — not viable) or a **block** (handler awaits the worker =
blocks the parent's completion ≈ blocking dispatch — not viable);
`_deferredSettledActions` is internal; `ctx.shutdown()` requests shutdown, it does
not defer it.

## 6. Minimal change determination

- Via Pi settlement API alone: **not viable** under the constraints. No
  non-blocking "register pending background work" primitive exists.
- **Viable minimal change:** drive the parent with a **persistent driver** (SDK or
  RPC) instead of one-shot print mode. The session then stays alive; the existing
  followUp path (index.ts:1112) delivers the report when ready; completion is
  `agent_settled` after the report is processed. This preserves async dispatch,
  parallel children, and parent interaction.
- Do **not** "fix" print mode by making `agent_before_settle` await/spin on the
  worker: it burns model turns or blocks the parent, both out of scope.

## 7. Alternative persistent-driver completion contract

SDK — `docs/sdk.md`, `dist/core/agent-session.d.ts`:
- `createAgentSession()` → `session.prompt()` (resolves after settle).
- `session.subscribe((e) => e.type === "agent_settled")` for the completion signal.
- `session.followUp(text)` / `steer(text)` → `Promise<QueuedInputDisposition>`
  (`"queued"` | `"handled"`).
- Keep the session alive (do **not** `session.dispose()`) until the report is
  processed; `session.waitForIdle()` to await without aborting.
- Completion = `agent_settled` after the report-processing run settles.

RPC — `docs/rpc.md`, `docs/rpc-commands.md`, `dist/modes/rpc/rpc-types.d.ts`:
- `pi --mode rpc` is long-lived; keep the child's stdin open (persistent).
- Send `prompt` (disposition `"started"`/`"queued"`/`"handled"`); the report is
  delivered via a `follow_up` command (disposition `"queued"`/`"handled"`) or the
  extension's `sendUserMessage` followUp.
- Completion = `agent_settled` event in the stdout stream.
- `RpcClient.promptAndWait()` / `waitForIdle()`; shutdown by closing stdin.

## 8. Completion semantics (queued vs processed)

- **Queued:** `pi.sendUserMessage(report, { deliverAs: "followUp" })` returns a
  disposition. `"queued"` → in the follow-up queue; holds the lifecycle via
  `hasQueuedMessages()`. `"handled"` → consumed by another extension.
  **Gap:** index.ts:1112 ignores the return value, so a `"handled"` result is not
  detected (report may not be delivered as a followUp).
- **Processed:** `message_end` handler (index.ts:1136) matches the user message in
  the transcript → `confirmed = true` → `_mark-session-report-delivered`.
- **Settled:** `agent_settled` after the report-processing run.

## 9. Rejection / cancellation / session-switch races

- **Rejection:** unchecked `sendUserMessage` disposition (index.ts:1112) — see §8.
- **Cancellation:** `session_shutdown` (index.ts:1190) → `stopSessionWatchers`
  (kills pollers) + `bumpSessionGeneration`; pending runs are **not** marked
  delivered, so a later session can retry.
- **Session switch:** `bumpSessionGeneration` on `session_start`/`session_shutdown`;
  `isCurrentSessionGeneration` guards the watcher `close` handler and the retry
  scheduler, so an old-generation report is discarded rather than delivered to the
  new session.

## 10. Risks

- Print-mode delegated workflows lose the report (core gap, §5).
- Unchecked `sendUserMessage` disposition → silent rejection (index.ts:1112).
- A blocking/spinning `agent_before_settle` "fix" would burn model turns or block
  the parent — both violate the constraints.
- The `orchestra _await-session-report` poller uses `time.sleep`; it is the
  worker-completion detector (async, does not block the parent) and is acceptable.

## 11. Regression acceptance tests

- **T1 interactive (baseline):** TUI parent dispatches; worker finishes after the
  current turn; report followUp delivered; parent processes; `agent_settled` after;
  run marked delivered. (Expected pass — existing behavior.)
- **T2 print (documents gap):** `--print --mode json` parent dispatches; assert the
  report is **lost** when the parent settles before the worker finishes.
  (Expected: report not delivered — limitation confirmed.)
- **T3 SDK persistent:** `createAgentSession()` parent; dispatch; worker finishes;
  report followUp delivered; `agent_settled` after report processed; run delivered.
  (Expected pass.)
- **T4 RPC persistent:** `pi --mode rpc` parent; `prompt`; worker finishes;
  `follow_up`/report delivered; `agent_settled` after; run delivered. (Expected pass.)
- **T5 session-switch race:** dispatch; switch session before worker finishes; assert
  the old report is **not** delivered to the new session (generation guard).
  (Expected pass.)
- **T6 cancellation:** dispatch; `session_shutdown` before worker finishes; assert
  poller killed and report **not** marked delivered (retryable). (Expected pass.)
- **T7 rejection:** force `sendUserMessage` → `"handled"`; assert the report is not
  silently lost, or record the gap. (Documents §8 gap.)
