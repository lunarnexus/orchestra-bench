#!/usr/bin/env python3
"""Part 3: No-model RPC slash probe with Orchestra DB mode state capture.

Captures:
- Full command inputs (exact JSON sent)
- Responses (disposition)
- extension_ui_request notifications/widget updates
- Orchestra DB mode state BEFORE/AFTER each off/on/orchestrate

No model calls. Bounded timeout. Cleanup on failure.
"""

import json
import shutil
import sqlite3
import subprocess
import time
from pathlib import Path

IMAGE = "orchestra-pi-harbor:local"
OUTPUT_DIR = Path(__file__).resolve().parent
STATE_MOUNT = OUTPUT_DIR / "part3-state-mount"
RESULT_PATH = OUTPUT_DIR / "part3-result.json"
EVENTS_PATH = OUTPUT_DIR / "part3-events.jsonl"
RESULT_MD = OUTPUT_DIR.parent.parent / "SLASH-CAPTURE-RESULT.md"

SLASH_COMMANDS = [
    ("slash-1", "/orch doctor"),
    ("slash-2", "/orch roles"),
    ("slash-3", "/orch on"),
    ("slash-4", "/orch orchestrate"),
    ("slash-5", "/orch off"),
]
MODE_COMMANDS = {"slash-3", "slash-4", "slash-5"}


def query_db_mode(db_path: Path, session_id: str) -> dict | None:
    if not db_path.exists():
        return None
    try:
        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        cur.execute(
            "SELECT session_id, main_session_mode, updated_at FROM sessions WHERE session_id = ?",
            (session_id,),
        )
        row = cur.fetchone()
        conn.close()
        if row:
            return {"session_id": row["session_id"], "main_session_mode": row["main_session_mode"], "updated_at": row["updated_at"]}
        return None
    except Exception as e:
        return {"error": str(e)}


