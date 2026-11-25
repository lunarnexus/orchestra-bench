#!/bin/bash
set -eu
mkdir -p /logs/verifier
python3 - <<'PY'
from pathlib import Path
result = Path('/app/result.txt')
passed = result.is_file() and result.read_bytes() == b'orchestra-harbor-ok\n'
Path('/logs/verifier/reward.txt').write_text('1\n' if passed else '0\n')
print('Exact file-content check:', 'PASS' if passed else 'FAIL')
# Informational only (does not affect reward): adapter should collect Orchestra
# artifacts under /logs/agent/orchestra/ and native sessions under /logs/agent/pi/sessions/.
for label, path in (
    ('orchestra artifacts', Path('/logs/agent/orchestra')),
    ('native sessions', Path('/logs/agent/pi/sessions')),
):
    n = len(list(path.glob('**/*'))) if path.is_dir() else 0
    print(f'adapter artifact [{label}]: {"present" if path.is_dir() else "absent"} ({n} entries)')
PY
