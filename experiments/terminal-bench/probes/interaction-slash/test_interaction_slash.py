#!/usr/bin/env python3
"""Bounded experimental validation: RPC slash commands + parent interaction during active subagent.

Part 1 (no-model): Start Pi RPC in smoke image, send /orch slash commands, capture raw I/O.
Part 2 (with model): Start Pi RPC with vllm/LOADED, dispatch subagent, send second prompt
while subagent is active, verify same parent session and automatic child return.

Constraints:
- Max 300s model budget (Part 2 only)
- No retries/fixes outside this script
- No Harbor adapter/completion protocol changes
- No upstream/legacy changes
- No rebuild/install
- No provider probes
"""

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

IMAGE = "orchestra-pi-harbor:local"
VLLM_BASE_URL = os.environ.get("VLLM_BASE_URL", "http://192.168.1.237:8000/v1")
VLLM_API_KEY = os.environ.get("VLLM_API_KEY", "vllm")
OUTPUT_DIR = Path(__file__).resolve().parent
MODEL_BUDGET_SECONDS = 300


def run_part1_no_model_slash() -> dict:
    """Part 1: No-model RPC slash command verification.

    Starts Pi in RPC mode (no model) in the smoke image, sends /orch slash
    commands via the documented RPC prompt API, captures raw I/O.
    """
    print("=" * 70)
    print("PART 1: No-model RPC slash command verification")
    print("=" * 70)

    # Pi RPC command: no model, just extension commands
    # The Orchestra extension registers /orch as an extension command
    pi_cmd = (
        ". ~/.nvm/nvm.sh; "
        "PI_CODING_AGENT_DIR=/opt/pi-agent "
        "ORCHESTRA_CONFIG=/opt/orchestra-config "
        "pi --mode rpc --no-session"
    )

    docker_cmd = ["docker", "run", "--rm", "-i", IMAGE, "bash", "-c", pi_cmd]

    print(f"\nStarting Pi RPC (no model)...")
    t0 = time.monotonic()
    proc = subprocess.Popen(
        docker_cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    results = {"commands": [], "responses": [], "events": []}
    ready = False

    def send_cmd(cmd: dict) -> None:
        line = json.dumps(cmd) + "\n"
        proc.stdin.write(line.encode("utf-8"))
        proc.stdin.flush()

    def read_until_response(cmd_id: str, timeout: float = 30.0) -> dict | None:
        """Read stdout until we get a response for cmd_id or timeout."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            line = proc.stdout.readline()
            if not line:
                break
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            # Collect events
            if record.get("type") not in ("response",):
                results["events"].append(record)
            # Check for our response
            if record.get("type") == "response" and record.get("id") == cmd_id:
                return record
        return None

    try:
        # Step 1: get_state to confirm Pi is ready
        send_cmd({"id": "init-1", "type": "get_state"})
        resp = read_until_response("init-1", timeout=60.0)
        if resp is None:
            print("FAIL: Pi did not respond to get_state within 60s")
            results["error"] = "no_get_state"
            return results

        print(f"  get_state: success={resp.get('success')}")
        state_data = resp.get("data", {})
        print(f"  sessionId={state_data.get('sessionId')}")
        print(f"  isStreaming={state_data.get('isStreaming')}")
        ready = True

        # Step 2: get_commands to verify /orch is registered
        send_cmd({"id": "init-2", "type": "get_commands"})
        resp = read_until_response("init-2", timeout=10.0)
        if resp and resp.get("success"):
            cmds = resp.get("data", {}).get("commands", [])
            orch_cmds = [c for c in cmds if c.get("name") == "orch"]
            print(f"  get_commands: {len(cmds)} total, orch registered: {bool(orch_cmds)}")
            if orch_cmds:
                print(f"  orch description: {orch_cmds[0].get('description', '')[:80]}")
        else:
            print(f"  get_commands: {resp}")

        # Step 3: Send /orch slash commands
        slash_commands = [
            ("slash-1", "/orch doctor"),
            ("slash-2", "/orch roles"),
            ("slash-3", "/orch on"),
            ("slash-4", "/orch orchestrate"),
            ("slash-5", "/orch off"),
        ]

        for cmd_id, message in slash_commands:
            print(f"\n  Sending: {message}")
            send_cmd({"id": cmd_id, "type": "prompt", "message": message})
            resp = read_until_response(cmd_id, timeout=30.0)
            if resp:
                disposition = resp.get("data", {}).get("disposition", "unknown")
                print(f"  response: success={resp.get('success')} disposition={disposition}")
                results["commands"].append({"id": cmd_id, "message": message, "response": resp})
            else:
                print(f"  response: TIMEOUT")
                results["commands"].append({"id": cmd_id, "message": message, "response": None})

        # Step 4: Check Orchestra DB for mode changes
        # (We can't easily do this from inside the container after the fact,
        #  but the /orch on/off/orchestrate responses tell us the mode)

        # Step 5: Final get_state
        send_cmd({"id": "final-1", "type": "get_state"})
        resp = read_until_response("final-1", timeout=10.0)
        if resp:
            print(f"\n  Final get_state: success={resp.get('success')}")

    except Exception as e:
        print(f"ERROR: {e}")
        results["error"] = str(e)
    finally:
        # Clean shutdown before reading stderr (otherwise the pipe stays open).
        try:
            proc.stdin.close()
        except Exception:
            pass
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        stderr = proc.stderr.read().decode("utf-8", errors="replace")

        elapsed = time.monotonic() - t0
        results["elapsed_seconds"] = round(elapsed, 2)
        results["stderr_tail"] = stderr[-2000:] if stderr else ""

        # Save raw events
        events_path = OUTPUT_DIR / "part1-events.jsonl"
        with open(events_path, "w") as f:
            for e in results["events"]:
                f.write(json.dumps(e) + "\n")
        print(f"\n  Elapsed: {elapsed:.1f}s")
        print(f"  Events captured: {len(results['events'])}")
        print(f"  Events saved: {events_path}")

    return results


def run_part2_model_interaction() -> dict:
    """Part 2: Interactive RPC session with model.

    Starts Pi RPC with vllm/LOADED, instructs parent to dispatch a bounded
    subagent, then sends a second prompt while the subagent is active.
    """
    print("\n" + "=" * 70)
    print("PART 2: Interactive RPC session with model (vllm/LOADED)")
    print("=" * 70)

    # Build models.json for the vllm provider
    models_json = {
        "providers": {
            "vllm": {
                "baseUrl": VLLM_BASE_URL,
                "apiKey": "${VLLM_API_KEY}",
                "api": "openai-completions",
                "models": [{"id": "LOADED"}],
            }
        }
    }
    models_json_str = json.dumps(models_json, indent=2)

    # Setup script: write models.json, start Pi RPC
    setup_script = (
        "mkdir -p /opt/pi-agent && "
        f"cat > /opt/pi-agent/models.json << 'MODELS_EOF'\n"
        f"{models_json_str}\n"
        "MODELS_EOF\n"
        "chmod 600 /opt/pi-agent/models.json && "
        ". ~/.nvm/nvm.sh && "
        "PI_CODING_AGENT_DIR=/opt/pi-agent "
        "ORCHESTRA_CONFIG=/opt/orchestra-config "
        "VLLM_API_KEY=" + shlex_quote(VLLM_API_KEY) + " "
        "pi --mode rpc "
        "--session-dir /tmp/interaction-slash-sessions "
        "--provider vllm --model LOADED"
    )

    docker_cmd = ["docker", "run", "--rm", "-i",
                   "-e", f"VLLM_BASE_URL={VLLM_BASE_URL}",
                   "-e", f"VLLM_API_KEY={VLLM_API_KEY}",
                   IMAGE, "bash", "-c", setup_script]

    print(f"\nStarting Pi RPC with vllm/LOADED...")
    t0 = time.monotonic()
    proc = subprocess.Popen(
        docker_cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    results = {
        "commands": [],
        "responses": [],
        "events": [],
        "model_start_time": None,
        "model_end_time": None,
    }

    def send_cmd(cmd: dict) -> None:
        line = json.dumps(cmd) + "\n"
        proc.stdin.write(line.encode("utf-8"))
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

    def read_until_event(event_type: str, timeout: float = 300.0) -> dict | None:
        """Read stdout until we see a specific event type."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            line = proc.stdout.readline()
            if not line:
                break
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            results["events"].append(record)
            if record.get("type") == event_type:
                return record
        return None

    try:
        # Step 1: Confirm Pi is ready
        send_cmd({"id": "init-1", "type": "get_state"})
        resp = read_until_response("init-1", timeout=60.0)
        if resp is None:
            print("FAIL: Pi did not respond to get_state")
            results["error"] = "no_get_state"
            return results

        state_data = resp.get("data", {})
        session_id = state_data.get("sessionId")
        print(f"  get_state: sessionId={session_id}")
        print(f"  model={state_data.get('model', {}).get('id', 'unknown')}")

        # Step 2: Send initial prompt to dispatch a subagent
        # The prompt instructs the parent to dispatch a bounded subagent
        # that sleeps 5 seconds then writes a file.
        initial_prompt = (
            "Dispatch one subagent with role 'builder' and task label 'sleep-write'. "
            "Its goal: run the exact command `sleep 5 && echo interaction-child-done > /tmp/interaction-child.txt` "
            "and verify the file was created. Do not do anything else. "
            "After the subagent returns, acknowledge its result."
        )

        print(f"\n  Sending initial prompt (dispatch subagent)...")
        print(f"  Prompt: {initial_prompt[:100]}...")
        send_cmd({"id": "prompt-1", "type": "prompt", "message": initial_prompt})
        resp = read_until_response("prompt-1", timeout=30.0)
        if resp:
            disposition = resp.get("data", {}).get("disposition", "unknown")
            print(f"  response: success={resp.get('success')} disposition={disposition}")
            results["commands"].append({"id": "prompt-1", "disposition": disposition})
        else:
            print("  response: TIMEOUT")
            results["error"] = "initial_prompt_timeout"
            return results

        # Step 3: Wait for the dispatch to be accepted (tool_execution_end for orch_dispatch)
        # We need to detect when the subagent is active. Watch for orch_dispatch tool call.
        print("\n  Waiting for orch_dispatch tool call...")
        dispatch_seen = False
        deadline = time.monotonic() + 60.0
        while time.monotonic() < deadline:
            line = proc.stdout.readline()
            if not line:
                break
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            results["events"].append(record)
            etype = record.get("type")
            if etype == "tool_execution_start" and record.get("toolName") == "orch_dispatch":
                print(f"  orch_dispatch started at {time.monotonic() - t0:.1f}s")
                dispatch_seen = True
                break
            if etype == "tool_execution_end" and record.get("toolName") == "orch_dispatch":
                print(f"  orch_dispatch ended at {time.monotonic() - t0:.1f}s (too fast?)")
                dispatch_seen = True
                break

        if not dispatch_seen:
            print("  WARNING: orch_dispatch not observed within 60s")
            # Continue anyway - the subagent may still be running

        # Step 4: Wait a bit for the subagent to be actively running,
        # then send the second prompt (interaction check)
        # The subagent sleeps 5s, so wait ~8s from dispatch to ensure it's active
        time.sleep(8)
        elapsed_so_far = time.monotonic() - t0
        print(f"\n  Sending interaction prompt at {elapsed_so_far:.1f}s (subagent should be active)...")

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
        resp = read_until_response("prompt-2", timeout=30.0)
        if resp:
            disposition = resp.get("data", {}).get("disposition", "unknown")
            print(f"  response: success={resp.get('success')} disposition={disposition}")
            results["commands"].append({"id": "prompt-2", "disposition": disposition})
        else:
            print("  response: TIMEOUT")

        # Step 5: Wait for agent_settled (all work complete)
        print("\n  Waiting for agent_settled (all work complete)...")
        settled = read_until_event("agent_settled", timeout=MODEL_BUDGET_SECONDS)
        if settled:
            results["model_end_time"] = time.monotonic() - t0
            print(f"  agent_settled at {results['model_end_time']:.1f}s")
        else:
            print(f"  WARNING: agent_settled not observed within {MODEL_BUDGET_SECONDS}s")
            results["error"] = "no_agent_settled"

        # Step 6: Final get_state
        send_cmd({"id": "final-1", "type": "get_state"})
        resp = read_until_response("final-1", timeout=10.0)
        if resp:
            final_state = resp.get("data", {})
            print(f"\n  Final state: sessionId={final_state.get('sessionId')}")
            print(f"  messageCount={final_state.get('messageCount')}")
            results["final_session_id"] = final_state.get("sessionId")
            results["final_message_count"] = final_state.get("messageCount")

        # Step 7: get_messages to capture the full conversation
        send_cmd({"id": "final-2", "type": "get_messages"})
        resp = read_until_response("final-2", timeout=30.0)
        if resp and resp.get("success"):
            messages = resp.get("data", {}).get("messages", [])
            results["messages"] = messages
            print(f"  Captured {len(messages)} messages")

    except Exception as e:
        print(f"ERROR: {e}")
        results["error"] = str(e)
    finally:
        try:
            stderr = proc.stderr.read().decode("utf-8", errors="replace")
        except Exception:
            stderr = ""
        try:
            proc.stdin.close()
        except Exception:
            pass
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()

        elapsed = time.monotonic() - t0
        results["elapsed_seconds"] = round(elapsed, 2)
        results["stderr_tail"] = stderr[-3000:] if stderr else ""

        # Save events
        events_path = OUTPUT_DIR / "part2-events.jsonl"
        with open(events_path, "w") as f:
            for e in results["events"]:
                f.write(json.dumps(e) + "\n")

        # Save messages
        if "messages" in results:
            msgs_path = OUTPUT_DIR / "part2-messages.json"
            with open(msgs_path, "w") as f:
                json.dump(results["messages"], f, indent=2)

        print(f"\n  Elapsed: {elapsed:.1f}s")
        print(f"  Events captured: {len(results['events'])}")

    return results


def shlex_quote(s: str) -> str:
    """Simple shell quoting."""
    if all(c.isalnum() or c in "_./-" for c in s):
        return s
    return "'" + s.replace("'", "'\\''") + "'"


def analyze_part2(results: dict) -> dict:
    """Analyze Part 2 results for key verification points."""
    analysis = {}

    # Check same session
    init_session = None
    final_session = results.get("final_session_id")
    for e in results.get("events", []):
        if e.get("type") == "response" and e.get("command") == "get_state":
            data = e.get("data", {})
            if data.get("sessionId"):
                init_session = data.get("sessionId")
                break
    analysis["same_session"] = (init_session == final_session) if init_session and final_session else None
    analysis["init_session"] = init_session
    analysis["final_session"] = final_session

    # Check for orch_dispatch in events
    dispatch_events = [
        e for e in results.get("events", [])
        if e.get("type") in ("tool_execution_start", "tool_execution_end")
        and e.get("toolName") == "orch_dispatch"
    ]
    analysis["dispatch_count"] = len(dispatch_events)

    # Check for orchestra return messages (user messages with [orchestra: prefix)
    orchestra_returns = []
    for e in results.get("events", []):
        if e.get("type") == "message_update":
            msg = e.get("assistantMessageEvent", {})
            if msg.get("type") == "text_delta":
                delta = msg.get("delta", "")
                if "[orchestra:" in delta:
                    orchestra_returns.append(delta)
    analysis["orchestra_return_count"] = len(orchestra_returns)

    # Check for interaction-check acknowledgment
    interaction_ack = False
    for e in results.get("events", []):
        if e.get("type") == "message_update":
            msg = e.get("assistantMessageEvent", {})
            if msg.get("type") == "text_delta":
                if "interaction-check" in msg.get("delta", ""):
                    interaction_ack = True
    analysis["interaction_ack"] = interaction_ack

    # Check for agent_settled
    analysis["agent_settled"] = any(
        e.get("type") == "agent_settled" for e in results.get("events", [])
    )

    return analysis


def main():
    t_start = time.monotonic()
    all_results = {}

    # Part 1: No-model slash commands
    part1 = run_part1_no_model_slash()
    all_results["part1"] = part1

    # Part 2: Model interaction
    part2 = run_part2_model_interaction()
    all_results["part2"] = part2

    # Analysis
    analysis = analyze_part2(part2)
    all_results["analysis"] = analysis

    # Save combined results
    results_path = OUTPUT_DIR / "results.json"
    # Remove non-serializable items
    saveable = json.loads(json.dumps(all_results, default=str))
    with open(results_path, "w") as f:
        json.dump(saveable, f, indent=2)

    elapsed = time.monotonic() - t_start
    print(f"\n{'=' * 70}")
    print(f"TOTAL ELAPSED: {elapsed:.1f}s")
    print(f"Results saved: {results_path}")
    print(f"{'=' * 70}")

    # Print summary
    print("\nSUMMARY:")
    print(f"  Part 1 (no-model slash): {'PASS' if part1.get('commands') else 'FAIL'}")
    for c in part1.get("commands", []):
        resp = c.get("response")
        disp = resp.get("data", {}).get("disposition", "?") if resp else "TIMEOUT"
        ok = resp.get("success", False) if resp else False
        print(f"    {c['message']}: success={ok} disposition={disp}")

    print(f"\n  Part 2 (model interaction): {'PASS' if not part2.get('error') else 'FAIL: ' + str(part2.get('error'))}")
    print(f"    same_session: {analysis.get('same_session')}")
    print(f"    dispatch_count: {analysis.get('dispatch_count')}")
    print(f"    interaction_ack: {analysis.get('interaction_ack')}")
    print(f"    agent_settled: {analysis.get('agent_settled')}")
    print(f"    elapsed: {part2.get('elapsed_seconds', '?')}s")


if __name__ == "__main__":
    main()
