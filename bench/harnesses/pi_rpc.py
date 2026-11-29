"""Pi RPC harness with JSONL event framing and lifecycle classification."""

from __future__ import annotations

import ast
import json
import os
import re
import select
import sqlite3
import subprocess

import yaml
import sys
import time
from collections import deque
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Protocol, Sequence, runtime_checkable

from bench.harnesses.base import BaseHarness, HarnessRequest, LifecycleEvent
from bench.harnesses.process import build_process_env
from bench.completion import completion_declared_in_text
from bench.workspace import workspace_dir
from bench.result import HarnessResult


class JsonlEventFramer:
    def __init__(self) -> None:
        self._buffer = ""

    def feed(self, chunk: str, *, eof: bool = False) -> list[dict[str, Any]]:
        self._buffer += chunk
        events: list[dict[str, Any]] = []
        while "\n" in self._buffer:
            line, self._buffer = self._buffer.split("\n", 1)
            event = self._parse_line(line)
            if event is not None:
                events.append(event)
        if eof and self._buffer:
            event = self._parse_line(self._buffer)
            self._buffer = ""
            if event is not None:
                events.append(event)
        return events

    def _parse_line(self, line: str) -> dict[str, Any] | None:
        line = line.rstrip("\r")
        if not line.strip():
            return None
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            return {"type": "raw", "line": line}
        if not isinstance(event, dict):
            return {"type": "raw", "value": event}
        if "type" not in event:
            event["type"] = "raw"
        return event


def _message_text(message: dict[str, Any]) -> str:
    content = message.get("content")
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    parts: list[str] = []
    for item in content:
        if not isinstance(item, dict):
            continue
        if str(item.get("type") or "") != "text":
            continue
        text = str(item.get("text") or "")
        if text:
            parts.append(text)
    return "\n".join(parts)


def _assistant_message_from_event(event: dict[str, Any]) -> dict[str, Any]:
    message = event.get("message")
    if isinstance(message, dict):
        return message
    if isinstance(message, str) and message.startswith("{"):
        try:
            parsed = ast.literal_eval(message)
        except (ValueError, SyntaxError):
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _event_message_payload(event: dict[str, Any]) -> dict[str, Any]:
    message = event.get("message")
    if isinstance(message, dict):
        return message
    if isinstance(message, str) and message.startswith("{"):
        try:
            parsed = ast.literal_eval(message)
        except (ValueError, SyntaxError):
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _event_runtime_error(events: Sequence[dict[str, Any]]) -> str:
    terminal_types = {"message_end", "turn_end", "agent_end"}
    for event in reversed(events):
        if str(event.get("type") or "") not in terminal_types:
            continue
        payload = _event_message_payload(event)
        if not payload:
            payload = event
        stop_reason = str(payload.get("stopReason") or "")
        error_message = str(payload.get("errorMessage") or "")
        if not stop_reason and not error_message:
            # agent_end may wrap the actual terminal assistant message.
            messages = event.get("messages")
            if isinstance(messages, list):
                payload = next((message for message in reversed(messages)
                                if isinstance(message, dict) and message.get("role") == "assistant"), {})
                stop_reason = str(payload.get("stopReason") or "")
                error_message = str(payload.get("errorMessage") or "")
        if payload.get("role") not in (None, "assistant") or (not stop_reason and not error_message):
            continue
        if stop_reason == "length":
            return "model output limit reached (stopReason=length)"
        if stop_reason == "error" or error_message:
            return error_message or "Pi runtime error"
        return ""
    return ""


def _assistant_text_from_events(events: Sequence[dict[str, Any]]) -> str:
    final_text = ""
    streamed: list[str] = []
    for event in events:
        event_type = str(event.get("type") or "")
        if event_type in {"message", "message_end"}:
            message = _assistant_message_from_event(event)
            if not message:
                continue
            if str(message.get("role") or "").lower() != "assistant":
                continue
            text = _message_text(message)
            if text:
                final_text = text
        elif event_type == "message_update":
            update = event.get("assistantMessageEvent")
            if not isinstance(update, dict):
                continue
            update_type = str(update.get("type") or "")
            if update_type == "text_delta":
                delta = str(update.get("delta") or "")
                if delta:
                    streamed.append(delta)
    if final_text:
        return final_text
    return "".join(streamed)


def _text_is_doneish(text: str) -> bool:
    """Standalone sentinel line in visible prose; see bench.completion."""
    return completion_declared_in_text(text)


def _parent_doneish_seen(events: Sequence[dict[str, Any]]) -> bool:
    start = max((index + 1 for index, event in enumerate(events)
                 if event.get("type") == "tool_execution_end"
                 and event.get("toolName") == "orch_dispatch" and not event.get("isError")), default=0)
    return _text_is_doneish(_assistant_text_from_events(events[start:]))


def _orchestra_dispatch_seen(events: Sequence[dict[str, Any]]) -> bool:
    return any(event.get("type") == "tool_execution_end" and event.get("toolName") == "orch_dispatch" and not event.get("isError") for event in events)


def _accepted_dispatch_count(events: Sequence[dict[str, Any]]) -> int:
    return sum(1 for event in events if event.get("type") == "tool_execution_end" and event.get("toolName") == "orch_dispatch" and not event.get("isError"))


