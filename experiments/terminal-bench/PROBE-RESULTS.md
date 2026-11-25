# Initial probe results

## Orchestra report lifecycle — source inspection

Researcher run `b89e7cc56e18` succeeded; full return at `/home/james/workspace/orchestra/state/runs/b89e7cc56e18/return.md`.

The inspected Orchestra Pi extension starts an asynchronous report child watcher and sends its followUp from the child-close callback (`index.ts:1038–1125`, delivery at 1112). It does not register `agent_before_settle` or deferred settlement work covering the watcher interval.

Combined with inspected Pi 0.99.2 print-mode behavior, a report that arrives after the initial prompt has settled is not guaranteed to reach the parent before process exit. This is source evidence of a lifecycle gap, not a live delegated-workflow test. Avoid a universal claim that every print run loses reports: arrival timing can differ.

Do not adopt the researcher's proposed inline-blocking dispatch fix: Orchestra decision D-RETURN-006 requires asynchronous dispatch. Any proposed settlement hook must be checked against Pi's actual API and must not create repeated model turns/keepalive prompts (D-RETURN-008). Alternative: a session-managed SDK driver or RPC, chosen from evidence and approved scope. No Orchestra source edits are authorized.

## No-provider slash probe — runtime result

Builder run `3b26cae60931` succeeded. Artifacts:

- `probes/no-provider-slash-command/REPORT.md`
- `probes/no-provider-slash-command/commands.md`
- `probes/no-provider-slash-command/probe-extension.ts`

Reported two offline print-mode runs of `/probe`, including an explicit extension and before-provider-request guard. Both exited 0; no session file was created. First had no stdout/stderr; second had only a stderr warning. The builder reports appendEntry remained in memory and command-only runs did not persist native JSONL.

Limit: the summary supplies no positive emitted command marker, so exit 0 and absence of provider/session events are not independently sufficient to prove handler execution. Retain the source-backed command-interception result and treat the runtime persistence finding as version-specific; strengthen positive execution evidence before using this as an acceptance test.

## Next boundary

Harbor is absent and host Python is 3.11.15; Docker daemon 29.6.1 is available. Await approval for an isolated Harbor/Python >=3.12 environment and fixture image build/oracle run. This requires no model calls. Keep legacy engine and unrelated dirty files untouched.
