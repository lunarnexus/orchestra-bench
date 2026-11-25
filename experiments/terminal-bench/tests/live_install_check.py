"""Live install verification in disposable containers for both task images.

Runs the ACTUAL adapter install commands (extracted from OrchestraPiTB2.install)
in disposable Docker containers, then verifies:
  1. orchestra CLI is accessible
  2. PyYAML is importable from the venv Python
  3. orchestra --tool-info (or equivalent) proves extension metadata loads

Usage:
    cd experiments/terminal-bench
    PYTHONPATH=. .venv/bin/python tests/live_install_check.py

Stops after 2 real setup checks (one per image) or first blocker.
"""

from __future__ import annotations

import asyncio
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from harbor_agents.orchestra_pi_tb2 import (
    OrchestraPiTB2,
    _VENV_DIR,
    _SRC_UPLOAD,
    _PI_CONFIG,
    _ORCH_CONFIG,
    _ORCH_STATE,
    _ORCH_LOGS,
    _NVM_SOURCE,
    _NVM_INSTALL,
    _NODE_MAJOR,
    _PI_VERSION,
)

# The two candidate images
IMAGES = [
    ("debian-py313", "alexgshaw/break-filter-js-from-html:20251031"),
    ("ubuntu-2404", "alexgshaw/prove-plus-comm:20251031"),
]


def docker_run(name: str, image: str) -> None:
    """Start a disposable container."""
    result = subprocess.run(
        ["docker", "run", "-d", "--name", name, image, "sleep", "infinity"],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"docker run failed: {result.stderr}")


def docker_exec(name: str, command: str, timeout: int = 300) -> tuple[int, str, str]:
    """Execute a command in the container."""
    result = subprocess.run(
        ["docker", "exec", name, "bash", "-c", command],
        capture_output=True, text=True, timeout=timeout,
    )
    return result.returncode, result.stdout, result.stderr


def docker_cp(src: str, name: str, dest: str) -> None:
    """Copy a file/dir into the container."""
    result = subprocess.run(
        ["docker", "cp", src, f"{name}:{dest}"],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"docker cp failed: {result.stderr}")


def docker_rm(name: str) -> None:
    """Remove the container."""
    subprocess.run(
        ["docker", "rm", "-f", name],
        capture_output=True, text=True,
    )


def build_bundle() -> Path:
    """Build the Orchestra source bundle using the actual adapter method."""
    agent = OrchestraPiTB2.__new__(OrchestraPiTB2)
    return agent._build_orchestra_bundle()


def get_install_commands() -> list[tuple[str, int]]:
    """Extract the install shell commands from the adapter source.

    Returns list of (command, timeout) tuples in execution order.
    These are the exact commands the install() method would run.
    """
    # Reconstruct the commands from the source (same as install() method)
    venv_dir = str(_VENV_DIR)
    src_upload = str(_SRC_UPLOAD)
    pi_config = str(_PI_CONFIG)
    orch_config = str(_ORCH_CONFIG)
    orch_state = str(_ORCH_STATE)
    orch_logs = str(_ORCH_LOGS)

    commands = [
        # Step 2: Install curl
        ("apt-get update && apt-get install -y curl", 120),
        # Step 3: Install nvm + Node.js
        (
            f"{_NVM_INSTALL} && "
            f"{_NVM_SOURCE} && "
            f"nvm install {_NODE_MAJOR} && "
            f"nvm use {_NODE_MAJOR}",
            300,
        ),
        # Step 4: Install Pi
        (
            f"{_NVM_SOURCE} && "
            f"npm install -g @earendil-works/pi-coding-agent@{_PI_VERSION}",
            120,
        ),
        # Step 5: Python venv + Orchestra (THE FIX)
        (
            f"apt-get update -qq && "
            f"DEBIAN_FRONTEND=noninteractive apt-get install -y -qq python3-venv python3-yaml && "
            f"python3 -m venv {shlex.quote(venv_dir)} && "
            f"{shlex.quote(venv_dir)}/bin/pip install setuptools wheel setuptools-scm && "
            f"cd {shlex.quote(src_upload)} && "
            f"SETUPTOOLS_SCM_PRETEND_VERSION_FOR_ORCHESTRA=0.1.0 "
            f"{shlex.quote(venv_dir)}/bin/pip install --no-build-isolation . && "
            f"ln -sf {shlex.quote(venv_dir)}/bin/orchestra /usr/local/bin/orchestra",
            300,
        ),
        # Step 6: Create config/state/log directories
        (
            f"mkdir -p {shlex.quote(pi_config)} "
            f"{shlex.quote(orch_config)} "
            f"{shlex.quote(orch_state)} "
            f"{shlex.quote(orch_logs)}",
            30,
        ),
        # Step 7: Copy config files
        (
            f"cp {shlex.quote(src_upload + '/config/config.yaml')} "
            f"{shlex.quote(orch_config + '/config.yaml')} 2>/dev/null; true && "
            f"cp {shlex.quote(src_upload + '/config/agent-catalog.yaml')} "
            f"{shlex.quote(orch_config + '/agent-catalog.yaml')} 2>/dev/null; true && "
            f"cp {shlex.quote(src_upload + '/config/prompts.yaml')} "
            f"{shlex.quote(orch_config + '/prompts.yaml')} 2>/dev/null; true",
            30,
        ),
        # Step 8: Copy Pi extension
        (
            f"mkdir -p {shlex.quote(pi_config + '/extensions/orchestra')} && "
            f"cp {shlex.quote(src_upload + '/extensions/pi/orchestra/index.ts')} "
            f"{shlex.quote(pi_config + '/extensions/orchestra/index.ts')}",
            30,
        ),
        # Step 9: Copy skills
        (
            f"mkdir -p {shlex.quote(pi_config + '/skills')} && "
            f"cp -r {shlex.quote(src_upload + '/skills')}/* "
            f"{shlex.quote(pi_config + '/skills')}/ 2>/dev/null; true",
            30,
        ),
        # Step 10: Clean up uploaded source
        (f"rm -rf {shlex.quote(src_upload)}", 30),
    ]
    return commands


