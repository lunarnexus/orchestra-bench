"""Exercise the merchant evaluator without starting an application server."""

import json
from pathlib import Path

import pytest


EVALUATOR = (
    Path(__file__).resolve().parents[2]
    / "tasks/cap-advanced-merchant-reconciliation-suite/evaluate/run.sh"
)


@pytest.fixture
def evaluator():
    source = EVALUATOR.read_text().split("<<'PY'\n", 1)[1].rsplit("\nPY", 1)[0]
    namespace = {"__name__": "merchant_evaluator_test"}
    exec(compile(source, str(EVALUATOR), "exec"), namespace)
    return namespace


def run_checks(evaluator, monkeypatch, tmp_path, *, reverse_audit=False,
               lose_decisions=None, lose_audit=False, lose_totals=False,
               decision_label="approve", change_decision=None):
    starts = 0

    def start_server(*args):
        nonlocal starts
        starts += 1
        return object()

    def request(port, method, path, *, data=None, headers=None):
        restarted = starts > 1
        if method == "POST" and path.endswith("/decision"):
            if restarted:
                lost = lose_decisions and path == f"/admin/exceptions/{lose_decisions}/decision"
                return (200 if lost else 409), {}, "{}"
            if "999999" in path:
                return 404, {}, "{}"
            if not data.get("reason"):
                return 422, {}, "{}"
            return (409 if data["reason"] == "too late" else 200), {}, "{}"
        if path == "/admin/exceptions":
            # Resolved decisions are deliberately absent from the pending queue.
            items = [
                {"id": 1, "transaction_id": "TX-1201", "category": "amount_mismatch", "state": "pending"},
                {"id": 2, "transaction_id": "TX-1101", "category": "late_settlement", "state": "pending"},
            ] if not restarted else []
            return 200, {}, json.dumps({"items": items, "total": len(items)})
        if path.startswith("/reports/daily"):
            total = 0 if restarted and lose_totals else 1450
            return 200, {}, json.dumps({"total_amount": total})
        if path == "/reports/exceptions":
            counts = {"approved": 1, "manually_adjusted": 1, "rejected": 0}
            if restarted and change_decision:
                counts[change_decision] -= 1
                counts["rejected"] += 1
            return 200, {}, json.dumps({"by_state": counts})
        if path == "/reports/merchant/M-100":
            events = [f"{decision_label}: evaluator approval", "manual_adjust: evaluator manual adjustment"]
            if reverse_audit:
                events.reverse()
            if restarted and lose_audit:
                events = []
            return 200, {}, "<h2>Audit</h2>" + "".join(f"<p>{e}</p>" for e in events)
        return 200, {"Content-Type": "text/html"}, "{}"

    monkeypatch.setitem(evaluator, "_start_server", start_server)
    monkeypatch.setitem(evaluator, "_stop_server", lambda proc: None)
    monkeypatch.setitem(evaluator, "_request", request)
    return evaluator["_run_functional_checks"](tmp_path)[0]


@pytest.mark.parametrize("payload", [
    {"by_state": {"approved": 1, "manually_adjusted": 1}},
    '{"summary":{"by_state":{"approved":1,"manually_adjusted":1}}}',
    '<p>Counts by state: approved: 1, manually_adjusted: 1</p>',
    '<h2>Counts by state</h2><ul><li>approved: 1</li><li>manually_adjusted: 1</li></ul>',
    '<h2>By state</h2><ul><li>approved: 1</li><li>manually_adjusted: 1</li></ul>',
])
def test_state_counts_accept_documented_json_or_html_reports(evaluator, payload):
    assert evaluator["_report_state_counts"](payload) == {
        "approved": 1, "manually_adjusted": 1, "pending": 0, "rejected": 0,
    }


def test_state_counts_reject_unrelated_category_counts(evaluator):
    assert evaluator["_report_state_counts"](
        '<h2>By category</h2><p>approved: 1, manually_adjusted: 1</p>'
    ) is None


