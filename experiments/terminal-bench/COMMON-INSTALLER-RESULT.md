# Common Installer Compatibility Result

## Fix

Replaced version-specific `python3.12-venv` with generic `python3-venv` in
`orchestra_pi_tb2.py` install step 5. The generic package resolves to the
correct version on both target images:

| Image | Base | python3 | python3-venv resolves to |
|-------|------|---------|--------------------------|
| `alexgshaw/break-filter-js-from-html:20251031` | python:3.13-slim-bookworm | /usr/local/bin/python3 (3.13) | system python3.11-venv (harmless; 3.13 already has venv) |
| `alexgshaw/prove-plus-comm:20251031` | ubuntu:24.04 | /usr/bin/python3 (3.12) | python3.12-venv |

PyYAML is covered by `pip install --no-build-isolation .` into the venv
(Orchestra declares `PyYAML>=6.0` as a dependency). The `python3-yaml` apt
package is retained but is redundant for the venv Python.

## Live verification

Command:
```
cd experiments/terminal-bench && PYTHONPATH=. .venv/bin/python tests/live_install_check.py
```

Result: **PASS** (2/2 setup checks)

### debian-py313 (python:3.13-slim-bookworm)

| Check | Result |
|-------|--------|
| Install completes (all 9 steps) | PASS |
| orchestra CLI at /usr/local/bin/orchestra | PASS |
| PyYAML 6.0.3 importable from venv | PASS |
| Pi extension file present | PASS |
| Source cleanup confirmed | PASS |

### ubuntu-2404 (ubuntu:24.04)

| Check | Result |
|-------|--------|
| Install completes (all 9 steps) | PASS |
| orchestra CLI at /usr/local/bin/orchestra | PASS |
| PyYAML 6.0.3 importable from venv | PASS |
| Pi extension file present | PASS |
| Source cleanup confirmed | PASS |

### Task workdir integrity

Install only writes to `/opt/`, `/usr/local/bin/`, `/tmp/`. Task workdirs
(`/app` for break-filter, `/workspace` for prove-plus-comm) are untouched.
Confirmed via `docker run --rm <image> ls <workdir>` showing original files.

## Static checks

```
cd experiments/terminal-bench && PYTHONPATH=. .venv/bin/python tests/verify_tb2_install.py
```

Result: 7/7 checks passed (including new `python3-venv` generic check that
rejects version-specific `python3.N-venv`).

## Files changed

- `harbor_agents/orchestra_pi_tb2.py` — `python3.12-venv` → `python3-venv`
- `tests/verify_tb2_install.py` — check updated to generic + version-specific rejection
- `tests/live_install_check.py` — new: live disposable-container verification
