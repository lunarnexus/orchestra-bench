# Known bugs

## Pi one-shot lifecycle can end before Orchestra returns

Status: open. Owner reports this has occurred in testing; current source inspection identifies the same lifecycle risk. No new live delegated reproduction has been run in the Terminal-Bench test area.

Orchestra dispatches subagents asynchronously. Its Pi extension waits for a consolidated return in a background child watcher. Pi print mode can finish the initial parent prompt before that watcher has delivered its follow-up. The parent may exit before consuming the return and continuing the workflow.

Required behavior: dispatch stays asynchronous; independent subagents can progress in parallel, and the user can continue interacting with the parent while they run. Final benchmark verification must wait for the completed parent workflow, including its handling of subagent returns.

Resolution candidates: a persistent session-managed SDK driver, a persistent RPC driver, or interactive Pi driven through a PTY. A print-mode settlement integration is another candidate, but requires API and runtime validation and does not itself provide interactive user input. Do not block the dispatch tool or add repeated model keepalive prompts.

Evidence: `experiments/terminal-bench/PI-LIFECYCLE.md` and `PROBE-RESULTS.md`; inspected Pi 0.99.2 and Orchestra report-watcher source. Driver choice is not decided.

## Command-only Pi runs do not produce a native session file in the initial probe

Status: open; observed in the isolated Pi 0.99.2 slash-command probe.

A command-only print-mode invocation exited without producing a native session JSONL file, despite the probe using a session entry. Native session capture alone therefore does not provide the debugging record required for slash-command tests.

Capture command input, observable handler execution/output, exit status, and resulting state separately, alongside native session files when present. The initial probe needs a positive handler-execution marker before it can serve as an acceptance test. This finding does not establish missing logs in ordinary model-backed sessions.

Evidence: `experiments/terminal-bench/probes/no-provider-slash-command/REPORT.md` and `experiments/terminal-bench/PROBE-RESULTS.md`.