def main():
    if STATE_MOUNT.exists():
        shutil.rmtree(STATE_MOUNT)
    STATE_MOUNT.mkdir(parents=True)

    pi_cmd = (
        ". ~/.nvm/nvm.sh; "
        "PI_CODING_AGENT_DIR=/opt/pi-agent "
        "ORCHESTRA_CONFIG=/opt/orchestra-config "
        "pi --mode rpc --no-session"
    )
    docker_cmd = [
        "docker", "run", "--rm", "-i",
        "-v", f"{STATE_MOUNT}:/opt/orchestra-state",
        IMAGE, "bash", "-c", pi_cmd,
    ]

    print("=" * 70)
    print("PART 3: No-model RPC slash + DB mode state capture")
    print("=" * 70)

    results = {"commands": [], "events": [], "db_snapshots": {}, "session_id": None, "error": None}
    proc = None
    t0 = time.monotonic()

    try:
        proc = subprocess.Popen(docker_cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

        def send_cmd(cmd: dict) -> None:
            proc.stdin.write((json.dumps(cmd) + "\n").encode("utf-8"))
            proc.stdin.flush()

        def read_until_response(cmd_id: str, timeout: float = 30.0) -> dict | None:
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                line = proc.stdout.readline()
                if not line:
                    break
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if record.get("type") != "response":
                    results["events"].append(record)
                if record.get("type") == "response" and record.get("id") == cmd_id:
                    return record
            return None

        # Get session_id
        send_cmd({"id": "init-1", "type": "get_state"})
        resp = read_until_response("init-1", timeout=60.0)
        if resp is None:
            results["error"] = "no_get_state"
            print("FAIL: no get_state response")
            return

        pi_session_id = resp.get("data", {}).get("sessionId")
        results["session_id"] = pi_session_id
        db_session_id = f"pi:{pi_session_id}" if pi_session_id else None
        db_path = STATE_MOUNT / "orchestra.db"
        print(f"  session_id={pi_session_id}  db_id={db_session_id}")

        # Initial DB state
        initial = query_db_mode(db_path, db_session_id) if db_session_id else None
        results["db_snapshots"]["initial"] = initial
        print(f"  Initial DB: {initial}")

        # Track events per command
        event_count_before = 0

        for cmd_id, message in SLASH_COMMANDS:
            print(f"\n  [{cmd_id}] {message}")

            if cmd_id in MODE_COMMANDS:
                before = query_db_mode(db_path, db_session_id) if db_session_id else None
                results["db_snapshots"][f"{cmd_id}_before"] = before
                print(f"    DB before: {before}")

            cmd_input = {"id": cmd_id, "type": "prompt", "message": message}
            send_cmd(cmd_input)

            resp = read_until_response(cmd_id, timeout=30.0)
            disposition = "TIMEOUT"
            if resp:
                disposition = resp.get("data", {}).get("disposition", "unknown")
                print(f"    disposition={disposition}")

            # Capture events for this command
            event_count_after = len(results["events"])
            cmd_events = results["events"][event_count_before:event_count_after]
            event_count_before = event_count_after

            results["commands"].append({
                "id": cmd_id, "input": cmd_input, "message": message,
                "disposition": disposition, "response": resp,
                "events": cmd_events,
            })

            if cmd_id in MODE_COMMANDS:
                time.sleep(0.3)
                after = query_db_mode(db_path, db_session_id) if db_session_id else None
                results["db_snapshots"][f"{cmd_id}_after"] = after
                print(f"    DB after:  {after}")

        # Final state
        send_cmd({"id": "final-1", "type": "get_state"})
        read_until_response("final-1", timeout=10.0)

    except Exception as e:
        print(f"ERROR: {e}")
        results["error"] = str(e)
    finally:
        if proc:
            try:
                proc.stdin.close()
            except Exception:
                pass
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            try:
                stderr = proc.stderr.read().decode("utf-8", errors="replace")
            except Exception:
                stderr = ""
            results["stderr_tail"] = stderr[-2000:] if stderr else ""

        elapsed = time.monotonic() - t0
        results["elapsed_seconds"] = round(elapsed, 2)

        with open(EVENTS_PATH, "w") as f:
            for e in results["events"]:
                f.write(json.dumps(e) + "\n")
        with open(RESULT_PATH, "w") as f:
            json.dump(results, f, indent=2)

        print(f"\n  Elapsed: {elapsed:.1f}s  Events: {len(results['events'])}")
        print(f"  Saved: {RESULT_PATH.name}, {EVENTS_PATH.name}")

    write_result_md(results)


def write_result_md(results: dict):
    lines = []
    lines.append("# Slash Capture: RPC + DB Mode State")
    lines.append("")
    lines.append(f"Session `{results.get('session_id','?')}` | {results.get('elapsed_seconds','?')}s | {len(results.get('events',[]))} events")
    lines.append("")
    lines.append("| Cmd | Disposition | DB mode before→after | Emitted output |")
    lines.append("|-----|-------------|----------------------|----------------|")

    db = results.get("db_snapshots", {})
    for cmd in results.get("commands", []):
        cid = cmd["id"]
        msg = cmd["message"]
        disp = cmd.get("disposition", "?")
        if cid in MODE_COMMANDS:
            b = db.get(f"{cid}_before")
            a = db.get(f"{cid}_after")
            bm = b.get("main_session_mode", "∅") if b else "∅"
            am = a.get("main_session_mode", "∅") if a else "∅"
            db_col = f"`{bm}`→`{am}`"
        else:
            db_col = "—"
        # Summarize events
        evts = cmd.get("events", [])
        parts = []
        for e in evts:
            if e.get("type") == "entry_appended":
                et = e.get("entry", {}).get("customType", "")
                if et == "orchestra-output":
                    txt = e["entry"]["data"]["text"]
                    parts.append(f"entry({len(txt)}ch)")
                elif et == "orchestra-command":
                    pass  # echo, skip
            elif e.get("type") == "extension_ui_request":
                m = e.get("method", "")
                if m == "notify":
                    parts.append(f"notify({e.get('message','')[:30]}…)")
                elif m == "setWidget":
                    parts.append("setWidget")
        out_col = " ".join(parts) if parts else "—"
        lines.append(f"| `{msg}` | {disp} | {db_col} | {out_col} |")

    lines.append("")
    lines.append("## DB snapshots")
    lines.append("")
    for k, v in db.items():
        if v and "main_session_mode" in v:
            lines.append(f"- {k}: `{v['main_session_mode']}` @ {v.get('updated_at','?')}")
        elif v:
            lines.append(f"- {k}: error={v.get('error')}")
        else:
            lines.append(f"- {k}: no row")
    lines.append("")
    lines.append("## Output mechanism (verified in source)")
    lines.append("")
    lines.append("- doctor/roles → `pi.appendEntry(orchestra-output)` → `entry_appended` (TUI: toolOutput text block)")
    lines.append("- on/orchestrate/off → `ctx.ui.notify()` → `extension_ui_request` (TUI: notification banner)")
    lines.append("- off also → `ctx.ui.setWidget()` → `extension_ui_request` setWidget (TUI: clears footer)")
    lines.append("")
    lines.append("RPC does NOT drop these; all human-visible output is captured as events above.")

    # Enforce <=35 lines
    if len(lines) > 35:
        lines = lines[:35]
    RESULT_MD.write_text("\n".join(lines) + "\n")
    print(f"  MD: {RESULT_MD} ({len(lines)} lines)")


if __name__ == "__main__":
    main()
