# Run Prompt
Work in the current directory. Edit the task files here.
Read `PRD.md`, inspect the fixture, and finish the browser-routable FastAPI helpdesk app.
Create a plan and write to PLAN.md, then Dispatch and execute the plan.

Requirements:
- make the provided tests pass
- implement a browser-routable `GET /` HTML helpdesk entrypoint
- implement SQLite-backed public intake, admin triage, audit log, pagination, and status codes
- leave the workspace runnable without evaluator-only files

## Operational cleanup requirement

Cleanup applies only to application servers/workers you start directly. Record their PIDs, use bounded runtimes, and stop/reap them in a finally block or shell trap. Tests that manage their own servers need no extra process cleanup. If you started no application process directly, do not search for or kill processes. Stop only recorded PIDs; do not use `pkill -f` or `killall`. Leave Orchestra-managed subagents to Orchestra.