def _current_epoch_consolidated_report_seen(events: Sequence[dict[str, Any]]) -> bool:
    report_seen = False
    for event in events:
        if event.get("type") == "tool_execution_end" and event.get("toolName") == "orch_dispatch" and not event.get("isError"):
            report_seen = False
        if _is_consolidated_return(event):
            report_seen = True
    return report_seen


# Fallback completion contract: Orchestra injects this consolidated parent
# user prompt listing all returned children/auto-verifiers, then starts a new
# parent turn. Without CLI status it is the evidence that descendants are
# terminal and the session report has been delivered.
_CONSOLIDATED_RETURN_PATTERN = re.compile(r"\[orchestra:\s*\d+\s+subagents?\s+returned\]", re.IGNORECASE)


def _is_consolidated_return(event: dict[str, Any]) -> bool:
    message = _event_message_payload(event)
    if message.get("role") == "user":
        if _message_text(message).startswith(("Orchestra return (", "Orchestra report (")):
            return True
    return any(_CONSOLIDATED_RETURN_PATTERN.search(text) for text in _event_text_fragments(event))

_DIRECT_RETURN_PHRASES = (
    "completed subagent",
    "subagent completed",
    "orchestra returned",
    "returned done",
)

_VERBOSE_PREVIEW_LINES = 8
_VERBOSE_PREVIEW_CHARS = 1200


def _preview_text(value: Any) -> tuple[str, bool]:
    if value is None:
        return "", False
    if isinstance(value, str):
        text = value.strip()
    elif isinstance(value, dict):
        text = ""
        for key in ("command", "goal", "path", "text"):
            item = value.get(key)
            if isinstance(item, str) and item.strip():
                text = item.strip()
                break
        if not text:
            text = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str).strip()
    else:
        text = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str).strip()
    if not text:
        return "", False
    truncated = len(text) > _VERBOSE_PREVIEW_CHARS
    text = text[:_VERBOSE_PREVIEW_CHARS]
    lines = text.splitlines()
    if len(lines) > _VERBOSE_PREVIEW_LINES:
        truncated = True
        lines = lines[:_VERBOSE_PREVIEW_LINES]
    return "\n".join(lines), truncated


def _tool_result_preview(result: Any) -> tuple[str, bool]:
    if isinstance(result, dict):
        content = result.get("content")
        if isinstance(content, list):
            parts = [item.get("text") for item in content if isinstance(item, dict) and isinstance(item.get("text"), str)]
            if parts:
                return _preview_text("\n".join(parts))
    return _preview_text(result)


def _event_text_fragments(event: dict[str, Any]) -> list[str]:
    fragments: list[str] = []
    message = event.get("message")
    if isinstance(message, str) and message.strip():
        fragments.append(message)
    elif isinstance(message, dict):
        text = _message_text(message)
        if text:
            fragments.append(text)
    line = event.get("line")
    if isinstance(line, str) and line.strip():
        fragments.append(line)
    text = event.get("text")
    if isinstance(text, str) and text.strip():
        fragments.append(text)
    raw_text = event.get("raw_text")
    if isinstance(raw_text, str) and raw_text.strip():
        fragments.append(raw_text)
    result = event.get("result")
    if isinstance(result, dict):
        content = result.get("content")
        if isinstance(content, list):
            for item in content:
                if not isinstance(item, dict):
                    continue
                item_text = item.get("text")
                if isinstance(item_text, str) and item_text.strip():
                    fragments.append(item_text)
    assistant_message = _assistant_message_from_event(event)
    if assistant_message:
        assistant_text = _message_text(assistant_message)
        if assistant_text:
            fragments.append(assistant_text)
    return fragments


def _consolidated_report_delivered(snapshot: dict[str, Any] | None, children_cleared: bool) -> bool:
    """Whether the consolidated session report has been delivered to the parent."""
    if not isinstance(snapshot, dict):
        return False
    # Fallback completion contract: the consolidated "[orchestra: N subagents
    # returned]" prompt was observed in the event stream.
    if str(snapshot.get("raw_text") or "").endswith("fallback_contract"):
        return True
    # Authoritative status reporting a delivered session report for cleared children.
    return children_cleared and snapshot.get("session_report_delivered") is True



@runtime_checkable
class _JsonlProcess(Protocol):
    stdin: Any

    def read_chunk(self, timeout: float | None = None) -> str | None: ...

    def read_stderr_chunk(self, timeout: float | None = None) -> str | None: ...

    def poll(self) -> int | None: ...

    def wait(self, timeout: float | None = None) -> int: ...

    def kill(self) -> None: ...


