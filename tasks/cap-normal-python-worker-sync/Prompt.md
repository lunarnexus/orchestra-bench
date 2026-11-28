# Run Prompt
Work in the current directory. Edit the task files here.
Read `PRD.md`, inspect the fixture and KB files, and finish the Python sync workspace.
Create a plan and write to PLAN.md, then Dispatch and execute the plan.

Requirements:
- make the provided Python tests pass
- implement a real FastAPI API plus `worker.py` background sync worker with durable SQLite jobs
- add a usable browser-routable `GET /` Doc Sync homepage that references `POST /documents`, `POST /sync-jobs`, `GET /sync-jobs/{job_id}`, `GET /admin/sync-jobs`, and `GET /admin/sync-jobs/{job_id}/history`
- support document create/update, job submission, polling, retries, stale-job recovery, conflict handling, audit history, pagination/filtering, and status codes
- mention worker, retry, and conflict behavior from the homepage so the browser entrypoint reflects the real workflow
- keep the workspace runnable without evaluator-only files

## Operational cleanup requirement

Cleanup applies only to application servers/workers you start directly. Record their PIDs, use bounded runtimes, and stop/reap them in a finally block or shell trap. Tests that manage their own servers need no extra process cleanup. If you started no application process directly, do not search for or kill processes. Stop only recorded PIDs; do not use `pkill -f` or `killall`. Leave Orchestra-managed subagents to Orchestra.
