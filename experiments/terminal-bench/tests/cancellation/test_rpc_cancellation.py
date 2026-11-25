#!/usr/bin/env python3
"""No-model cancellation test for the experimental Pi RPC entrypoint.

Runs the ACTUAL embedded _ENTRYPOINT (harbor_agents/orchestra_pi_rpc.py) with
its fixed container paths adapted at the test boundary to a sandbox, and a
synthetic "pi --mode rpc" child that emits minimal RPC events and simulates an
in-progress delegation by keeping a grandchild alive.

Scenarios (one deterministic run each; no model, no Harbor, no container):
  A (no_retain): grandchild does NOT hold the driver's stdout pipe.
    Expected: no orphan and prompt driver exit after SIGTERM.
  B (retain): grandchild INHERITS the driver's stdout/stderr pipes
    (pipeline retention). Expected: no orphan and prompt driver exit
    (the process-group kill closes the retained pipe, so shutdown is not
    blocked to the request deadline).

Assertions per scenario:
  - parent driver (entrypoint) finishes boundedly after SIGTERM
  - direct child (fake pi) is killed
  - no orphan: descendant (grandchild) is cleaned, not leaked
  - summary.json and events artifacts present (dispatch event recorded)
  - all test-owned PIDs cleaned up even on failure (finally)

Run:
  cd experiments/terminal-bench
  PYTHONPATH=. .venv/bin/python tests/cancellation/test_rpc_cancellation.py
"""

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

TEST_AREA = Path(__file__).resolve().parent.parent.parent  # experiments/terminal-bench
REPO_ROOT = TEST_AREA.parent.parent
sys.path.insert(0, str(TEST_AREA))

from harbor_agents.orchestra_pi_rpc import _BENCH_MODULES, _ENTRYPOINT  # noqa: E402

FAKE_PI_SOURCE = r'''#!/usr/bin/env python3
"""Synthetic 'pi --mode rpc' child for the cancellation test.

Emits minimal RPC events: responds to get_state, records the prompt, emits an
accepted orch_dispatch tool_execution_end (in-progress delegation), then stays
alive waiting for the (simulated) subagent return. Spawns a grandchild sleeper
that lives far longer than the test; in 'retain' mode the grandchild inherits
the stdout/stderr pipes (pipeline retention).
"""
import json
import os
import subprocess
import sys
import time

MODE = os.environ["FAKE_PI_MODE"]
SANDBOX = os.environ["FAKE_PI_SANDBOX"]


def emit(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def main():
    kwargs = {} if MODE == "retain" else {
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
    }
    child = subprocess.Popen(
        [sys.executable, os.path.join(SANDBOX, "sleeper.py")], **kwargs
    )
    with open(os.path.join(SANDBOX, "pids.json"), "w") as fh:
        json.dump({"fake_pi": os.getpid(), "grandchild": child.pid}, fh)
    ready = os.path.join(SANDBOX, "ready")
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            cmd = json.loads(line)
        except json.JSONDecodeError:
            continue
        ctype = cmd.get("type")
        if ctype == "prompt":
            emit({
                "type": "tool_execution_end",
                "toolName": "orch_dispatch",
                "isError": False,
                "result": {"content": [{
                    "type": "text",
                    "text": "orchestra dispatched: builder test (synthetic)",
                }]},
            })
        elif ctype == "get_state":
            emit({"type": "response", "command": "get_state",
                  "data": {"sessionId": "pi:cancellation-test"}})
            with open(ready, "w") as fh:
                fh.write("ready\n")
    # stdin idle/closed: stay alive like a parent waiting for subagent return
    while True:
        time.sleep(3600)


if __name__ == "__main__":
    main()
'''

SLEEPER_SOURCE = "import time\ntime.sleep(600)\n"