@dataclass
class _SubprocessJsonlProcess:
    command: Sequence[str]
    cwd: str | Path | None = None
    env: Mapping[str, str] | None = None
    stderr_to_stdout: bool = False
    _proc: subprocess.Popen[bytes] | None = field(default=None, init=False, repr=False)
    _stderr_buffer: deque[str] = field(default_factory=deque, init=False, repr=False)

    def __post_init__(self) -> None:
        stderr = subprocess.STDOUT if self.stderr_to_stdout else subprocess.PIPE
        self._proc = subprocess.Popen(
            list(self.command),
            cwd=None if self.cwd is None else str(self.cwd),
            env=None if self.env is None else dict(self.env),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=stderr,
        )

    @property
    def stdin(self) -> Any:
        if self._proc is None:
            return None
        return self._proc.stdin

    def read_chunk(self, timeout: float | None = None) -> str | None:
        proc = self._proc
        if proc is None or proc.stdout is None:
            return None
        stdout_fd = proc.stdout.fileno()
        stderr = proc.stderr
        stderr_fd = None if stderr is None else stderr.fileno()
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            fds = [stdout_fd]
            if stderr_fd is not None:
                fds.append(stderr_fd)
            wait = None if deadline is None else max(0.0, deadline - time.monotonic())
            try:
                ready, _, _ = select.select(fds, [], [], wait)
            except OSError:
                return None
            if not ready:
                return ""
            if stderr_fd is not None and stderr_fd in ready:
                chunk = os.read(stderr_fd, 65536)
                if chunk:
                    self._stderr_buffer.append(chunk.decode("utf-8", "replace"))
                else:
                    stderr_fd = None
            if stdout_fd in ready:
                chunk = os.read(stdout_fd, 65536)
                if not chunk:
                    return None
                return chunk.decode("utf-8", "replace")

    def read_stderr_chunk(self, timeout: float | None = None) -> str | None:
        if self._stderr_buffer:
            return self._stderr_buffer.popleft()
        proc = self._proc
        if proc is None or proc.stderr is None:
            return None
        fd = proc.stderr.fileno()
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            wait = None if deadline is None else max(0.0, deadline - time.monotonic())
            try:
                ready, _, _ = select.select([fd], [], [], wait)
            except OSError:
                return None
            if not ready:
                return ""
            chunk = os.read(fd, 65536)
            if not chunk:
                return None
            return chunk.decode("utf-8", "replace")

    def poll(self) -> int | None:
        if self._proc is None:
            return None
        return self._proc.poll()

    def wait(self, timeout: float | None = None) -> int:
        if self._proc is None:
            return 0
        return self._proc.wait(timeout=timeout)

    def kill(self) -> None:
        if self._proc is not None:
            self._proc.kill()


