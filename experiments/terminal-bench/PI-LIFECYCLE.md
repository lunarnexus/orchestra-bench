# Pi slash commands and return lifecycle

Evidence: successful read-only researcher run `adf1191d90e0`.
Full return: `/home/james/workspace/orchestra/state/runs/adf1191d90e0/return.md`.
Research artifact: `/home/james/workspace/orchestra/state/runs/adf1191d90e0/RESEARCH.md`.
Installed Pi version inspected: 0.99.2. No live probe or model call was performed. Results are source evidence, not runtime confirmation.

## Slash commands

Installed `dist/core/agent-session.js:1464–1471,1574–1594` intercepts extension slash commands before inference. `pi --print --mode json '/orch help'` executes the extension handler without inference if the extension is loaded and registers `orch`. If it is not registered, the text falls through as a normal model prompt. A no-inference test must prove extension loading first and deny provider access rather than assume that slash-looking text is safe.

JSON mode emits a session header and any handler-emitted events. `ctx.ui.notify` is a no-op there; assertions need observable command output or persisted state, not TUI notifications.

## Print-mode completion

Installed `dist/core/agent-session.js:1321–1392,665–689,1717–1757,1786–1810` and bundled `runPrintMode` await tracked prompt execution, drain queued steering/followUp messages, and await deferred actions from agent_settled handlers before prompt resolution.

This supports followUps already queued/tracked by Pi. It does not prove that an arbitrary asynchronous watcher or timer which has not yet delivered a followUp holds the parent lifecycle open. The researcher specifically distinguishes tracked followUps from a bare delayed timer.

Orchestra's report watcher starts a child process and injects a followUp once the report is available. Whether that waiting interval is registered with Pi's deferred-settlement lifecycle remains unresolved. Do not infer either guaranteed compatibility or guaranteed premature exit from the Pi result alone.

## Next tests

1. No-provider probe of a registered extension command in print/JSON mode. Assert an observable command event/output and no model-run events.
2. Check current Orchestra extension for an explicit pending-action/deferred-settlement registration covering its report watcher.
3. Runtime delegated workflow confirmation: parent dispatches, delayed report arrives, parent continues and produces a final artifact. Capture native parent and subagent sessions throughout.

RPC remains optional. Print mode is a plausible candidate subject to the specific watcher/lifecycle test.