@pytest.mark.parametrize("decision_label", ["approve", "approved"])
def test_audit_order_accepts_action_or_state_wording(evaluator, monkeypatch, tmp_path, decision_label):
    checks = run_checks(evaluator, monkeypatch, tmp_path, decision_label=decision_label)
    assert checks["audit_history_newest_first"]


def test_audit_order_rejects_oldest_first(evaluator, monkeypatch, tmp_path):
    checks = run_checks(evaluator, monkeypatch, tmp_path, reverse_audit=True)
    assert not checks["audit_history_newest_first"]


def test_restart_accepts_unresolved_only_queue(evaluator, monkeypatch, tmp_path):
    checks = run_checks(evaluator, monkeypatch, tmp_path)
    assert checks["data_survives_app_restart"]


@pytest.mark.parametrize("loss", [
    {"lose_decisions": 1}, {"lose_decisions": 2},
    {"lose_audit": True}, {"lose_totals": True},
    {"change_decision": "approved"}, {"change_decision": "manually_adjusted"},
])
def test_restart_rejects_lost_state(evaluator, monkeypatch, tmp_path, loss):
    checks = run_checks(evaluator, monkeypatch, tmp_path, **loss)
    assert not checks["data_survives_app_restart"]


CSV_HEADERS = {"Content-Type": "text/csv; charset=utf-8"}
CSV_HEADER_LINE = "transaction_id,merchant_id,amount,currency,category,state"
EXPECTED_EXCEPTION_ROWS = [
    ("TX-1101", "M-100", "30.00", "USD", "late_settlement", "pending"),
    ("TX-1201", "M-100", "80.20", "USD", "amount_mismatch", "pending"),
    ("TX-1301", "M-900", "15.00", "USD", "missing_settlement", "pending"),
    ("TX-4001", "M-400", "75.00", "EUR", "currency_mismatch", "pending"),
    ("TX-6001", "M-500", "60.00", "USD", "duplicate_transaction_id", "pending"),
    ("TX-7001", "M-700", "10.00", "USD", "unexpected_settlement", "pending"),
    ("TX-8001", "M-800", "20.00", "USD", "missing_settlement", "pending"),
]


def _csv_body(*rows):
    return "\n".join([CSV_HEADER_LINE] + [",".join(row) for row in rows]) + "\n"


def _csv_export(evaluator, body1, body2=None, *, status=200, content_type="text/csv; charset=utf-8",
                traversal_status=400, traversal_body=""):
    return evaluator["_csv_export_ok"](
        status, {"Content-Type": content_type}, body1,
        status, {"Content-Type": content_type}, body2 if body2 is not None else body1,
        traversal_status, traversal_body, None,
    )


def test_csv_export_accepts_exception_only_rows(evaluator):
    assert _csv_export(evaluator, _csv_body(*EXPECTED_EXCEPTION_ROWS))


def test_csv_export_accepts_full_reconciliation_with_matched_rows(evaluator):
    rows = [("TX-1001", "M-100", "100.00", "USD", "matched", "matched")] + EXPECTED_EXCEPTION_ROWS
    assert _csv_export(evaluator, _csv_body(*rows))


def test_csv_export_rejects_header_only_empty_rows(evaluator):
    assert not _csv_export(evaluator, CSV_HEADER_LINE + "\n")


def test_csv_export_rejects_matched_rows_without_exceptions(evaluator):
    assert not _csv_export(evaluator, _csv_body(("TX-1001", "M-100", "100.00", "USD", "matched", "matched")))


def test_csv_export_rejects_unrelated_rows(evaluator):
    rows = [("TX-9001", "M-100", "-40.00", "USD", "refund", "matched")]
    assert not _csv_export(evaluator, _csv_body(*rows))


def test_csv_export_rejects_id_substring_false_positives(evaluator):
    rows = list(EXPECTED_EXCEPTION_ROWS)
    rows[1] = ("XTX-1201", "M-100", "80.20", "USD", "amount_mismatch", "pending")
    assert not _csv_export(evaluator, _csv_body(*rows))


