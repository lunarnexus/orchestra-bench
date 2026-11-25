"""No-model behavior check for the experimental RPC status cache."""
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from harbor_agents.orchestra_pi_rpc import _ENTRYPOINT

namespace = {"__name__": "cache_test"}
exec(compile(_ENTRYPOINT, "rpc_entrypoint", "exec"), namespace)
harness = namespace["HarborPiRpcHarness"](["fake"])
harness._request = object()
harness.events = []
response = SimpleNamespace(
    returncode=0,
    stdout='{"active_runs": 0, "descendants_terminal": true}',
)
with patch("pathlib.Path.is_dir", return_value=True), patch(
    "subprocess.run", return_value=response
) as run, patch("time.monotonic", return_value=10) as clock:
    for _ in range(547):
        assert harness._status_from_orchestra_cli("session")["active_runs"] == 0
    assert run.call_count == 1
    harness.events.append({
        "type": "tool_execution_end", "toolName": "orch_dispatch", "isError": False,
    })
    harness._status_from_orchestra_cli("session")
    assert run.call_count == 2
    clock.return_value = 12
    harness._status_from_orchestra_cli("session")
    assert run.call_count == 3
    harness._status_from_orchestra_cli("other-session")
    assert run.call_count == 4
print("PASS: buffered status reuse; dispatch, expiry, and session invalidation")