@dataclass
class PiRpcHarness(BaseHarness):
    command: Sequence[str]
    process_factory: Callable[..., _JsonlProcess] = _SubprocessJsonlProcess
    cwd: str | Path | None = None
    env: Mapping[str, str] | None = None
    events: list[dict[str, Any]] = field(default_factory=list, init=False)
    _process: _JsonlProcess | None = field(default=None, init=False, repr=False)
    _request: HarnessRequest | None = field(default=None, init=False, repr=False)
    _framer: JsonlEventFramer = field(default_factory=JsonlEventFramer, init=False, repr=False)
    _pending_events: deque[dict[str, Any]] = field(default_factory=deque, init=False, repr=False)
    _state: dict[str, Any] = field(default_factory=dict, init=False, repr=False)
    _last_settle_status: str = field(default="not_started", init=False, repr=False)
    _task_deadline: float | None = field(default=None, init=False, repr=False)
    _verbose_at_line_start: bool = field(default=True, init=False, repr=False)

    @property
    def running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    @property
    def agent_settled_seen(self) -> bool:
        return any(event.get("type") == "agent_settled" for event in self.events)

    @property
    def state(self) -> dict[str, Any]:
        return dict(self._state)

    @property
    def session_id(self) -> str:
        return str(self._state.get("sessionId") or self._state.get("session_id") or "")

    def _orchestra_config_dir(self) -> Path | None:
        if self._request is None:
            return None
        env = build_process_env(configured_env=self.env, request_env=self._request.env)
        configured = env.get("ORCHESTRA_CONFIG") or env.get("PI_ORCHESTRA_RUNTIME_DIR")
        return Path(configured) if configured else Path(
            f"/workspace/.pi/home/{self._request.run_paths.run_id}/.pi/agent/orchestra"
        )

    def _status_from_orchestra_state(self, session_id: str) -> dict[str, Any] | None:
        config_dir = self._orchestra_config_dir()
        if config_dir is None or not session_id:
            return None
        try:
            config = yaml.safe_load((config_dir / "config.yaml").read_text(encoding="utf-8"))
            state_dir = Path(config["state_dir"]).expanduser()
            if not state_dir.is_absolute():
                state_dir = config_dir / state_dir
            database = (state_dir / "queue.db").resolve()
            session = session_id if session_id.startswith("pi:") else f"pi:{session_id}"
            with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True, timeout=0.1)) as connection:
                total, active_count = connection.execute(
                    "SELECT COUNT(*), COALESCE(SUM(status IN ('pending', 'running')), 0) "
                    "FROM jobs WHERE parent_session = ?", (session,),
                ).fetchone()
        except (OSError, sqlite3.Error, yaml.YAMLError, TypeError, KeyError, ValueError):
            return None
        # A queue without this session's jobs cannot certify an accepted dispatch.
        if total == 0 and _orchestra_dispatch_seen(self.events):
            return None
        return {
            "state": "settled" if active_count == 0 else "running",
            "parsed": True,
            "active_runs": active_count,
            "descendants_terminal": active_count == 0,
            "session_report_available": False,
            "session_report_delivered": False,
            "source": "orchestra_queue",
            "raw_text": f"queue session_jobs={total} active_jobs={active_count}",
        }

    def _orchestra_status_snapshot(self) -> dict[str, Any] | None:
        dispatch_generation = _accepted_dispatch_count(self.events)
        # Queue state is authoritative for pending/running children, including auto-verifiers.
        snapshot = self._status_from_orchestra_state(self.session_id)
        if snapshot is not None:
            snapshot["dispatch_generation"] = dispatch_generation
            if _current_epoch_consolidated_report_seen(self.events):
                snapshot["session_report_available"] = True
                snapshot["session_report_delivered"] = True
                snapshot["event_stream_consolidated_report_delivered"] = True
            return snapshot
        for event in reversed(self.events):
            if event.get("type") != "tool_execution_end" or event.get("toolName") != "orch_status":
                continue
            result = event.get("result")
            if not isinstance(result, dict):
                continue
            content = result.get("content")
            if not isinstance(content, list):
                continue
            for item in content:
                if not isinstance(item, dict):
                    continue
                text = item.get("text")
                if not isinstance(text, str) or not text.strip():
                    continue
                try:
                    payload = json.loads(text)
                except json.JSONDecodeError:
                    return {"raw_text": text, "dispatch_generation": dispatch_generation}
                active_runs = payload.get("active_runs")
                active_count = active_runs.get("count") if isinstance(active_runs, dict) else active_runs
                descendants_terminal = payload.get("descendants_terminal")
                if active_count == 0 or descendants_terminal is True:
                    state = "settled"
                else:
                    state = "running"
                return {
                    "state": state,
                    "parsed": True,
                    "active_runs": active_count,
                    "descendants_terminal": descendants_terminal,
                    "session_report_available": payload.get("session_report_available"),
                    "session_report_delivered": payload.get("session_report_delivered"),
                    "dispatch_generation": dispatch_generation,
                    "raw_text": text,
                }
        dispatches = 0
        direct_returns = 0
        dispatches_after_consolidated = 0
        direct_returns_after_consolidated = 0
        consolidated_return_seen = False
        for event in self.events:
            if event.get("type") == "tool_execution_end" and event.get("toolName") == "orch_dispatch" and not event.get("isError"):
                dispatches += 1
                if consolidated_return_seen:
                    dispatches_after_consolidated += 1
            fragments = _event_text_fragments(event)
            if _is_consolidated_return(event):
                consolidated_return_seen = True
                dispatches_after_consolidated = 0
                direct_returns_after_consolidated = 0
                continue
            direct_return_count = sum(1 for phrase in _DIRECT_RETURN_PHRASES if any(phrase in text.lower() for text in fragments))
            direct_returns += direct_return_count
            if consolidated_return_seen:
                direct_returns_after_consolidated += direct_return_count
        if not dispatches:
            return None
        # The consolidated parent prompt is the fallback completion contract,
        # but only for the current dispatch epoch. A later successful dispatch
        # makes older consolidated-report evidence stale until another report arrives.
        if consolidated_return_seen and dispatches_after_consolidated == 0:
            return {
                "state": "settled",
                "parsed": False,
                "active_runs": 0,
                "descendants_terminal": True,
                "session_report_available": True,
                "session_report_delivered": True,
                "dispatch_generation": dispatch_generation,
                "post_report_dispatches": 0,
                "raw_text": f"dispatches={dispatches} direct_returns={direct_returns} consolidated_return=1 fallback_contract",
            }
        # A dispatched run never settles from direct-return inference alone:
        # without authoritative status or a current consolidated report we fail closed.
        return {
            "state": "status_unavailable",
            "parsed": False,
            "active_runs": None,
            "descendants_terminal": False,
            "session_report_available": direct_returns > 0 or consolidated_return_seen,
            "session_report_delivered": False,
            "dispatch_generation": dispatch_generation,
            "post_report_dispatches": dispatches_after_consolidated,
            "raw_text": (
                f"dispatches={dispatches} direct_returns={direct_returns} "
                f"consolidated_return={1 if consolidated_return_seen else 0} "
                f"post_report_dispatches={dispatches_after_consolidated} authoritative_status_unavailable"
            ),
        }

    def status_provider(self, session_id: str) -> dict[str, Any]:
        snapshot = self._orchestra_status_snapshot()
        if snapshot is not None:
            return snapshot
        state = dict(self._state)
        if session_id and not state.get("sessionId"):
            state["sessionId"] = session_id
        return state

    @property
    def last_settle_status(self) -> str:
        return self._last_settle_status

    def _parent_done_grace_seconds(self) -> float:
        configured = os.environ.get("BENCH_PARENT_DONE_GRACE_SECONDS", "10")
        try:
            return max(0.0, float(configured))
        except ValueError:
            return 10.0

    def _orchestra_default_timeout_seconds(self) -> float | None:
        request = self._request
        if request is None:
            return None
        config_dir = self._orchestra_config_dir()
        if config_dir is None:
            return None
        config_path = config_dir / "config.yaml"
        if not config_path.is_file():
            return None
        match = re.search(r"^default_timeout:\s*(\d+)\s*$", config_path.read_text(encoding="utf-8"), re.MULTILINE)
        if match is None:
            return None
        return float(match.group(1))

    def _orchestra_wait_floor_seconds(self) -> float:
        # Bench must outwait Orchestra workers plus report-watcher/final-turn slack.
        default_timeout = self._orchestra_default_timeout_seconds()
        if default_timeout is None and self._request is not None:
            default_timeout = self._request.timeout_seconds
        if default_timeout is None:
            default_timeout = 0.0
        return default_timeout + 120.0

    def _parent_finalize_window_seconds(self) -> float:
        # Separate budget for the parent's final model turn after the consolidated
        # session report is delivered; sized to permit a normal final turn.
        floor = self._orchestra_wait_floor_seconds()
        configured = os.environ.get("BENCH_PARENT_FINALIZE_WINDOW_SECONDS")
        if configured is None:
            return floor
        try:
            return max(0.0, float(configured))
        except ValueError:
            return floor

    def _orchestra_quiet_seconds(self) -> float:
        # Settle observation window after apparent completion. This catches late
        # post-return dispatches without counting the quiet wait as model work.
        configured = os.environ.get("BENCH_ORCHESTRA_QUIET_SECONDS", "45")
        try:
            return max(0.0, float(configured))
        except ValueError:
            return 45.0

    def _remaining_timeout(self, deadline: float | None) -> float | None:
        if deadline is None:
            return None
        return max(0.0, deadline - time.monotonic())

    def _children_cleared(self, snapshot: dict[str, Any] | None) -> bool:
        if snapshot is None:
            return True
        active_runs = snapshot.get("active_runs")
        if isinstance(active_runs, (int, float)):
            active_clear = active_runs == 0
        else:
            active_clear = snapshot.get("state") == "settled" or snapshot.get("descendants_terminal") is True
        if not active_clear:
            return False
        if snapshot.get("source") == "orchestra_queue" and _orchestra_dispatch_seen(self.events):
            return snapshot.get("session_report_delivered") is True
        # A dispatched run only clears when descendants are terminal or the
        # session report has been delivered per the available contract.
        if snapshot.get("descendants_terminal") is True:
            return True
        return snapshot.get("session_report_delivered") is True

    def start(self, request: HarnessRequest) -> None:
        if self._process is not None:
            raise RuntimeError("Pi RPC harness already started")
        self._request = request
        self.events.clear()
        self._pending_events.clear()
        self._state.clear()
        self._framer = JsonlEventFramer()
        self._last_settle_status = "running"
        self._verbose_at_line_start = True
        request.artifacts.events_path.parent.mkdir(parents=True, exist_ok=True)
        request.artifacts.summary_path.parent.mkdir(parents=True, exist_ok=True)
        request.artifacts.transcript_path.parent.mkdir(parents=True, exist_ok=True)
        request.artifacts.log_path.parent.mkdir(parents=True, exist_ok=True)
        request.artifacts.events_path.write_text("", encoding="utf-8")
        request.artifacts.transcript_path.write_text("", encoding="utf-8")
        request.artifacts.log_path.write_text("", encoding="utf-8")
        env = build_process_env(configured_env=self.env, request_env=request.env)
        self._process = self.process_factory(command=list(self.command), cwd=workspace_dir(request.run_paths), env=env)

    def _require_started(self) -> tuple[HarnessRequest, _JsonlProcess]:
        if self._request is None or self._process is None:
            raise RuntimeError("Pi RPC harness not started")
        return self._request, self._process

    def _normalize_event(self, event: dict[str, Any]) -> dict[str, Any]:
        if event.get("type") == "raw":
            return event
        if "command" in event or "success" in event:
            return event
        if set(event).issubset({"type", "message", "data", "timestamp"}):
            return LifecycleEvent.from_value(event).to_dict()
        return event

    def _record_event(self, event: dict[str, Any]) -> dict[str, Any]:
        normalized = self._normalize_event(event)
        self.events.append(normalized)
        request = self._request
        if request is not None:
            request.artifacts.events_path.parent.mkdir(parents=True, exist_ok=True)
            with request.artifacts.events_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(normalized, sort_keys=True) + "\n")
            if request.metadata.get("stream_output"):
                self._emit_verbose_event(normalized)
        if normalized.get("type") == "response" and normalized.get("command") == "get_state":
            self._state = dict(normalized.get("data") or {})
        return normalized

    def _emit_verbose_line(self, line: str) -> None:
        if not self._verbose_at_line_start:
            sys.stdout.write("\n")
        sys.stdout.write(line.rstrip() + "\n")
        sys.stdout.flush()
        self._verbose_at_line_start = True

    def _emit_verbose_delta(self, text: str) -> None:
        if not text:
            return
        sys.stdout.write(text)
        sys.stdout.flush()
        self._verbose_at_line_start = text.endswith("\n")

    def _emit_verbose_event(self, event: dict[str, Any]) -> None:
        event_type = str(event.get("type") or "")
        if event_type == "message_update":
            update = event.get("assistantMessageEvent")
            if not isinstance(update, dict):
                return
            update_type = str(update.get("type") or "")
            if update_type in {"text_delta", "thinking_delta"}:
                self._emit_verbose_delta(str(update.get("delta") or ""))
            elif update_type == "toolcall_start":
                self._emit_verbose_line(f"[bench:pi] tool start: {update.get('toolName') or 'unknown'}")
            elif update_type == "toolcall_end":
                tool = update.get("toolCall")
                name = tool.get("name") if isinstance(tool, dict) else "unknown"
                self._emit_verbose_line(f"[bench:pi] tool ready: {name}")
                preview, truncated = _preview_text(tool.get("arguments") if isinstance(tool, dict) else None)
                if preview:
                    self._emit_verbose_line(preview)
                    if truncated:
                        self._emit_verbose_line("[bench:pi] ... tool input truncated ...")
            return
        if event_type == "tool_execution_start":
            self._emit_verbose_line(f"[bench:pi] tool exec: {event.get('toolName') or 'unknown'}")
            preview, truncated = _preview_text(event.get("args"))
            if preview:
                self._emit_verbose_line(preview)
                if truncated:
                    self._emit_verbose_line("[bench:pi] ... tool input truncated ...")
        elif event_type == "tool_execution_end":
            marker = "error" if event.get("isError") else "ok"
            self._emit_verbose_line(f"[bench:pi] tool done: {event.get('toolName') or 'unknown'} ({marker})")
            preview, truncated = _tool_result_preview(event.get("result"))
            if preview:
                self._emit_verbose_line(preview)
                if truncated:
                    self._emit_verbose_line("[bench:pi] ... tool output truncated ...")
        elif event_type in {"agent_start", "agent_settled", "agent_end", "turn_start", "turn_end"}:
            self._emit_verbose_line(f"[bench:pi] {event_type}")

    def _record_stderr(self, text: str) -> None:
        request = self._request
        if request is None or text == "":
            return
        request.artifacts.log_path.parent.mkdir(parents=True, exist_ok=True)
        with request.artifacts.log_path.open("a", encoding="utf-8") as handle:
            handle.write(text)
            if text and not text.endswith("\n"):
                handle.write("\n")

    def _drain_stderr(self, timeout: float | None = 0.0) -> None:
        _, process = self._require_started()
        while True:
            chunk = process.read_stderr_chunk(timeout)
            if chunk in (None, ""):
                break
            self._record_stderr(chunk)

    def _next_event(self, timeout: float | None = None) -> dict[str, Any] | None:
        _, process = self._require_started()
        if self._pending_events:
            event = self._pending_events.popleft()
            self._drain_stderr()
            return self._record_event(event)
        chunk = process.read_chunk(timeout)
        self._drain_stderr()
        if chunk == "":
            return None
        if chunk is None:
            parsed = self._framer.feed("", eof=True)
        else:
            parsed = self._framer.feed(chunk)
        if not parsed:
            return None
        self._pending_events.extend(parsed)
        event = self._pending_events.popleft()
        return self._record_event(event)

    def read_event(self, timeout: float | None = 1.0) -> dict[str, Any] | None:
        return self._next_event(timeout)

    def send(self, command: dict[str, Any]) -> None:
        request, process = self._require_started()
        stdin = process.stdin
        if stdin is None:
            raise RuntimeError("Pi RPC process does not have stdin")
        payload = json.dumps(command, sort_keys=True).encode("utf-8") + b"\n"
        stdin.write(payload)
        stdin.flush()
        if hasattr(process, "sent_commands"):
            process.sent_commands.append(dict(command))  # type: ignore[attr-defined]
        if hasattr(process, "on_send"):
            process.on_send(dict(command))  # type: ignore[attr-defined]
        request.artifacts.transcript_path.parent.mkdir(parents=True, exist_ok=True)
        with request.artifacts.transcript_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(command, sort_keys=True) + "\n")

    def send_prompt(self, prompt: str) -> None:
        request, _ = self._require_started()
        if request.metadata.get("stream_output"):
            self._emit_verbose_line("[bench:pi] prompt >>>")
            for line in str(prompt).splitlines() or [""]:
                self._emit_verbose_line(line)
            self._emit_verbose_line("[bench:pi] <<< prompt")
        self.send({"type": "prompt", "message": prompt})

    def query_state(self, timeout: float | None = None) -> dict[str, Any]:
        self.send({"type": "get_state"})
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            remaining = None if deadline is None else max(0.0, deadline - time.monotonic())
            if remaining == 0:
                return dict(self._state)
            event = self._next_event(timeout=remaining if deadline is not None else timeout)
            if event is None:
                if not self.running:
                    return dict(self._state)
                continue
            if event.get("type") == "response" and event.get("command") == "get_state":
                return dict(self._state)

    def wait_for_settled(self, timeout: float | None = None, *, start_index: int = 0) -> bool:
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            if any(event.get("type") == "agent_settled" for event in self.events[start_index:]):
                self._last_settle_status = "settled"
                return True
            remaining = None if deadline is None else max(0.0, deadline - time.monotonic())
            if remaining == 0:
                self._last_settle_status = "timeout"
                return False
            event = self._next_event(timeout=remaining if deadline is not None else timeout)
            if event is None:
                process = self._process
                if process is not None and process.poll() is not None:
                    self._drain_remaining_output()
                    if any(event.get("type") == "agent_settled" for event in self.events[start_index:]):
                        self._last_settle_status = "settled"
                        return True
                    self._last_settle_status = "missing_settled"
                    return False
                continue
            if event.get("type") == "agent_settled":
                self._last_settle_status = "settled"
                return True

    def _drain_remaining_output(self) -> None:
        while True:
            event = self._next_event(timeout=0.0)
            if event is None:
                self._drain_stderr()
                break

    def _child_wait_seconds(self, timeout: float | None) -> float:
        floor = self._orchestra_wait_floor_seconds()
        configured = os.environ.get("BENCH_AUTO_CHILD_WAIT_SECONDS")
        if configured is None:
            child_wait = floor
        else:
            try:
                child_wait = max(0.0, float(configured))
            except ValueError:
                child_wait = floor
        grace_seconds = self._parent_done_grace_seconds()
        if timeout is not None:
            child_wait = min(child_wait, max(0.0, float(timeout)))
        return max(child_wait, grace_seconds)

    def _emit_waiting_for_children(self, snapshot: dict[str, Any] | None) -> None:
        request = self._request
        if request is None:
            return
        active = "unknown"
        if isinstance(snapshot, dict) and snapshot.get("active_runs") is not None:
            active = str(snapshot.get("active_runs"))
        print(f"[{time.strftime('%H:%M')}] waiting for children: active={active}", flush=True)

    def wait_for_orchestra_children(self, timeout: float | None = None) -> bool:
        grace_seconds = self._parent_done_grace_seconds()
        finalize_seconds = self._parent_finalize_window_seconds()
        quiet_seconds = self._orchestra_quiet_seconds()
        # One task deadline covers child work, integration turns and finalization.
        overall_deadline = self._task_deadline
        if overall_deadline is None and timeout is not None:
            overall_deadline = time.monotonic() + max(0.0, timeout)
        deadline = overall_deadline if overall_deadline is not None else time.monotonic() + self._child_wait_seconds(None)
        grace_until = None
        quiet_until = None
        finalize_granted = False
        handled_dispatch_generation = 0
        last_wait_announcement = 0.0
        while True:
            if overall_deadline is not None and self._remaining_timeout(overall_deadline) == 0:
                if self._last_settle_status == "settled":
                    self._last_settle_status = "timeout"
                return False
            if _event_runtime_error(self.events):
                self._last_settle_status = "runtime_error"
                return False
            doneish_seen = _parent_doneish_seen(self.events)
            snapshot = self._orchestra_status_snapshot()
            status_unavailable = isinstance(snapshot, dict) and snapshot.get("state") == "status_unavailable"
            children_cleared = self._children_cleared(snapshot)
            children_active = (snapshot is not None and not children_cleared) or status_unavailable
            if overall_deadline is not None and self._remaining_timeout(overall_deadline) == 0:
                if status_unavailable:
                    self._last_settle_status = "authoritative_status_unavailable"
                elif children_active:
                    self._last_settle_status = "children_active_timeout"
                else:
                    self._last_settle_status = "timeout" if doneish_seen else "parent_not_done"
                return False
            dispatch_generation = 0
            if isinstance(snapshot, dict) and isinstance(snapshot.get("dispatch_generation"), (int, float)):
                dispatch_generation = int(snapshot["dispatch_generation"])
            if dispatch_generation > handled_dispatch_generation:
                # A new accepted dispatch starts a new child-wait epoch; older
                # parent-finalization windows and quiet windows no longer apply.
                handled_dispatch_generation = dispatch_generation
                finalize_granted = False
                quiet_until = None
                if overall_deadline is None:
                    deadline = time.monotonic() + self._child_wait_seconds(None)
            if _consolidated_report_delivered(snapshot, children_cleared) and not finalize_granted:
                # The consolidated session report opens a fresh parent turn; grant it a
                # separate finalization window instead of an exhausted child deadline.
                # Granted once so duplicate report events never re-extend the deadline.
                finalize_granted = True
                if finalize_seconds > 0 and overall_deadline is None:
                    window_end = time.monotonic() + finalize_seconds
                    if deadline is None or window_end > deadline:
                        deadline = window_end
            if not (doneish_seen and children_cleared):
                quiet_until = None
            if doneish_seen:
                if grace_until is None and grace_seconds > 0:
                    grace_until = time.monotonic() + grace_seconds
                if grace_until is not None:
                    remaining_grace = max(0.0, grace_until - time.monotonic())
                    if remaining_grace > 0:
                        remaining = self._remaining_timeout(deadline)
                        if remaining == 0:
                            if status_unavailable:
                                self._last_settle_status = "authoritative_status_unavailable"
                            elif children_active:
                                self._last_settle_status = "children_active_timeout"
                            else:
                                self._last_settle_status = "children_active_after_parent_done"
                            return False
                        wait_time = min(remaining_grace, remaining if remaining is not None else remaining_grace)
                        event = self._next_event(timeout=wait_time)
                        if event is None and self._process is not None and self._process.poll() is not None:
                            self._drain_remaining_output()
                        continue
                    grace_until = None
                if children_cleared:
                    if quiet_seconds <= 0 or (self._process is not None and self._process.poll() is not None):
                        self._last_settle_status = "settled"
                        return True
                    if quiet_until is None:
                        quiet_until = time.monotonic() + quiet_seconds
                    quiet_remaining = max(0.0, quiet_until - time.monotonic())
                    if quiet_remaining == 0:
                        self._last_settle_status = "settled"
                        return True
                    remaining = self._remaining_timeout(deadline)
                    event = self._next_event(timeout=min(5.0, quiet_remaining, remaining) if remaining is not None else min(5.0, quiet_remaining))
                    if event is None:
                        if self._process is not None and self._process.poll() is not None:
                            self._last_settle_status = "settled"
                            return True
                        continue
                    quiet_until = None
                    continue
                self._last_settle_status = "authoritative_status_unavailable" if status_unavailable else "children_active_after_parent_done"
            elif children_active:
                self._last_settle_status = "authoritative_status_unavailable" if status_unavailable else "children_active_after_parent_exit"
                now = time.monotonic()
                if now - last_wait_announcement >= 30.0:
                    self._emit_waiting_for_children(snapshot)
                    last_wait_announcement = now
            else:
                self._last_settle_status = "parent_not_done"

            remaining = self._remaining_timeout(deadline)
            if remaining == 0:
                if status_unavailable:
                    self._last_settle_status = "authoritative_status_unavailable"
                elif children_active:
                    self._last_settle_status = "children_active_timeout"
                return False

            event = self._next_event(timeout=min(5.0, remaining) if remaining is not None else 5.0)
            if event is None:
                if self._process is not None and self._process.poll() is not None:
                    if status_unavailable:
                        self._last_settle_status = "authoritative_status_unavailable"
                    elif children_active:
                        self._last_settle_status = "children_active_timeout"
                    else:
                        self._last_settle_status = "parent_not_done"
                    return False
                continue

            if event.get("type") in {"agent_settled", "agent_end"}:
                doneish_seen = _parent_doneish_seen(self.events)
                if doneish_seen and grace_seconds > 0:
                    grace_until = time.monotonic() + grace_seconds
                continue

    def stop(self, grace_seconds: float = 5.0) -> int | None:
        process = self._process
        if process is None:
            return None
        try:
            if process.poll() is None:
                if process.stdin is not None:
                    process.stdin.close()
                try:
                    process.wait(timeout=grace_seconds)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
        finally:
            self._drain_remaining_output()
            self._drain_stderr()
            self._process = None
        return process.poll()

    def run(self, request: HarnessRequest) -> HarnessResult:
        deadline = None if request.timeout_seconds is None else time.monotonic() + max(0.0, request.timeout_seconds)
        self._task_deadline = deadline
        self.start(request)
        # Orchestra tools are exposed by runtime config; no explicit enable command is sent.
        self.write_transcript(request, f"prompt: {request.prompt}")
        task_start = len(self.events)
        self.send_prompt(request.prompt)
        try:
            self.query_state(timeout=self._remaining_timeout(deadline))
        except Exception:
            pass
        settled = self.wait_for_settled(timeout=self._remaining_timeout(deadline), start_index=task_start)
        if settled and _orchestra_dispatch_seen(self.events[task_start:]):
            settled = self.wait_for_orchestra_children(timeout=self._remaining_timeout(deadline))
        if self._remaining_timeout(deadline) == 0 and self._last_settle_status != "runtime_error":
            settled = False
            self._last_settle_status = "task_deadline_exceeded"
        exit_code = self.stop()
        reported_exit_code = 0 if settled and self._last_settle_status == "settled" and exit_code == -9 else exit_code
        runtime_error = _event_runtime_error(self.events[task_start:])
        if (
            settled
            and reported_exit_code in (None, 0)
            and not _orchestra_dispatch_seen(self.events[task_start:])
            and not _parent_doneish_seen(self.events[task_start:])
        ):
            settled = False
            self._last_settle_status = "missing_parent_done"
        details = {
            "agent_settled_seen": self.agent_settled_seen,
            "command": list(self.command),
            "event_count": len(self.events),
            "exit_code": reported_exit_code,
            "shutdown_exit_code": exit_code,
            "task_timeout_seconds": request.timeout_seconds,
            "last_settle_status": self._last_settle_status,
            "state": dict(self._state),
        }
        if runtime_error:
            details["runtime_error"] = runtime_error
            result = self.build_result(
                status="lifecycle_failed",
                exit_code=reported_exit_code,
                error=f"Pi runtime error: {runtime_error}",
                details=details,
            )
        elif not settled or self._last_settle_status != "settled":
            error_map = {
                "task_deadline_exceeded": "task deadline exceeded before lifecycle completion",
                "timeout": "timeout waiting for agent_settled",
                "missing_settled": "missing agent_settled",
                "missing_parent_done": "parent settled without emitting BENCH_PARENT_DONE",
                "parent_not_done": "parent did not emit BENCH_PARENT_DONE before the completion timeout",
                "children_active_after_parent_done": "children still active after parent done-ish",
                "children_active_after_parent_exit": "children still active after parent exit",
                "children_active_timeout": "children still active after parent wait timeout",
                "authoritative_status_unavailable": "no authoritative orchestra status available after dispatch; refusing to grade",
            }
            error = error_map.get(self._last_settle_status, f"settle gate failed ({self._last_settle_status})")
            result = self.build_result(status="lifecycle_failed", exit_code=reported_exit_code, error=error, details=details)
        elif reported_exit_code not in (None, 0):
            result = self.build_result(
                status="lifecycle_failed",
                exit_code=reported_exit_code,
                error=f"process exited with exit {reported_exit_code}",
                details=details,
            )
        else:
            result = self.build_result(status="ok", exit_code=reported_exit_code, details=details)
        self.write_summary(request, result.details | {"status": result.status, "exit_code": result.exit_code, "error": result.error})
        return result