def test_csv_export_rejects_exception_row_without_category_or_state(evaluator):
    rows = list(EXPECTED_EXCEPTION_ROWS)
    rows[1] = ("TX-1201", "M-100", "80.20", "USD", "amount_mismatch", "")
    assert not _csv_export(evaluator, _csv_body(*rows))


def test_csv_export_rejects_changed_output_between_requests(evaluator):
    body = _csv_body(*EXPECTED_EXCEPTION_ROWS)
    assert not _csv_export(evaluator, body, body + "TX-1001,M-100,100.00,USD,matched,matched\n")


def test_csv_export_rejects_traversal_leak_or_success(evaluator):
    body = _csv_body(*EXPECTED_EXCEPTION_ROWS)
    assert not _csv_export(evaluator, body, traversal_status=200, traversal_body="root:x:0:0:root")
    assert not _csv_export(evaluator, body, traversal_status=200, traversal_body="")


def test_csv_export_rejects_wrong_status_or_content_type(evaluator):
    body = _csv_body(*EXPECTED_EXCEPTION_ROWS)
    assert not _csv_export(evaluator, body, status=404)
    assert not _csv_export(evaluator, body, content_type="application/json")


def test_csv_export_records_found_exception_ids(evaluator):
    details = {}
    evaluator["_csv_export_ok"](
        200, CSV_HEADERS, _csv_body(*EXPECTED_EXCEPTION_ROWS),
        200, CSV_HEADERS, _csv_body(*EXPECTED_EXCEPTION_ROWS),
        400, "", details,
    )
    assert details["csv_exception_ids"] == sorted(row[0] for row in EXPECTED_EXCEPTION_ROWS)


@pytest.mark.parametrize("parameter", ["id", "exception_id"])
def test_route_documentation_accepts_equivalent_parameter_names(evaluator, parameter):
    assert evaluator["_has_route_reference"](
        f"<li>POST /admin/exceptions/{{{parameter}}}/decision</li>",
        "POST", "/admin/exceptions/{id}/decision",
    )


@pytest.mark.parametrize("documentation", [
    '<li><code>POST</code> <code>/admin/exceptions/{exception_id}/decision</code></li>',
    '<tr><td>POST</td><td>/admin/exceptions/{exception_id}/decision</td></tr>',
    '<p><strong>POST</strong>\n<code>/admin/exceptions/&#123;exception_id&#125;/decision</code></p>',
    '<form method="post" action="/admin/exceptions/{exception_id}/decision"><button>Decide</button></form>',
])
def test_route_documentation_accepts_rendered_html_and_controls(evaluator, documentation):
    assert evaluator["_has_route_reference"](documentation, "POST", "/admin/exceptions/{id}/decision")


@pytest.mark.parametrize("documentation", [
    '<!-- POST /admin/exceptions/{id}/decision -->',
    '<script>const route = "POST /admin/exceptions/{id}/decision";</script>',
    '<style>/* POST /admin/exceptions/{id}/decision */</style>',
    '<p>POST /admin/exceptions/{id}/decision-unrelated</p>',
    '<form method="post" action="/other"></form><form method="get" action="/admin/exceptions/{id}/decision"></form>',
    '<code>GET</code> <code>/admin/exceptions/{id}/decision</code>',
])
def test_route_documentation_rejects_hidden_or_unrelated_references(evaluator, documentation):
    assert not evaluator["_has_route_reference"](documentation, "POST", "/admin/exceptions/{id}/decision")


@pytest.mark.parametrize("documentation", [
    "GET /admin/exceptions/{exception_id}/decision",
    "POST /admin/other/{exception_id}/decision",
    "POST /admin/exceptions/{exception_id}/delete",
])
def test_route_documentation_rejects_wrong_method_or_path(evaluator, documentation):
    assert not evaluator["_has_route_reference"](
        documentation, "POST", "/admin/exceptions/{id}/decision",
    )
