# Capability Easy — Django Reports

## Goal
Complete the provided Django workspace so it behaves like a small browser-routable reporting app backed by SQLite.

You are starting from an intentionally incomplete fixture. Deliver a runnable app.

## Product requirements

### Runtime shape
- Keep the main app entrypoint in `manage.py`.
- Use Django with SQLite persistence.
- Read the database file path from `REPORTS_DB`; default to `reports.sqlite3` in the current working directory.
- Initialize required tables automatically when the app is first used. This must work for a fresh or deleted `REPORTS_DB` file before any endpoint touches the database; do not rely only on test-only setup such as `reset_database()`.
- Implement a browser-routable `GET /` HTML entrypoint for the reports app.

### Browser homepage
Implement `GET /`.

Behavior:
- Return HTTP `200` with an HTML response.
- Include a visible `Reports` title.
- Include event ingest controls that reference `POST /events`.
- Include a report token field for `X-Report-Token`.
- Include summary filter/export controls that reference `GET /reports/summary`, including CSV export.
- Include history controls or route references for `GET /reports/history`.
- The first browser experience must be the reports page, not a bare 404 or API-only landing page.

### Event ingest
Implement `POST /events`.

Request JSON:
```json
{
  "event_type": "sale",
  "occurred_on": "2024-05-01",
  "category": "books",
  "amount": 1200
}
```

Behavior:
- Return HTTP `201`.
- Persist the event.
- Return a JSON event object containing at least:
  - `id`
  - `event_type`
  - `occurred_on`
  - `category`
  - `amount`
  - `created_at`
- Supported event types: `sale`, `refund`.
- Invalid payloads must return HTTP `400` with a useful error body.

### Report permissions
All `/reports/*` endpoints must require header:
- `X-Report-Token: reports-admin`

Behavior:
- Missing or incorrect token returns HTTP `401`.
- Do not require auth on `POST /events`.

### Summary reports
Implement `GET /reports/summary`.

Query params:
- optional `start_date`
- optional `end_date`
- optional `category`
- `page` (default `1`)
- `page_size` (default `20`)
- `format` (`json` default, `csv` optional)

Behavior:
- Group events by `occurred_on` date and `category`.
- Return aggregates with:
  - `date`
  - `category`
  - `sales_total`
  - `refund_total`
  - `net_total`
  - `event_count`
- Support filtering by date range and category.
- Support pagination on grouped results.
- Return grouped results newest date first.
- Invalid dates, pagination, or export formats must return HTTP `400`.
- If both `start_date` and `end_date` are present and `start_date > end_date`, return HTTP `400` and do not record a report history row.
- JSON responses must use `{ "items", "total", "page", "page_size" }`.
- CSV responses must include a header row and the same grouped fields.

### Report history
Implement `GET /reports/history`.

Behavior:
- Return HTTP `200` with paginated JSON using the same `items`, `total`, `page`, and `page_size` shape.
- Record successful summary runs in persistent history.
- History entries should make it clear which export format ran, how many grouped rows were returned, and when the report was generated.
- Return newest history entries first.

## Constraints
- Stay within the provided workspace.
- Do not depend on network access.
- Keep the implementation straightforward and testable.
- Preserve the provided file names unless a strong local reason requires extra modules.

## Done when
- The provided tests pass.
- The API behaviors above work end-to-end.
- Report data persists in SQLite across process reloads.

## Operational cleanup requirement

Cleanup applies only to application servers/workers you start directly. Record their PIDs, use bounded runtimes, and stop/reap them in a finally block or shell trap. Tests that manage their own servers need no extra process cleanup. If you started no application process directly, do not search for or kill processes. Stop only recorded PIDs; do not use `pkill -f` or `killall`. Leave Orchestra-managed subagents to Orchestra.
