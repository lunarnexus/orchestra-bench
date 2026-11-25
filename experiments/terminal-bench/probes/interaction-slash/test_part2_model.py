#!/usr/bin/env python3
"""Part 2: Interactive RPC session with model.

Starts Pi RPC with vllm/LOADED in the smoke image, instructs parent to
dispatch a bounded subagent, then sends a second prompt while the subagent
is active. Verifies same parent session, async dispatch, automatic return.
"""

import base64
import json
import os
import subprocess
import sys
import time
from pathlib import Path

IMAGE = "orchestra-pi-harbor:local"
VLLM_BASE_URL = os.environ.get("VLLM_BASE_URL", "http://192.168.1.237:8000/v1")
VLLM_API_KEY = os.environ.get("VLLM_API_KEY", "vllm")
OUTPUT_DIR = Path(__file__).resolve().parent
MODEL_BUDGET_SECONDS = 300


def main():
    t0 = time.monotonic()
    results = {
        "commands": [],
        "events": [],
        "messages": [],
        "error": None,
    }

    # Build models.json as base64 to avoid heredoc issues
    models_json = {
        "providers": {
            "vllm": {
                "baseUrl": VLLM_BASE_URL,
                "apiKey": "$VLLM_API_KEY",
                "api": "openai-completions",
                "models": [{"id": "LOADED"}],
            }
        }
    }
    models_b64 = base64.b64encode(json.dumps(models_json).encode()).decode()

    # Docker command: write models.json, start Pi RPC
    setup = (
        f"echo '{models_b64}' | base64 -d > /opt/pi-agent/models.json && "
        "chmod 600 /opt/pi-agent/models.json && "
        ". ~/.nvm/nvm.sh && "
        "PI_CODING_AGENT_DIR=/opt/pi-agent "
        "ORCHESTRA_CONFIG=/opt/orchestra-config "
        "pi --mode rpc "
        "--session-dir /tmp/interaction-slash-sessions "
        "--provider vllm --model LOADED"
    )

    container_name = f"orchestra-interaction-{int(time.time())}"
    docker_cmd = [
        "docker", "run", "--rm", "-i", "--name", container_name,
        "-e", f"VLLM_BASE_URL={VLLM_BASE_URL}",
        "-e", f"VLLM_API_KEY={VLLM_API_KEY}",
        "-v", f"{(OUTPUT_DIR / 'parent-sessions').resolve()}:/tmp/interaction-slash-sessions",
        "-v", f"{(OUTPUT_DIR / 'child-sessions').resolve()}:/opt/pi-agent/sessions",
        IMAGE, "bash", "-c", setup,
    ]

    print("Starting Pi RPC with vllm/LOADED...")
    proc = subprocess.Popen(
        docker_cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    def send_cmd(cmd: dict):
        proc.stdin.write((json.dumps(cmd) + "\n").encode())
        proc.stdin.flush()

    def read_line(timeout: float = 300.0):
        """Read one line from stdout with timeout. Returns (record, timed_out)."""
        import select
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            ready = select.select([proc.stdout], [], [], min(remaining, 1.0))[0]
            if ready:
                line = proc.stdout.readline()
                if not line:
                    return None, True
                try:
                    return json.loads(line), False
                except json.JSONDecodeError:
                    continue
        return None, True

    def wait_for_response(cmd_id: str, timeout: float = 30.0):
        """Read until we get a response for cmd_id. Collects events."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            record, timed_out = read_line(timeout=deadline - time.monotonic())
            if timed_out or record is None:
                return None
            if record.get("type") != "response":
                results["events"].append(record)
            if record.get("type") == "response" and record.get("id") == cmd_id:
                return record
        return None

    def wait_for_event(event_type: str, timeout: float = 300.0):
        """Read until we see a specific event type. Collects all events."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            record, timed_out = read_line(timeout=deadline - time.monotonic())
            if timed_out or record is None:
                return None
            results["events"].append(record)
            if record.get("type") == event_type:
                return record
        return None

    try:
        # Step 1: Confirm Pi is ready
        send_cmd({"id": "init-1", "type": "get_state"})
        resp = wait_for_response("init-1", timeout=60.0)
        if resp is None:
            results["error"] = "no_get_state"
            print("FAIL: no get_state response")
            return
        state_data = resp.get("data", {})
        session_id = state_data.get("sessionId")
        results["initial_session_id"] = session_id
        model_id = state_data.get("model", {}).get("id", "unknown")
        print(f"  sessionId={session_id}")
        print(f"  model={model_id}")

        # Step 2: Send initial prompt to dispatch a subagent
        initial_prompt = (
            "Dispatch one subagent with role 'builder' and task label 'sleep-write'. "
            "Its goal: run the exact command `sleep 20 && echo interaction-child-done > /tmp/interaction-child.txt` "
            "and verify the file was created. Do not do anything else. "
            "After the subagent returns, acknowledge its result."
        )

        print(f"\n  Sending initial prompt...")
        send_cmd({"id": "prompt-1", "type": "prompt", "message": initial_prompt})
        resp = wait_for_response("prompt-1", timeout=30.0)
        if resp:
            disposition = resp.get("data", {}).get("disposition", "unknown")
            print(f"  prompt-1: success={resp.get('success')} disposition={disposition}")
            results["commands"].append({"id": "prompt-1", "disposition": disposition})
        else:
            results["error"] = "initial_prompt_timeout"
            print("FAIL: initial prompt timeout")
            return

        # Step 3: Wait for orch_dispatch tool call
        print("\n  Waiting for orch_dispatch...")
        dispatch_start = None
        deadline = time.monotonic() + 120.0
        while time.monotonic() < deadline:
            record, timed_out = read_line(timeout=deadline - time.monotonic())
            if timed_out or record is None:
                break
            results["events"].append(record)
            if record.get("type") == "tool_execution_end" and record.get("toolName") == "orch_dispatch":
                dispatch_start = time.monotonic() - t0
                print(f"  orch_dispatch ended at {dispatch_start:.1f}s")
                break

        if dispatch_start is None:
            print("  WARNING: orch_dispatch not observed within 120s")

        # Verify active work without prompting the model to poll.
        status = subprocess.run([
            "docker", "exec", container_name, "/usr/local/bin/orchestra",
            "--config", "/opt/orchestra-config", "status",
            "--session-id", f"pi:{session_id}", "--json",
        ], capture_output=True, text=True, timeout=15)
        payload = json.loads(status.stdout)
        active = payload.get("active_runs", {})
        count = active.get("count", 0) if isinstance(active, dict) else active
        results["active_at_input"] = count
        if not count:
            raise RuntimeError("No active subagent at interaction injection")

        elapsed = time.monotonic() - t0
        print(f"\n  Sending interaction prompt at {elapsed:.1f}s...")
        interaction_prompt = (
            "Acknowledge the text 'interaction-check' exactly. "
            "Do not cancel or stop any running subagents. "
            "Just confirm you received this message while work is in progress."
        )
        send_cmd({
            "id": "prompt-2",
            "type": "prompt",
            "message": interaction_prompt,
            "streamingBehavior": "followUp",
        })
        resp = wait_for_response("prompt-2", timeout=30.0)
        if resp:
            disposition = resp.get("data", {}).get("disposition", "unknown")
            print(f"  prompt-2: success={resp.get('success')} disposition={disposition}")
            results["commands"].append({"id": "prompt-2", "disposition": disposition})
        else:
            print("  prompt-2: TIMEOUT")

        # A settled input turn is not workflow completion: wait for the return.
        print("\n  Waiting for acknowledgement, child return, then settlement...")
        deadline = time.monotonic() + MODEL_BUDGET_SECONDS
        acknowledged = returned = settled = False
        while time.monotonic() < deadline:
            record, timed_out = read_line(timeout=deadline - time.monotonic())
            if timed_out or record is None:
                break
            results["events"].append(record)
            if record.get("type") == "message_end":
                message = record.get("message", {})
                text = " ".join(x.get("text", "") for x in message.get("content", []) if isinstance(x, dict))
                if message.get("role") == "assistant" and "interaction-check" in text:
                    acknowledged = True
                if message.get("role") == "user" and "[orchestra:" in text:
                    returned = True
            if record.get("type") == "agent_settled" and acknowledged and returned:
                settled = True
                break
        results["acknowledged"] = acknowledged
        results["return_seen"] = returned
        if not settled:
            results["error"] = "interaction_or_return_not_processed"
        print(f"  acknowledged={acknowledged} returned={returned} settled={settled}")

        # Step 6: Final get_state + get_messages
        send_cmd({"id": "final-1", "type": "get_state"})
        resp = wait_for_response("final-1", timeout=15.0)
        if resp:
            final_state = resp.get("data", {})
            results["final_session_id"] = final_state.get("sessionId")
            results["final_message_count"] = final_state.get("messageCount")
            print(f"\n  Final: sessionId={final_state.get('sessionId')} messages={final_state.get('messageCount')}")

        send_cmd({"id": "final-2", "type": "get_messages"})
        resp = wait_for_response("final-2", timeout=30.0)
        if resp and resp.get("success"):
            results["messages"] = resp.get("data", {}).get("messages", [])
            print(f"  Captured {len(results['messages'])} messages")

    except Exception as e:
        import traceback
        traceback.print_exc()
        results["error"] = str(e)
    finally:
        try:
            proc.stdin.close()
        except Exception:
            pass
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        stderr = proc.stderr.read().decode("utf-8", errors="replace")

        elapsed = time.monotonic() - t0
        results["elapsed_seconds"] = round(elapsed, 2)
        results["stderr_tail"] = stderr[-3000:] if stderr else ""

        # Save
        events_path = OUTPUT_DIR / "part2-events.jsonl"
        with open(events_path, "w") as f:
            for e in results["events"]:
                f.write(json.dumps(e) + "\n")

        if results.get("messages"):
            msgs_path = OUTPUT_DIR / "part2-messages.json"
            with open(msgs_path, "w") as f:
                json.dump(results["messages"], f, indent=2)

        results_path = OUTPUT_DIR / "part2-results.json"
        with open(results_path, "w") as f:
            json.dump(results, f, indent=2, default=str)

        print(f"\n  Elapsed: {elapsed:.1f}s")
        print(f"  Events: {len(results['events'])}")
        print(f"  Saved: {events_path}")

    # Analysis
    print("\n" + "=" * 50)
    print("ANALYSIS:")
    print("=" * 50)

    # Same session check
    init_session = results.get("initial_session_id")
    final_session = results.get("final_session_id")
    same = init_session == final_session if init_session and final_session else None
    print(f"  same_session: {same} ({init_session} == {final_session})")

    # Dispatch count
    dispatches = [
        e for e in results["events"]
        if e.get("type") in ("tool_execution_start", "tool_execution_end")
        and e.get("toolName") == "orch_dispatch"
    ]
    print(f"  dispatch_events: {len(dispatches)}")

    # Orchestra returns in events
    orch_returns = sum(
        1 for e in results["events"]
        if e.get("type") == "message_update"
        and "[orchestra:" in e.get("assistantMessageEvent", {}).get("delta", "")
    )
    print(f"  orchestra_return_message_seen: {results.get('return_seen')}")

    # Interaction check
    interaction = any(
        "interaction-check" in e.get("assistantMessageEvent", {}).get("delta", "")
        for e in results["events"]
        if e.get("type") == "message_update"
    )
    print(f"  interaction_ack: {results.get('acknowledged')}")

    # agent_settled
    settled = any(e.get("type") == "agent_settled" for e in results["events"])
    print(f"  agent_settled: {settled}")


if __name__ == "__main__":
    main()