def adapt_entrypoint(source: str, sandbox: Path, fake_pi: Path, bench_dir: Path) -> str:
    """Apply documented test-boundary path adaptations to the real entrypoint.

    Only fixed container paths are rewritten; the signal handler, harness
    construction, run loop, and artifact capture are the actual code.
    The Harbor status-CLI call uses the parameterized workdir (unreachable
    in sandbox: /opt/orchestra-config does not exist there).
    """
    replacements = [
        ('sys.path.insert(0, "/tmp")',
         f'sys.path.insert(0, {str(bench_dir)!r})'),
        ('root = Path("/logs/agent/bench")',
         f'root = Path({str(sandbox / "logs" / "agent" / "bench")!r})'),
        ('summary_dir = Path("/logs/agent/harness")',
         f'summary_dir = Path({str(sandbox / "logs" / "agent" / "harness")!r})'),
        ('orch_dir = Path("/logs/agent/orchestra")',
         f'orch_dir = Path({str(sandbox / "logs" / "agent" / "orchestra")!r})'),
        ('("/opt/orchestra-state", orch_dir / "state")',
         f'("{sandbox / "opt" / "orchestra-state"}", orch_dir / "state")'),
        ('("/opt/orchestra-logs", orch_dir / "logs")',
         f'("{sandbox / "opt" / "orchestra-logs"}", orch_dir / "logs")'),
        ('dest_sessions = Path("/logs/agent/pi/sessions")',
         f'dest_sessions = Path({str(sandbox / "logs" / "agent" / "pi" / "sessions")!r})'),
        ('command=list(self.command),\n            cwd=cwd,',
         f'command=list(self.command),\n            cwd={str(sandbox)!r},'),
    ]
    adapted = source
    for old, new in replacements:
        count = adapted.count(old)
        if count != 1:
            raise AssertionError(f"adaptation target not unique ({count}): {old!r}")
        adapted = adapted.replace(old, new)
    match = re.search(r"    pi_cmd = \[.*?\n    \]", adapted, re.DOTALL)
    if match is None:
        raise AssertionError("pi_cmd block not found in entrypoint")
    adapted = adapted[: match.start()] + f"    pi_cmd = [{str(fake_pi)!r}]" + adapted[match.end():]
    for leftover in ('"/logs/agent/bench"', '"/logs/agent/harness"',
                      '"/opt/pi-agent"', '"/opt/orchestra-state"'):
        if leftover in adapted:
            raise AssertionError(f"container path survived adaptation: {leftover!r}")
    return adapted


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def run_scenario(mode: str, timeout_seconds: float) -> dict:
    sandbox = Path(tempfile.mkdtemp(prefix="orch-cancel-"))
    pids_to_clean: list[int] = []
    proc = None
    out: dict = {"mode": mode, "timeout_seconds": timeout_seconds,
                "sandbox": str(sandbox)}
    try:
        bench_dir = sandbox / "bench"
        for rel in _BENCH_MODULES:
            dst = bench_dir / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPO_ROOT / rel, dst)
        fake_pi = sandbox / "fake_pi.py"
        fake_pi.write_text(FAKE_PI_SOURCE)
        fake_pi.chmod(0o755)
        (sandbox / "sleeper.py").write_text(SLEEPER_SOURCE)
        entry_path = sandbox / "entrypoint_adapted.py"
        entry_path.write_text(adapt_entrypoint(_ENTRYPOINT, sandbox, fake_pi, bench_dir))

        args = json.dumps({
            "prompt": "cancellation test prompt",
            "session_dir": str(sandbox / "sessions"),
            "provider": "harbor-endpoint",
            "model": "LOADED",
            "timeout_seconds": timeout_seconds,
            "env": {"FAKE_PI_MODE": mode, "FAKE_PI_SANDBOX": str(sandbox)},
        })
        driver_log = sandbox / "driver_stdout.txt"
        proc = subprocess.Popen(
            [sys.executable, str(entry_path), args],
            stdout=driver_log.open("wb"),
            stderr=subprocess.STDOUT,
            cwd=str(sandbox),
        )
        pids_to_clean.append(proc.pid)

        ready = sandbox / "ready"
        deadline = time.monotonic() + 30.0
        while time.monotonic() < deadline:
            if ready.exists():
                break
            if proc.poll() is not None:
                raise AssertionError(
                    f"entrypoint exited before ready (rc={proc.returncode})")
            time.sleep(0.1)
        else:
            raise AssertionError("ready marker never appeared")
        time.sleep(0.5)  # let harness reach wait_for_settled

        pids = json.loads((sandbox / "pids.json").read_text())
        pids_to_clean.extend(pids.values())

        t0 = time.monotonic()
        proc.send_signal(signal.SIGTERM)
        exit_delay = None
        hard_deadline = time.monotonic() + timeout_seconds + 30.0
        while time.monotonic() < hard_deadline:
            if proc.poll() is not None:
                exit_delay = time.monotonic() - t0
                break
            time.sleep(0.1)
        if exit_delay is None:
            proc.kill()
            raise AssertionError("parent driver did not finish boundedly after SIGTERM")
        out["exit_delay_seconds"] = round(exit_delay, 2)
        out["driver_exit_code"] = proc.returncode
        out["direct_child_killed"] = not _alive(pids["fake_pi"])
        out["grandchild_leaked"] = _alive(pids["grandchild"])

        summary = sandbox / "logs" / "agent" / "harness" / "summary.json"
        out["summary_present"] = summary.is_file()
        if summary.is_file():
            out["summary"] = json.loads(summary.read_text())
        events_files = list((sandbox / "logs" / "agent" / "bench" / "results")
                           .glob("*/artifacts/harness/events.jsonl"))
        out["events_present"] = len(events_files) == 1
        if events_files:
            events_text = events_files[0].read_text()
            out["dispatch_event_recorded"] = (
                '"toolName": "orch_dispatch"' in events_text
                or '"toolName":"orch_dispatch"' in events_text)
        out["driver_log_tail"] = (sandbox / "driver_stdout.txt").read_text()[-400:]
        return out
    finally:
        for pid in pids_to_clean:
            try:
                os.kill(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        time.sleep(0.2)
        for pid in pids_to_clean:
            if _alive(pid):
                out["cleanup_failed_pid"] = pid
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait()
        shutil.rmtree(sandbox, ignore_errors=True)


def main() -> int:
    results = []
    a = run_scenario("no_retain", timeout_seconds=20.0)
    results.append(a)
    b = run_scenario("retain", timeout_seconds=20.0)
    results.append(b)

    failures = []
    for r in results:
        if not r.get("direct_child_killed"):
            failures.append(f"{r['mode']}: direct child not killed")
        if not r.get("summary_present"):
            failures.append(f"{r['mode']}: summary.json missing")
        if not r.get("events_present"):
            failures.append(f"{r['mode']}: events artifact missing")
        if not r.get("dispatch_event_recorded"):
            failures.append(f"{r['mode']}: dispatch event not recorded")
        if "cleanup_failed_pid" in r:
            failures.append(f"{r['mode']}: test-owned pid survived cleanup")
        if r.get("grandchild_leaked"):
            failures.append(f"{r['mode']}: orphan grandchild leaked (not cleaned)")
    if a.get("exit_delay_seconds", 999) >= 5.0:
        failures.append(f"no_retain: driver not prompt (delay={a.get('exit_delay_seconds')}s)")
    if b.get("exit_delay_seconds", 999) >= 5.0:
        failures.append(
            "retain: driver not prompt after group kill "
            f"(delay={b.get('exit_delay_seconds')}s, expected <5s)")

    report = {
        "scenarios": results,
        "verdict": "pass" if not failures else "fail",
        "failures": failures,
    }
    print(json.dumps(report, indent=2))
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
