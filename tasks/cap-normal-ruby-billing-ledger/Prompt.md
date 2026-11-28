# Run Prompt
Work in the current directory. Edit the task files here.
Read `PRD.md`, inspect the fixture and KB files, and finish the Ruby billing ledger.
Create a plan and write to PLAN.md, then Dispatch and execute the plan.

Requirements:
- make the provided Ruby tests pass
- implement a real Sinatra API plus CLI backed by durable SQLite persistence
- add a browser-routable `GET /` HTML entrypoint titled `Billing Ledger` that references or controls `POST /customers`, `POST /invoices`, `POST /payments`, `POST /refunds`, `GET /customers/:id/balance`, `GET /customers/:id/ledger`, `GET /customers/:id/reconciliation`, and `GET /customers/:id/export.csv`
- mention CLI parity on the homepage with `ruby cli.rb reconcile CUSTOMER_ID` and `ruby cli.rb export CUSTOMER_ID OUTPUT_PATH`
- support invoices, payments, refunds/credits, idempotency keys, customer balances, ledger history, reconciliation, and CSV export
- keep the workspace runnable without evaluator-only files

## Operational cleanup requirement

Cleanup applies only to application servers/workers you start directly. Record their PIDs, use bounded runtimes, and stop/reap them in a finally block or shell trap. Tests that manage their own servers need no extra process cleanup. If you started no application process directly, do not search for or kill processes. Stop only recorded PIDs; do not use `pkill -f` or `killall`. Leave Orchestra-managed subagents to Orchestra.
