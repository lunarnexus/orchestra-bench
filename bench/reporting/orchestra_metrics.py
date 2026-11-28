"""Orchestra behavior extraction from Pi sessions and Orchestra artifacts."""

from __future__ import annotations

import ast
import json
import re
from hashlib import sha256
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from .session_debug import classify_session

_RETURN_HEADER_RE = re.compile(r"^Orchestra return \([^)]+\):\s*$", re.MULTILINE)
_RETURN_STEP_RE = re.compile(r"^Step (\d+) — ([^\n]+?) \[(succeeded|failed|skipped)\]\s*$", re.MULTILINE)
_REPORT_HEADER_RE = re.compile(r"^Orchestra report \([^)]+\) — [^\n]+$", re.MULTILINE)
_REPORT_JOB_RE = re.compile(r"^  #(\d+) ([^\n]+?) \[(succeeded|failed|skipped)\] ([^\s]+)[ \t]*$", re.MULTILINE)
_ACK_JOB_RE = re.compile(r"\b[0-9a-f]{32}:\d+\s+\([^)]+\)")
_WAIT_RE = re.compile(
    r"\b(?:I(?:'m| am|'ll| will)?|we(?:'re| are|'ll| will)?)\s+"
    r"(?:still\s+)?(?:wait|await)(?:ing)?\b|^\s*(?:still\s+)?(?:waiting|awaiting)\b",
    re.IGNORECASE | re.MULTILINE,
)
_INTEGRATED_RE = re.compile(r"\b(integrat|advance the plan|final readiness summary|all acceptance criteria confirmed|synthesiz)\b", re.IGNORECASE)
_NO_CHILD_REASON = "no reason recorded"


@dataclass(frozen=True)
class _SummaryEvent:
    role: str
    status: str
    timestamp: datetime | None
    text: str
    child_id: str = ""
    reason: str = ""


@dataclass(frozen=True)
class _SessionEvidence:
    kind: str
    path: Path
    session_id: str
    timestamps: tuple[datetime, ...]
    # Paired dispatch records: role/goal/task_label/tool_call_id + result ("", "accepted", or "rejected").
    dispatches: tuple[dict[str, str], ...]
    started_roles: tuple[str, ...]
    return_events: tuple[_SummaryEvent, ...]
    waiting_signals: tuple[datetime, ...]
    integration_signals: tuple[datetime, ...]
    completion_before_returns: bool | None


