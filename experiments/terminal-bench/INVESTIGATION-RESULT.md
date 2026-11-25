# Harbor / Orchestra integration investigation result

## Verified

- Persistent Pi RPC inside Harbor completes async delegation without changing Pi or upstream Orchestra.
- Failure followed by recovery dispatch, parallel subagents and later dispatch rounds passed cleanly, including fresh sequential repeats.
- One-second authoritative-status cache avoids per-buffered-event CLI subprocess overhead; existing marker/child/grace/quiet completion rule retained.
- Separate native child sessions collected, preserving parent-only Harbor trajectory input; all three child records/returns verified in a later parallel trial.
- Synthetic process cancellation cleans direct child and descendants promptly with process-group isolation; summary/events retained in tested scenarios.
- Actual user input while a child runs is acknowledged in the same persistent parent session, followed by automatic child return and continuation.
- RPC slash handler output, notification/widget events and on/orchestrate/off DB mode transitions captured without inference.
- Genuine TB2 tasks break-filter-js-from-html and prove-plus-comm each achieved reward1 with no exceptions, on their original environments/instructions/verifiers. Neither spontaneously delegated.

## Final common-runtime regression

Installer uses generic python3-venv and an isolated Orchestra package environment. Shared RPC launcher now uses that environment when present, avoiding system-Python PyYAML mismatch; preinstalled smoke environments retain python3 fallback.

Final break-filter-js-from-html run `results/tb2-break-filter-venv-runtime/2026-10-11__04-13-00/` installed and executed successfully but hit original1200s agent budget while model was still exploring the task; reward0 and AgentTimeoutError. Native parent JSONL and 48482 RPC events show ongoing model reasoning/tools, not failed startup or missing-completion-marker idle waiting. Earlier reward1 is historical evidence, not a promise that every model retry solves the task. No budget enlargement or solution injection.

## Final offline regression

All pass on current experimental code: verify_orchestra_pi.py, verify_orchestra_pi_rpc.py, verify_status_cache.py, verify_child_sessions.py, verify_workdir_inheritance.py, verify_tb2_install.py, cancellation/test_rpc_cancellation.py.

## Remaining boundaries

- Debian/Ubuntu root+apt+internet task setup tested; other operating systems/offline/non-root tasks not supported by these results.
- External user-input bridge through Harbor CLI is not implemented; interaction was direct RPC inside a container.
- Synthetic process-group tests are not exhaustive real Harbor timeout artifact-loss testing.
- Two genuine tasks are integration coverage, not suite-wide benchmark validity or orchestration quality measurement.
- Final common runtime has not been full-evaluated across both genuine tasks on an identical revision; setup succeeded in both images and current first-task execution reached a model timeout.
- Experimental wrapper depends on private Harbor Pi helpers and existing bench runtime modules; cleanup/package boundary work remains before production migration.

No upstream/legacy source changes, destructive cleanup or commits performed for this investigation.
