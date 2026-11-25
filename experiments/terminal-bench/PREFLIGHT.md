# Runtime preflight

Checks executed before installing anything:

- `command -v harbor`: absent from PATH.
- `command -v docker`: `/usr/bin/docker`.
- `docker info --format '{{.ServerVersion}}'`: `29.6.1`; daemon reachable.
- `command -v uv`: `/home/james/.local/bin/uv`.
- `python3 --version`: `Python 3.11.15`.

The inspected Harbor source requires Python >=3.12. Running a Harbor fixture therefore needs an isolated Harbor installation and a compatible interpreter, not changes to the existing project's Python environment.

Dependency/interpreter installation and image pulls/builds have not been performed. Obtain approval before those steps. No model/provider credentials or paid calls are needed for the initial oracle check.

Two scoped subagents are working independently:

- `b89e7cc56e18`: inspect Orchestra report watcher settlement registration, read-only.
- `3b26cae60931`: create/run isolated no-provider Pi slash-command probe under `probes/` only.

Use their automatic returns; do not poll or duplicate their scopes.