def _parse_timestamp(value: Any) -> datetime | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            return datetime.fromtimestamp(value / 1000, tz=timezone.utc)
        except (ValueError, OverflowError, OSError):
            return None
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _read_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (FileNotFoundError, OSError, TypeError, ValueError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _read_jsonl_events(path: Path) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return events
    except OSError:
        return events
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        try:
            event = json.loads(stripped)
        except (TypeError, ValueError):
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


def _message_text(message: dict[str, Any]) -> str:
    content = message.get("content")
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    parts: list[str] = []
    for item in content:
        if not isinstance(item, dict):
            parts.append(str(item))
            continue
        item_type = str(item.get("type") or "")
        if item_type == "text":
            text = str(item.get("text") or "")
            if text:
                parts.append(text)
            continue
        text = item.get("text") or item.get("thinking") or item.get("content")
        if text is not None:
            parts.append(str(text))
    return "\n".join(parts)


def _orchestra_summary_events(
    text: str, *, timestamp: datetime | None, message_timestamp: Any = None
) -> list[_SummaryEvent]:
    """Read jobs from an Orchestra2 consolidated user message.

    Message timestamps survive copied transcripts and normalized RPC events.
    Bundle + step identities preserve distinct jobs with the same role.
    """
    core_report = _REPORT_HEADER_RE.match(text) is not None
    if not core_report and not _RETURN_HEADER_RE.match(text):
        return []
    bundle = sha256(text.encode()).hexdigest()
    identity = f"{message_timestamp}:{bundle}"
    matches = list((_REPORT_JOB_RE if core_report else _RETURN_STEP_RE).finditer(text))
    events: list[_SummaryEvent] = []
    for index, match in enumerate(matches):
        step, role, status = match.groups()[:3]
        child_id = match.group(4) if core_report else f"{identity}:{step}"
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        body = text[match.end():end].strip()
        reason = " ".join(body.splitlines()[0].split())[:160] if body and status == "failed" else ""
        events.append(_SummaryEvent(
            role=role, status=status, timestamp=timestamp, text=match.group(),
            child_id=child_id, reason=reason,
        ))
    return events


def _parent_output(message: dict[str, Any]) -> str:
    """Visible assistant prose, excluding thinking, code blocks and quotations."""
    if message.get("role") != "assistant":
        return ""
    content = message.get("content")
    if isinstance(content, str):
        text = content
    elif isinstance(content, list):
        text = "\n".join(
            str(block.get("text") or "") for block in content
            if isinstance(block, dict) and block.get("type") == "text"
        )
    else:
        return ""
    fence = ""
    lines: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if fence:
            if line.startswith(fence):
                fence = ""
        elif line.startswith(("```", "~~~")):
            fence = line[:3]
        elif not line.startswith(">"):
            lines.append(raw_line)
    return "\n".join(lines)


def _completion_declared(message: dict[str, Any]) -> bool:
    """Only a standalone sentinel in visible parent output declares completion."""
    return any(line.strip() == "BENCH_PARENT_DONE" for line in _parent_output(message).splitlines())


def _dispatch_key(record: dict[str, str]) -> tuple[str, str, str]:
    return (
        record.get("role", "").strip().lower(),
        record.get("goal", "").strip().lower(),
        record.get("task_label", "").strip().lower(),
    )


_CONCRETE_REJECTION_REASONS = (
    ("global concurrency limit exceeded", re.compile(r"\bglobal\s+concurrency limit exceeded\b")),
    ("per-session concurrency limit exceeded", re.compile(r"\bper[- ]?session\s+concurrency limit exceeded\b")),
    ("model concurrency limit exceeded", re.compile(r"\bmodel\s+concurrency limit exceeded\b")),
)


def _rejection_reason(text: str) -> str:
    """Pick the most specific rejection reason present in an orch_dispatch result.

    Concrete reasons (e.g. `model concurrency limit exceeded`) win over the generic
    `dispatch was not accepted` marker; otherwise the leading detail segment before the
    marker is preserved, and only then does the generic label apply.
    """
    lowered = " ".join(text.lower().split())
    for reason, pattern in _CONCRETE_REJECTION_REASONS:
        if pattern.search(lowered):
            return reason
    marker_index = None
    for marker in ("dispatch was not accepted", "not accepted"):
        index = lowered.find(marker)
        if index != -1 and (marker_index is None or index < marker_index):
            marker_index = index
    if marker_index is not None:
        prefix = " ".join(text.split())[:marker_index].strip(" ;,:-").strip()
        if 3 <= len(prefix) <= 80:
            return prefix
    return " ".join(text.split())[:160] or "dispatch was not accepted"


def _dispatch_result(is_error: Any, text: str, tool_call_id: str) -> dict[str, str] | None:
    if not isinstance(is_error, bool):
        return None
    return {
        "tool_call_id": tool_call_id,
        "result": "rejected" if is_error else "accepted",
        "reason": _rejection_reason(text) if is_error else "",
        "job_count": str(max(1, len(set(_ACK_JOB_RE.findall(text))))) if not is_error else "0",
    }


def _pair_dispatch_records(
    attempts: list[dict[str, str]], results: list[dict[str, str]]
) -> tuple[dict[str, str], ...]:
    records = [{**attempt, "result": "", "reason": ""} for attempt in attempts]
    used = [False] * len(records)

    def find_by_id(tool_call_id: str) -> int | None:
        if not tool_call_id:
            return None
        for index, record in enumerate(records):
            if not used[index] and record["tool_call_id"] == tool_call_id:
                return index
        return None

    fifo = 0
    for result in results:
        target = find_by_id(result["tool_call_id"])
        if target is None and not result["tool_call_id"]:
            while fifo < len(records) and used[fifo]:
                fifo += 1
            if fifo < len(records):
                target = fifo
        if target is None:
            # Result without a matching attempt in this source: keep it as dispatch evidence.
            records.append(
                {
                    "role": "",
                    "goal": "",
                    "task_label": "",
                    "tool_call_id": result["tool_call_id"],
                    "result": result["result"],
                    "reason": str(result.get("reason") or ""),
                    "job_count": result.get("job_count", "0"),
                }
            )
            used.append(True)
        else:
            used[target] = True
            records[target]["result"] = result["result"]
            records[target]["reason"] = str(result.get("reason") or "")
            records[target]["job_count"] = result.get("job_count", "0")
    return tuple(records)


def _summarize_session(path: Path) -> _SessionEvidence:
    events = _read_jsonl_events(path)
    session_id = path.stem
    if events:
        session_id = str(events[0].get("id") or session_id)

    kind = classify_session(path, session_id=session_id)
    timestamps: list[datetime] = []
    dispatch_attempts: list[dict[str, str]] = []
    dispatch_results: list[dict[str, str]] = []
    started_roles: list[str] = []
    pending_dispatch_roles: list[str] = []
    seen_dispatch_tool_ids: set[str] = set()
    seen_dispatch_result_ids: set[str] = set()
    seen_return_ids: set[str] = set()
    return_events: list[_SummaryEvent] = []
    waiting_signals: list[datetime] = []
    integration_signals: list[datetime] = []
    pending_dispatches = 0
    completion_before_returns: bool | None = None

    for event in events:
        timestamp = _parse_timestamp(event.get("timestamp"))
        if timestamp is not None:
            timestamps.append(timestamp)
        event_type = str(event.get("type") or "")
        if event_type in {"message", "message_end", "turn_end"}:
            raw_message = event.get("message")
            if isinstance(raw_message, dict):
                message = raw_message
            elif isinstance(raw_message, str) and raw_message.startswith("{"):
                try:
                    parsed_message = ast.literal_eval(raw_message)
                except (ValueError, SyntaxError):
                    parsed_message = {}
                message = parsed_message if isinstance(parsed_message, dict) else {}
            else:
                message = {}
        else:
            if event_type == "tool_execution_start" and str(event.get("toolName") or "") == "orch_dispatch":
                # Harness events: the start carries the attempt; pair it with tool_execution_end below.
                arguments = event.get("arguments") if isinstance(event.get("arguments"), dict) else {}
                if not arguments:
                    raw_args = event.get("args")
                    arguments = raw_args if isinstance(raw_args, dict) else {}
                tool_call_id = str(event.get("toolCallId") or "")
                if tool_call_id and tool_call_id in seen_dispatch_tool_ids:
                    continue
                if tool_call_id:
                    seen_dispatch_tool_ids.add(tool_call_id)
                dispatch_attempts.append(
                    {
                        "role": str(arguments.get("role") or "").strip(),
                        "goal": str(arguments.get("goal") or "").strip(),
                        "task_label": str(arguments.get("taskLabel") or arguments.get("task_label") or "").strip(),
                        "tool_call_id": tool_call_id,
                    }
                )
                continue
            if event_type == "tool_execution_end" and str(event.get("toolName") or "") == "orch_dispatch":
                tool_call_id = str(event.get("toolCallId") or "")
                if not tool_call_id or tool_call_id not in seen_dispatch_result_ids:
                    if tool_call_id:
                        seen_dispatch_result_ids.add(tool_call_id)
                    text = _message_text(event.get("result") if isinstance(event.get("result"), dict) else {})
                    result = _dispatch_result(event.get("isError"), text, tool_call_id)
                    if result:
                        dispatch_results.append(result)
                        if result["result"] == "accepted":
                            pending_dispatches += 1
                continue
            data = event.get("data") if isinstance(event.get("data"), dict) else {}
            text = ""
            if isinstance(data, dict):
                text = str(data.get("text") or "")
            if text and _INTEGRATED_RE.search(text):
                if timestamp is not None:
                    integration_signals.append(timestamp)
            continue
        if not message:
            continue
        role = str(message.get("role") or "")
        text = _message_text(message)
        timestamp = timestamp or _parse_timestamp(message.get("timestamp"))
        if kind == "main" and _completion_declared(message):
            completion_before_returns = bool(completion_before_returns or pending_dispatches)
        if role == "assistant":
            content = message.get("content")
            if isinstance(content, list):
                for item in content:
                    if not isinstance(item, dict):
                        continue
                    if str(item.get("type") or "") != "toolCall":
                        continue
                    if str(item.get("name") or "") != "orch_dispatch":
                        continue
                    arguments = item.get("arguments") if isinstance(item.get("arguments"), dict) else {}
                    if not isinstance(arguments, dict):
                        continue
                    tool_call_id = str(item.get("id") or item.get("toolCallId") or "")
                    if tool_call_id and tool_call_id in seen_dispatch_tool_ids:
                        continue
                    if tool_call_id:
                        seen_dispatch_tool_ids.add(tool_call_id)
                    dispatch_attempts.append(
                        {
                            "role": str(arguments.get("role") or "").strip(),
                            "goal": str(arguments.get("goal") or "").strip(),
                            "task_label": str(arguments.get("taskLabel") or arguments.get("task_label") or "").strip(),
                            "tool_call_id": tool_call_id,
                        }
                    )
                    pending_dispatch_roles.append(str(arguments.get("role") or "").strip())
        if role == "toolResult" and str(message.get("toolName") or "") == "orch_dispatch":
            tool_call_id = str(message.get("toolCallId") or "")
            if not tool_call_id or tool_call_id not in seen_dispatch_result_ids:
                if tool_call_id:
                    seen_dispatch_result_ids.add(tool_call_id)
                result = _dispatch_result(message.get("isError"), text, tool_call_id)
                if result:
                    dispatch_results.append(result)
                    if result["result"] == "accepted":
                        pending_dispatches += 1
        summaries = _orchestra_summary_events(
            text, timestamp=timestamp, message_timestamp=message.get("timestamp")
        ) if role == "user" else []
        new_returns = False
        for summary in summaries:
            if summary.child_id in seen_return_ids:
                continue
            seen_return_ids.add(summary.child_id)
            return_events.append(summary)
            new_returns = True
        if new_returns:
            # Orchestra consolidates only after all outstanding session jobs and
            # configured follow-ups finish. Repeated copies cannot clear a new epoch.
            pending_dispatches = 0
        if summaries:
            continue
        if timestamp is not None:
            if kind == "main" and pending_dispatches and _WAIT_RE.search(_parent_output(message)):
                waiting_signals.append(timestamp)
            if _INTEGRATED_RE.search(text):
                integration_signals.append(timestamp)

    return _SessionEvidence(
        kind=kind,
        path=path,
        session_id=session_id,
        timestamps=tuple(timestamps),
        dispatches=_pair_dispatch_records(dispatch_attempts, dispatch_results),
        started_roles=tuple(started_roles),
        return_events=tuple(return_events),
        waiting_signals=tuple(waiting_signals),
        integration_signals=tuple(integration_signals),
        completion_before_returns=completion_before_returns,
    )


def _recorded_observations(run_root: Path) -> dict[str, Any]:
    """Parent-only facts, with per-source ordering and physical transcript lines.

    Jobs without a recorded return are not asserted to be running. No state is
    inferred from child prose, process exits, or an unidentifiable acknowledgement.
    """
    parents: dict[str, tuple[Path, int]] = {}
    for path in sorted((run_root / "artifacts/pi-sessions").rglob("*.jsonl")):
        if classify_session(path) == "worker":
            continue
        events = _read_jsonl_events(path)
        session_id = next((str(event.get("id") or "") for event in events if event.get("type") == "session"), "")
        if any(event.get("type") == "message" for event in events) and classify_session(path, session_id=session_id) != "worker":
            key = session_id or str(path)
            if key not in parents or len(events) > parents[key][1]:
                parents[key] = (path, len(events))
    sources = [path for path, _ in parents.values()]
    harness = run_root / "artifacts/harness/events.jsonl"
    if not sources and harness.is_file():
        sources = [harness]
    observed: dict[str, Any] = {
        "available": False, "sources": [], "dispatch_accepted": None,
        "status_actions": None, "events": [], "unparsed_records": [],
    }
    accepted = 0
    actions: Counter[str] = Counter()
    for path in sources:
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        relative = path.relative_to(run_root).as_posix()
        pending: set[str] = set()
        ledger_known = True
        seen_calls: set[str] = set()
        seen_results: set[str] = set()
        for number, line in enumerate(lines, 1):
            if not line.strip():
                continue
            reference = f"{relative}:{number}"
            try:
                event = json.loads(line)
                if not isinstance(event, dict):
                    raise ValueError("not an event")
            except ValueError:
                observed["unparsed_records"].append(reference)
                ledger_known = False
                continue
            observed["available"] = True
            if relative not in observed["sources"]:
                observed["sources"].append(relative)
            kind = event.get("type")
            message = event.get("message", {})
            if isinstance(message, str):
                try:
                    message = ast.literal_eval(message)
                except (ValueError, SyntaxError):
                    message = {}
            if not isinstance(message, dict):
                message = {}
            timestamp = _parse_timestamp(event.get("timestamp")) or _parse_timestamp(message.get("timestamp"))
            location = {"reference": reference, "timestamp": timestamp.isoformat() if timestamp else None}
            calls = []
            result = None
            if path == harness:
                if kind == "tool_execution_start":
                    calls = [{"name": event.get("toolName"), "id": event.get("toolCallId"), "arguments": event.get("args") or event.get("arguments") or {}}]
                elif kind == "tool_execution_end" and event.get("toolName") == "orch_dispatch":
                    payload = event.get("result")
                    result = dict(payload) if isinstance(payload, dict) else {}
                    result.update(toolCallId=event.get("toolCallId"), isError=event.get("isError", result.get("isError")))
            elif kind == "message":
                if message.get("role") == "assistant" and isinstance(message.get("content"), list):
                    calls = [block for block in message["content"] if isinstance(block, dict) and block.get("type") == "toolCall"]
                elif message.get("role") == "toolResult" and message.get("toolName") == "orch_dispatch":
                    result = message
            for call in calls:
                if call.get("name") != "orch_status":
                    continue
                call_id = str(call.get("id") or "")
                if call_id and call_id in seen_calls:
                    continue
                if call_id:
                    seen_calls.add(call_id)
                arguments = call.get("arguments")
                action = str(arguments.get("action") or "unspecified") if isinstance(arguments, dict) else "unspecified"
                actions[action] += 1
                observed["events"].append({"kind": "status_call", "action": action, **location})
            if result is not None:
                call_id = str(result.get("toolCallId") or "")
                if call_id and call_id in seen_results:
                    continue
                if call_id:
                    seen_results.add(call_id)
                if result.get("isError") is False:
                    accepted += 1
                    jobs = sorted({match.split()[0] for match in _ACK_JOB_RE.findall(_message_text(result))})
                    pending.update(jobs)
                    ledger_known = ledger_known and bool(jobs)
                    observed["events"].append({"kind": "dispatch_accepted", "job_ids": jobs, **location})
                elif result.get("isError") is not True:
                    ledger_known = False
            if kind not in ({"message_end"} if path == harness else {"message"}):
                continue
            text = _message_text(message)
            if message.get("role") == "user" and _REPORT_HEADER_RE.match(text):
                returned = sorted({summary.child_id for summary in _orchestra_summary_events(text, timestamp=timestamp)})
                pending.difference_update(returned)
                observed["events"].append({"kind": "consolidated_report", "job_ids": returned, **location})
            elif message.get("role") == "user" and _RETURN_HEADER_RE.match(text):
                # Older returns carry step numbers rather than stable job IDs.
                ledger_known = False
            if _completion_declared(message):
                observed["events"].append({"kind": "completion_sentinel", "jobs_without_recorded_return": sorted(pending) if ledger_known else None, **location})
    if observed["available"]:
        observed["dispatch_accepted"] = accepted
        observed["status_actions"] = dict(actions)
    return observed


def _empty_metrics() -> dict[str, Any]:
    return {
        "dispatch_attempts": None,
        "dispatch_accepted": None,
        "dispatch_rejected": None,
        "dispatch_rejection_reasons": None,
        "roles_requested": None,
        "roles_started": None,
        "roles_returned": None,
        "duplicate_same_slice_dispatches": None,
        "same_slice_dispatches": None,
        "child_returns": {"ok": None, "error": None, "blocker": None},
        "child_sessions": {"completed": None, "failed": None, "skipped": None, "timed_out": None, "reconciled": None, "active": None, "inferred_active": None},
        "child_failure_reasons": None,
        "parent": {"waited": None, "integrated": None, "finalized_before_children": None},
        "dispatch": {"attempts": None, "accepted": None, "rejected": None, "rejection_reasons": None},
        "roles": {"requested": None, "started": None, "returned": None},
        "children": {"returns": {"ok": None, "error": None, "blocker": None}, "sessions": {"completed": None, "failed": None, "skipped": None, "timed_out": None, "reconciled": None, "active": None, "inferred_active": None}, "failure_reasons": None},
        "evidence": {"pi_sessions": False, "orchestra_debug": False},
    }


def _finalize_list(value: list[str], *, seen: bool) -> list[str] | None:
    if not seen:
        return None
    return value


def _finalize_count(value: int, *, seen: bool) -> int | None:
    if not seen:
        return None
    return value


def _finalize_bool(value: bool | None) -> bool | None:
    return value


def _store_unique(target: list[str], value: str) -> None:
    if value and value not in target:
        target.append(value)


def _coerce_orchestra_flag(value: object) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        if value in {"true", "True", "1"}:
            return True
        if value in {"false", "False", "0"}:
            return False
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if value == 1:
            return True
        if value == 0:
            return False
    return None


def _load_orchestra_mode(run_root: Path) -> bool | None:
    for candidate in (run_root / "result.json", run_root / ".bench_run.json"):
        payload = _read_json(candidate)
        if not payload:
            continue
        sources = [payload]
        for key in ("details", "provenance", "config"):
            source = payload.get(key)
            if isinstance(source, dict):
                sources.append(source)
                nested = source.get("provenance")
                if isinstance(nested, dict):
                    sources.append(nested)
        for source in sources:
            if not isinstance(source, dict):
                continue
            flag = _coerce_orchestra_flag(source.get("orchestra"))
            if flag is not None:
                return flag
    return None


def extract_orchestra_metrics(run_dir: Path | str) -> dict[str, Any]:
    run_root = Path(run_dir)
    sessions_dir = run_root / "artifacts" / "pi-sessions"
    debug_dir = run_root / "artifacts" / "orchestra-debug"

    metrics = _empty_metrics()
    metrics["observations"] = _recorded_observations(run_root)
    dispatch_reasons: Counter[str] = Counter()
    role_started: list[str] = []
    role_returned: list[str] = []
    role_requested: list[str] = []
    child_completed = child_failed = child_skipped = child_timed_out = child_reconciled = child_active = child_inferred_active = 0
    accepted_jobs = 0
    # Stable identity per child run: (role, session id token); line text is the fallback for
    # malformed summaries that carry neither, so they keep counting like before.
    seen_return_identities: set[tuple[str, str]] = set()
    child_failure_reasons: Counter[str] = Counter()
    child_returns_ok = child_returns_error = child_returns_blocker = 0
    dispatch_attempts = 0
    dispatch_accepted = 0
    dispatch_rejected = 0
    duplicate_same_slice_dispatches = 0
    saw_dispatch_evidence = False
    saw_child_evidence = False
    saw_return_evidence = False
    saw_parent_evidence = False
    parent_waited = None
    parent_integrated = None
    parent_finalized_before_children = None

    if sessions_dir.is_dir():
        metrics["evidence"]["pi_sessions"] = True
        session_evidence = [_summarize_session(path) for path in sorted(sessions_dir.rglob("*.jsonl"))]
    else:
        session_evidence = []
    harness_events = run_root / "artifacts" / "harness" / "events.jsonl"
    if harness_events.is_file():
        metrics["evidence"]["harness_events"] = True
        session_evidence.append(_summarize_session(harness_events))

    if debug_dir.is_dir():
        metrics["evidence"]["orchestra_debug"] = True

    orchestra_mode = _load_orchestra_mode(run_root)

    # Global dedup: one nonempty tool_call_id is one dispatch; a keyless role/goal/task
    # repeat from another source (e.g. copied pi-session vs harness events) counts once.
    seen_tool_call_ids: set[str] = set()
    dispatch_key_owners: dict[tuple[str, str, str], Path] = {}
    same_source_keys: dict[Path, set[tuple[str, str, str]]] = defaultdict(set)

    for evidence in session_evidence:
        if evidence.kind == "worker":
            saw_child_evidence = True
        else:
            saw_parent_evidence = True

        source_seen_keys = same_source_keys[evidence.path]
        for record in evidence.dispatches:
            tool_call_id = str(record.get("tool_call_id") or "")
            role = str(record.get("role") or "")
            dispatch_key = _dispatch_key(record)

            if tool_call_id:
                if tool_call_id in seen_tool_call_ids:
                    continue
                seen_tool_call_ids.add(tool_call_id)
            else:
                owner = dispatch_key_owners.get(dispatch_key)
                if owner is not None and owner != evidence.path:
                    continue
            dispatch_key_owners.setdefault(dispatch_key, evidence.path)

            saw_dispatch_evidence = True
            dispatch_attempts += 1
            _store_unique(role_requested, role)
            # Same-source repeats of the same slice are real attempts; flag them as duplicates.
            if all(dispatch_key) and dispatch_key in source_seen_keys:
                duplicate_same_slice_dispatches += 1
            source_seen_keys.add(dispatch_key)

            result = str(record.get("result") or "")
            if result == "accepted":
                dispatch_accepted += 1
                accepted_jobs += int(record.get("job_count") or "1")
                _store_unique(role_started, role)
            elif result == "rejected":
                dispatch_rejected += 1
                reason = str(record.get("reason") or "").strip() or "dispatch was not accepted"
                dispatch_reasons[reason] += 1

        if evidence.return_events:
            saw_return_evidence = True
        if evidence.waiting_signals:
            parent_waited = True
        if evidence.integration_signals:
            parent_integrated = True
        if evidence.kind == "main" and evidence.completion_before_returns is not None:
            parent_finalized_before_children = bool(
                parent_finalized_before_children or evidence.completion_before_returns
            )

        # Prefer explicit child return summaries and derive started/returned roles from them.
        for summary in evidence.return_events:
            role = summary.role.strip()
            if role:
                _store_unique(role_returned, role)
                _store_unique(role_started, role)
            identity = (
                (summary.role.strip().lower(), summary.child_id.lower())
                if (summary.role or summary.child_id)
                else ("", summary.text)
            )
            # Duplicated terminal return evidence across copied sources is one child run, not several.
            if identity in seen_return_identities:
                continue
            seen_return_identities.add(identity)
            if summary.status == "succeeded":
                child_returns_ok += 1
                child_completed += 1
            elif summary.status == "failed":
                child_returns_error += 1
                child_failed += 1
                reason = str(summary.reason or "").strip() or _NO_CHILD_REASON
                child_failure_reasons[reason] += 1
            elif summary.status == "skipped":
                child_returns_blocker += 1
                child_skipped += 1

        # If there was an accepted dispatch but no explicit return evidence, treat the child as still active.
        if evidence.kind == "worker" and not evidence.return_events:
            child_active += 1

    # Terminal states are mutually exclusive by construction: each stable child identity lands in
    # exactly one bucket above. A worker session without its own return evidence is only still active
    # if accepted-dispatch evidence leaves room for it, so a terminal child is never also counted active.
    terminal_children = child_completed + child_failed + child_skipped
    worker_sessions = {evidence.session_id for evidence in session_evidence if evidence.kind == "worker"}
    active_gap = max(max(accepted_jobs, len(worker_sessions)) - terminal_children, 0)
    child_active = min(len(worker_sessions), active_gap)
    child_inferred_active = active_gap

    if parent_waited is None:
        parent_waited = True if any(saw_dispatch_evidence and evidence.kind == "main" and evidence.waiting_signals for evidence in session_evidence) else None
    if parent_integrated is None:
        parent_integrated = True if any(evidence.kind == "main" and evidence.integration_signals for evidence in session_evidence) else None

    dispatch_reasons_dict = dict(dispatch_reasons) if dispatch_reasons else None
    if not dispatch_reasons_dict and dispatch_rejected:
        dispatch_reasons_dict = {"dispatch was not accepted": dispatch_rejected}
    child_failure_reasons_dict = dict(child_failure_reasons) if child_failure_reasons else (None if child_failed == 0 and child_timed_out == 0 else {_NO_CHILD_REASON: child_failed + child_timed_out})

    if dispatch_attempts or dispatch_accepted or dispatch_rejected or duplicate_same_slice_dispatches or role_requested or role_started or role_returned or child_completed or child_failed or child_skipped or child_timed_out or child_reconciled or child_active or child_inferred_active or parent_waited is not None or parent_integrated is not None or parent_finalized_before_children is not None:
        metrics["dispatch_attempts"] = dispatch_attempts
        metrics["dispatch_accepted"] = dispatch_accepted
        metrics["dispatch_rejected"] = dispatch_rejected
        metrics["dispatch_rejection_reasons"] = dispatch_reasons_dict or {}
        metrics["roles_requested"] = role_requested
        metrics["roles_started"] = role_started if role_started else []
        metrics["roles_returned"] = role_returned
        metrics["duplicate_same_slice_dispatches"] = duplicate_same_slice_dispatches
        metrics["same_slice_dispatches"] = duplicate_same_slice_dispatches
        metrics["child_returns"] = {"ok": child_returns_ok, "error": child_returns_error, "blocker": child_returns_blocker}
        metrics["child_failure_reasons"] = child_failure_reasons_dict
        metrics["child_sessions"] = {
            "completed": child_completed,
            "failed": child_failed,
            "skipped": child_skipped,
            "timed_out": child_timed_out,
            "reconciled": child_reconciled,
            "active": child_active,
            "inferred_active": child_inferred_active,
        }
        metrics["parent"] = {
            "waited": parent_waited,
            "integrated": parent_integrated,
            "finalized_before_children": parent_finalized_before_children,
        }
        metrics["dispatch"] = {
            "attempts": dispatch_attempts,
            "accepted": dispatch_accepted,
            "rejected": dispatch_rejected,
            "rejection_reasons": dispatch_reasons_dict or {},
        }
        metrics["roles"] = {
            "requested": role_requested,
            "started": role_started if role_started else ([] if dispatch_accepted else None),
            "returned": role_returned,
        }
        metrics["children"] = {
            "returns": metrics["child_returns"],
            "sessions": metrics["child_sessions"],
            "failure_reasons": child_failure_reasons_dict,
        }
    else:
        return metrics

    if orchestra_mode is False and (saw_dispatch_evidence or saw_child_evidence or saw_return_evidence):
        metrics["tool_activity"] = {
            "detected": True,
            "reason": "dispatch/child activity observed while orchestration was disabled",
            "dispatch_attempts": dispatch_attempts,
            "dispatch_accepted": dispatch_accepted,
            "dispatch_rejected": dispatch_rejected,
            "roles_requested": role_requested,
            "roles_started": role_started,
            "roles_returned": role_returned,
            "child_sessions": metrics["child_sessions"],
            "inferred_active": child_inferred_active,
        }

    # Normalize nested aliases when values are absent.
    metrics["dispatch"]["rejection_reasons"] = metrics["dispatch_rejection_reasons"]
    metrics["roles"]["requested"] = metrics["roles_requested"]
    metrics["roles"]["started"] = metrics["roles_started"]
    metrics["roles"]["returned"] = metrics["roles_returned"]
    metrics["children"]["returns"] = metrics["child_returns"]
    metrics["children"]["sessions"] = metrics["child_sessions"]
    return metrics


__all__ = ["extract_orchestra_metrics"]
