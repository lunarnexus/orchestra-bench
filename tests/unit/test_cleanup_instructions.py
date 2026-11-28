from pathlib import Path

import pytest


TASKS = Path(__file__).parents[2] / "tasks"


def pid_prompt(tmp_path):
    from bench.runner import _make_request, prepare_run
    from bench.tasks import load_task
    from tests.unit.test_runner import _write_task

    root = tmp_path / "work space's"
    _write_task(root / "tasks/alpha-run")
    task = load_task("alpha-run", root / "tasks")
    prepared = prepare_run(task, root=root, run_id="20260101T010101", provenance={"auto": True})
    return _make_request(prepared).prompt


def test_auto_prompt_explains_shell_pid_ownership(tmp_path):
    prompt = pid_prompt(tmp_path)
    assert "Shell PID capture:" in prompt
    assert "SERVER_PID=$!" in prompt
    assert "compound" in prompt
    assert "SERVER_PID=$(start_server)" in prompt
    assert "exec" in prompt
    assert "verify that it exited" in prompt


def test_documented_launch_captures_application_pid_and_reaps_it(tmp_path):
    import os
    import shlex
    import signal
    import subprocess
    import sys

    prompt = pid_prompt(tmp_path)
    snippet = prompt.split("Shell PID capture:\n```bash\n", 1)[1].split("\n```", 1)[0]
    command = shlex.quote(sys.executable) + " -c " + shlex.quote("import os,time; print(os.getpid(),flush=True); time.sleep(60)")
    snippet = snippet.replace("server_command", command)
    checker = """import pathlib,sys,time
expected=int(sys.argv[1])
log=pathlib.Path('server.log')
until=time.monotonic()+5
while not log.read_text().strip():
    assert time.monotonic()<until, 'application did not start'
    time.sleep(0.01)
assert int(log.read_text().strip()) == expected, 'recorded PID belongs to a wrapper'
print('application PID verified')
"""
    script = snippet + '\ntrap \'kill "$SERVER_PID" 2>/dev/null; wait "$SERVER_PID" 2>/dev/null\' EXIT\n'
    script += shlex.quote(sys.executable) + ' -c ' + shlex.quote(checker) + ' "$SERVER_PID"\n'
    script += 'kill "$SERVER_PID"\nwait "$SERVER_PID" 2>/dev/null || true\n'
    script += 'if kill -0 "$SERVER_PID" 2>/dev/null; then exit 1; fi\ntrap - EXIT\n'
    process = subprocess.Popen(["bash", "-e", "-c", script], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
    try:
        stdout, stderr = process.communicate(timeout=10)
        assert process.returncode == 0, stderr
        assert "application PID verified" in stdout
    finally:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait(timeout=5)


@pytest.mark.parametrize("path", sorted(TASKS.glob("cap-*/Prompt.md")), ids=lambda path: path.parent.name)
def test_capability_cleanup_targets_only_owned_application_processes(path):
    prompt = path.read_text()
    assert "If you started no application process directly, do not search for or kill processes" in prompt
    assert "Stop only recorded PIDs" in prompt
    assert "do not use `pkill -f` or `killall`" in prompt
    assert "Leave Orchestra-managed subagents to Orchestra" in prompt
    prd = (path.parent / "PRD.md").read_text()
    if "Cleanup applies" in prd:
        instruction = prompt.split("Cleanup applies", 1)[1].splitlines()[0]
        assert "Cleanup applies" + instruction in prd
