"""Run the agent-visible approval tests against a solved app, without Docker."""

import os
from pathlib import Path
import shutil
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[2]
TASK = ROOT / "tasks/cap-normal-ts-approval-queue"


@pytest.mark.parametrize("defect", [None, "homepage", "persistence"])
def test_provided_suite_is_repeatable_and_cleans_up_after_failures(tmp_path, defect):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required for the provided TypeScript tests")
    workspace = tmp_path / "workspace"
    shutil.copytree(TASK / "evaluate/solved", workspace)
    shutil.copytree(TASK / "fixture/tests", workspace / "tests", dirs_exist_ok=True)
    if defect:
        server = workspace / "src/server.ts"
        source = server.read_text()
        old, new = (
            ("<title>Approval Queue</title>", "<title>Wrong title</title>") if defect == "homepage"
            else ('readFileSync(DATA_FILE, "utf8")', "'{}'")
        )
        assert source.count(old) == 1
        server.write_text(source.replace(old, new))
    temporary = tmp_path / "temporary"
    temporary.mkdir()
    for _ in range(2):
        completed = subprocess.run(
            [node, "--test", "--experimental-strip-types", "tests/api.test.ts"],
            cwd=workspace, env=dict(os.environ, TMPDIR=str(temporary)),
            capture_output=True, text=True, timeout=30,
        )
        assert completed.returncode == (1 if defect else 0), completed.stdout + completed.stderr
        assert f"# pass {2 if defect else 3}" in completed.stdout
        assert f"# fail {1 if defect else 0}" in completed.stdout
        assert not list(temporary.iterdir()), "test-owned temporary state leaked"
    assert not list(workspace.glob(".test-approval-queue*"))
    assert not list(workspace.glob(".test-uploads*"))
