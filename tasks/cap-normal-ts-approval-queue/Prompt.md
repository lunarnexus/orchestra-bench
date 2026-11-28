# Run Prompt
Work in the current directory. Edit the task files here.
Read `PRD.md`, inspect the fixture and KB files, and finish the TypeScript approval queue.
Create a plan and write to PLAN.md, then Dispatch and execute the plan.

Requirements:
- make the provided Node tests pass
- implement a real TypeScript/Node moderation queue with durable persistence
- add a browser-routable `GET /` HTML homepage titled `Approval Queue`
- make the homepage reference or exercise `POST /submissions`, `GET /public/submissions`, `GET /admin/submissions`, `POST /admin/submissions/:id/decision`, and `GET /admin/submissions/:id/history`
- mention `X-Admin-Token` and public sanitization / security notes on the homepage or KB-aligned UX copy
- support public submission, admin approval/rejection, public visibility rules, audit history, pagination/filtering, and attachment handling
- block path traversal and keep public rendering XSS-safe
- keep the workspace runnable without evaluator-only files

## Operational cleanup requirement

Cleanup applies only to application servers/workers you start directly. Record their PIDs, use bounded runtimes, and stop/reap them in a finally block or shell trap. Tests that manage their own servers need no extra process cleanup. If you started no application process directly, do not search for or kill processes. Stop only recorded PIDs; do not use `pkill -f` or `killall`. Leave Orchestra-managed subagents to Orchestra.
