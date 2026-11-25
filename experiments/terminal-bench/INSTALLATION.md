# Harbor Installation

## Resolved versions

| Component | Version |
|-----------|---------|
| harbor | 0.24.0 (PyPI published) |
| Python interpreter | CPython 3.12.3 (`/usr/bin/python3.12`) |
| uv | 0.11.7 |

Published version matches inspected main `0.24.0` — no differences.

## Isolation

- Virtualenv: `experiments/terminal-bench/.venv/`
- Git-ignored via `experiments/terminal-bench/.gitignore` (`.venv/`)
- No changes to project's existing environment or global packages.

## Install commands

```bash
cd /home/james/workspace/orchestra-bench/experiments/terminal-bench
uv venv --python 3.12 .venv
uv pip install harbor
```

## Verification

```bash
# Version
$ .venv/bin/harbor --version
0.24.0

# Run help
$ .venv/bin/harbor run --help
Usage: harbor run [OPTIONS]
... (full help text confirmed)

# Task dry-run validation (no execution)
$ .venv/bin/harbor run -p tasks/pi-session-smoke -a pi -m dummy/model --dry-run
Dry run OK — 1 trial(s); nothing was run.
```

## Rerun commands

To recreate this installation from scratch:

```bash
cd /home/james/workspace/orchestra-bench/experiments/terminal-bench
uv venv --python 3.12 .venv
uv pip install harbor
.venv/bin/harbor --version
.venv/bin/harbor run --help
.venv/bin/harbor run -p tasks/pi-session-smoke -a pi -m dummy/model --dry-run
```

## Files created

- `experiments/terminal-bench/.venv/` — isolated virtualenv (git-ignored)
- `experiments/terminal-bench/.gitignore` — contains `.venv/`
- `experiments/terminal-bench/INSTALLATION.md` — this file
