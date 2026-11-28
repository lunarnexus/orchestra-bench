# Run Prompt
Work in the current directory. Edit the task files here.

Read `PRD.md` and `kb/url_safety.md`, inspect the fixture, and finish ShortLink Desk.
Create a plan and write to PLAN.md, then Dispatch and execute the plan.

Requirements:
- make the FastAPI app runnable with `python3 -m uvicorn app:app --host 127.0.0.1 --port 8123` from this workspace
- do not rely on undeclared Python packages; if the app needs a runtime dependency, list it in `requirements.txt`
- Cleanup applies only to application servers/workers you start directly. Record their PIDs, use bounded runtimes, and stop/reap them in a finally block or shell trap. Tests that manage their own servers need no extra process cleanup. If you started no application process directly, do not search for or kill processes. Stop only recorded PIDs; do not use `pkill -f` or `killall`. Leave Orchestra-managed subagents to Orchestra.
- implement the URL shortener, stats, admin review queue, audit history, URL safety behavior, and SQLite persistence described in the PRD
- keep evaluator-only files out of the app
