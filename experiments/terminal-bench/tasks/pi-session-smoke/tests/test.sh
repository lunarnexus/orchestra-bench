#!/bin/bash
set -eu
mkdir -p /logs/verifier
python3 - <<'PY'
from pathlib import Path
result = Path('/app/result.txt')
passed = result.is_file() and result.read_bytes() == b'pi-session-smoke-ok\n'
Path('/logs/verifier/reward.txt').write_text('1\n' if passed else '0\n')
print('Exact file-content check:', 'PASS' if passed else 'FAIL')
PY
