"""Focused offline assertions for OrchestraPiTB2 install command.

Verifies the install step uses python3-venv (not bare pip), creates an
isolated venv, and symlinks the orchestra CLI. No container execution.

Run: cd experiments/terminal-bench && PYTHONPATH=. .venv/bin/python tests/verify_tb2_install.py
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from harbor_agents.orchestra_pi_tb2 import OrchestraPiTB2, _VENV_DIR, _SRC_UPLOAD


def _get_install_source() -> str:
    """Get the source code of the install method for static analysis."""
    source = Path(
        Path(__file__).resolve().parent.parent
        / "harbor_agents" / "orchestra_pi_tb2.py"
    ).read_text()
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "install":
            return ast.get_source_segment(source, node)
    raise AssertionError("install() method not found")


def check_no_bare_pip():
    """Install command must NOT use bare 'pip' (not on ubuntu:24.04 PATH)."""
    src = _get_install_source()
    # Find all command strings in exec_as_agent calls
    lines = src.split("\n")
    for i, line in enumerate(lines):
        if "command=" in line or ("pip" in line and "exec_as_agent" not in line):
            # Check for bare pip usage (not venv/bin/pip)
            stripped = line.strip()
            if "pip" in stripped and "venv" not in stripped and "command" not in stripped:
                # Allow the apt-get install line
                if "apt-get" not in stripped and "python3" not in stripped:
                    # It's a bare pip reference — check it's qualified
                    if "/bin/pip" not in stripped:
                        raise AssertionError(
                            f"Line {i+1}: bare pip usage detected: {stripped}"
                        )
    print("PASS: no bare pip usage")


def check_uses_venv():
    """Install must create and use an isolated venv."""
    src = _get_install_source()
    assert "_VENV_DIR" in src, "_VENV_DIR not in install source"
    assert "python3 -m venv" in src, "python3 -m venv not found in install"
    assert "/bin/pip" in src, "venv bin/pip not found"
    print("PASS: uses isolated venv")


def check_venv_package_install():
    """Must install python3-venv via apt (generic, works on both Debian and Ubuntu)."""
    src = _get_install_source()
    assert "python3-venv" in src, "python3-venv apt package not found"
    assert "apt-get" in src, "apt-get not found for venv package"
    # Must NOT be version-specific (e.g. python3.12-venv)
    import re
    versioned = re.findall(r"python3\.\d+-venv", src)
    assert not versioned, f"Version-specific venv package found: {versioned}"
    print("PASS: installs python3-venv via apt (generic)")


def check_no_break_system_packages():
    """Must NOT use --break-system-packages."""
    src = _get_install_source()
    assert "--break-system-packages" not in src, (
        "--break-system-packages found; venv approach should avoid it"
    )
    print("PASS: no --break-system-packages")


def check_orchestra_symlink():
    """Must symlink /usr/local/bin/orchestra for existing CLI access."""
    src = _get_install_source()
    assert "/usr/local/bin/orchestra" in src, (
        "symlink to /usr/local/bin/orchestra not found"
    )
    assert "ln -sf" in src, ("ln -sf symlink command not found")
    assert "/bin/orchestra" in src, ("venv orchestra binary path not found")
    print("PASS: orchestra CLI symlink present")


def check_src_upload_preserved():
    """Source upload path and build isolation flag preserved."""
    src = _get_install_source()
    assert "_SRC_UPLOAD" in src, "_SRC_UPLOAD not found in install source"
    assert "--no-build-isolation" in src, "--no-build-isolation flag missing"
    assert "SETUPTOOLS_SCM_PRETEND_VERSION" in src, "SCM pretend version missing"
    print("PASS: source upload + build isolation preserved")


def check_timeout_increased():
    """Venv install timeout should be >= 300s (apt + venv + pip install)."""
    src = _get_install_source()
    # Find the venv install step timeout
    import re
    # Look for the step that creates the venv
    venv_section = src[src.index("python3 -m venv"):]
    timeout_match = re.search(r"timeout_sec=(\d+)", venv_section)
    if timeout_match:
        timeout_val = int(timeout_match.group(1))
        assert timeout_val >= 300, (
            f"Venv install timeout {timeout_val}s too short (need >=300)"
        )
        print(f"PASS: venv install timeout {timeout_val}s")
    else:
        # Timeout might be on the exec_as_agent call line
        raise AssertionError("timeout_sec not found near venv install step")


def main():
    checks = [
        check_no_bare_pip,
        check_uses_venv,
        check_venv_package_install,
        check_no_break_system_packages,
        check_orchestra_symlink,
        check_src_upload_preserved,
        check_timeout_increased,
    ]
    failed = 0
    for check in checks:
        try:
            check()
        except AssertionError as e:
            print(f"FAIL: {check.__name__}: {e}")
            failed += 1
    total = len(checks)
    print(f"\n{total - failed}/{total} checks passed")
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
