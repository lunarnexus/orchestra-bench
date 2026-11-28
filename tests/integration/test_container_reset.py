"""Opt-in Docker test: BENCH_DOCKER_TESTS=1 pytest -s <this file>."""

import json
import os
from pathlib import Path
import subprocess
import sys
import uuid

import pytest

from bench import cli
from bench.runtime import DEFAULT_IMAGE_NAME, _run_docker


@pytest.mark.skipif(os.environ.get("BENCH_DOCKER_TESTS") != "1", reason="requires explicit Docker test opt-in and a built benchmark image")
def test_restart_removes_orphan_server_and_preserves_writable_layer(tmp_path: Path, monkeypatch):
    name = "orchestra-bench-reset-test-" + uuid.uuid4().hex[:12]
    image = os.environ.get("BENCH_TEST_IMAGE", DEFAULT_IMAGE_NAME)
    unrelated = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(90)"])
    created = False
    try:
        _run_docker(["image", "inspect", image], timeout=10)
        _run_docker(["run", "-d", "--name", name, "--entrypoint", "tail", image, "-f", "/dev/null"], timeout=30)
        created = True
        container_id = _run_docker(["inspect", "--format", "{{.Id}}", name], timeout=10).stdout.strip()
        _run_docker(["exec", name, "python3", "-c", "from pathlib import Path; import site; Path('/tmp/dependency-state-marker').write_text('retained'); p=Path(site.getsitepackages()[0])/'bench_reset_test_dependency.py'; p.parent.mkdir(parents=True,exist_ok=True); p.write_text('VALUE=42'); import bench_reset_test_dependency; assert bench_reset_test_dependency.VALUE==42"], timeout=10)
        # A shell wrapper owns the recorded PID; killing it leaves its server orphaned.
        script = """(cd /tmp && python3 -m http.server 8123 >/tmp/reset-server.log 2>&1; wait) &
PID=$!
python3 - <<'PY'
import socket, time
until = time.monotonic() + 5
while True:
    with socket.socket() as s:
        if s.connect_ex(('127.0.0.1', 8123)) == 0:
            break
    assert time.monotonic() < until, 'server did not start'
    time.sleep(0.05)
PY
kill "$PID"
wait "$PID" 2>/dev/null || true
"""
        _run_docker(["exec", name, "bash", "-c", script], timeout=15)
        _run_docker(["exec", name, "python3", "-c", "import socket; s=socket.socket(); assert s.connect_ex(('127.0.0.1',8123))==0"], timeout=10)
        monkeypatch.setattr(cli, "CONTAINER_NAME", name)
        cli._restart_runner(tmp_path / "container-reset.json")
        record = json.loads((tmp_path / "container-reset.json").read_text())
        assert record["restarted"] is True
        assert "http.server" in record["processes_before_restart"]
        assert _run_docker(["inspect", "--format", "{{.Id}}", name], timeout=10).stdout.strip() == container_id
        _run_docker(["exec", name, "python3", "-c", "from pathlib import Path; import socket, bench_reset_test_dependency; assert bench_reset_test_dependency.VALUE==42; assert Path('/tmp/dependency-state-marker').read_text()=='retained'; s=socket.socket(); s.bind(('127.0.0.1',8123))"], timeout=10)
        assert unrelated.poll() is None
    finally:
        try:
            if created:
                _run_docker(["rm", "-f", name], timeout=15)
        finally:
            unrelated.terminate()
            unrelated.wait(timeout=10)