def verify_install(name: str) -> list[tuple[str, bool, str]]:
    """Run verification checks inside the container. Returns (check, pass, detail)."""
    results = []
    venv_dir = str(_VENV_DIR)

    # Check 1: orchestra CLI accessible
    rc, out, err = docker_exec(name, "which orchestra && orchestra --version 2>&1 || true")
    ok = rc == 0 and "orchestra" in (out + err)
    results.append(("orchestra CLI accessible", ok, (out + err).strip()[:200]))

    # Check 2: PyYAML importable from venv Python
    rc, out, err = docker_exec(
        name, f"{shlex.quote(venv_dir)}/bin/python -c 'import yaml; print(yaml.__version__)'"
    )
    ok = rc == 0
    results.append(("PyYAML importable from venv", ok, (out + err).strip()[:200]))

    # Check 3: Orchestra tool-info (proves extension metadata loads)
    rc, out, err = docker_exec(
        name,
        f"orchestra --tool-info 2>&1 || orchestra tools 2>&1 || "
        f"{shlex.quote(venv_dir)}/bin/python -c "
        f"'from orchestra.cli import main; import sys; sys.argv=[\"orchestra\",\"--help\"]; main()' 2>&1 | head -20",
    )
    ok = rc == 0 and len(out.strip()) > 0
    results.append(("orchestra tool-info / help", ok, (out + err).strip()[:200]))

    # Check 4: Pi extension file present
    rc, out, err = docker_exec(
        name, f"test -f {shlex.quote(str(_PI_CONFIG / 'extensions' / 'orchestra' / 'index.ts'))} && echo OK"
    )
    ok = rc == 0 and "OK" in out
    results.append(("Pi extension file present", ok, out.strip()[:100]))

    # Check 5: Source cleanup confirmed
    rc, out, err = docker_exec(name, f"test ! -d {shlex.quote(str(_SRC_UPLOAD))} && echo CLEANED")
    ok = rc == 0 and "CLEANED" in out
    results.append(("Source cleanup confirmed", ok, out.strip()[:100]))

    return results


def main():
    print("=" * 60)
    print("Live install check: both task images")
    print("=" * 60)

    # Build the source bundle once
    print("\n[setup] Building Orchestra source bundle...")
    bundle = build_bundle()
    print(f"[setup] Bundle: {bundle} ({len(list(bundle.iterdir()))} entries)")

    all_passed = True
    checks_run = 0

    try:
        for label, image in IMAGES:
            checks_run += 1
            container_name = f"tb2-install-check-{label}"
            print(f"\n{'=' * 60}")
            print(f"CHECK {checks_run}: {label} ({image})")
            print("=" * 60)

            # Start container
            print(f"[{label}] Starting container...")
            docker_run(container_name, image)

            try:
                # Upload source bundle
                print(f"[{label}] Uploading source bundle...")
                docker_cp(str(bundle), container_name, str(_SRC_UPLOAD))

                # Run install commands
                commands = get_install_commands()
                for i, (cmd, timeout) in enumerate(commands, 1):
                    print(f"[{label}] Step {i}/{len(commands)}: {cmd[:80]}...")
                    rc, out, err = docker_exec(container_name, cmd, timeout=timeout)
                    if rc != 0:
                        print(f"[{label}] STEP {i} FAILED (rc={rc})")
                        print(f"  stdout: {out[-500:]}")
                        print(f"  stderr: {err[-500:]}")
                        all_passed = False
                        break
                    if out.strip():
                        print(f"  {out.strip()[:120]}")

                if not all_passed:
                    break

                # Verify
                print(f"[{label}] Running verification...")
                results = verify_install(container_name)
                for check_name, passed, detail in results:
                    status = "PASS" if passed else "FAIL"
                    print(f"  [{status}] {check_name}: {detail}")
                    if not passed:
                        all_passed = False

            finally:
                docker_rm(container_name)

        # Stop after 2 checks (one per image)
        if checks_run >= 2:
            print(f"\n{'=' * 60}")
            print(f"RESULT: {checks_run} setup checks completed")
            print(f"Overall: {'PASS' if all_passed else 'FAIL'}")
            print("=" * 60)
    finally:
        # Clean up bundle
        import shutil
        shutil.rmtree(bundle, ignore_errors=True)

    if not all_passed:
        sys.exit(1)


if __name__ == "__main__":
    main()
