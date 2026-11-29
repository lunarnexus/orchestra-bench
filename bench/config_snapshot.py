"""Write-once, content-addressed snapshots of the effective benchmark config.

Runtime sync stages Orchestra's repo default configs, overlays the benchmark's
regular config, and rewrites the effective ``default_mode`` before a harness
starts. Those effective files otherwise live only in the ephemeral per-run HOME
inside the runner container. This module copies the exact effective YAML files
into a durable, private store under the artifacts tree and returns the digest
reference that run provenance records, so a later sync (even for the same run
id) cannot change what a recorded run points at.

Only the four Orchestra config files are copied. Pi provider config
(``models.json`` / ``settings.json``), skills, and launcher scripts are excluded
on purpose: they can carry credentials and are covered by ``orchestra_sha``.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from hashlib import sha256
from pathlib import Path
from typing import Sequence

from bench.ownership import CONTAINER_CONTEXT_ENV, HOST_GID_ENV, HOST_UID_ENV

# Store directory name under the artifacts root. Leading underscore keeps it out
# of the per-run-id directories that the rest of the artifacts tree holds.
CONFIG_SNAPSHOT_DIRNAME = "_config-snapshots"
CONFIG_SNAPSHOT_MANIFEST_NAME = "manifest.json"
CONFIG_SNAPSHOT_SCHEMA_VERSION = 1
# Effective config files Orchestra loads; copied verbatim, never re-serialized.
CONFIG_SNAPSHOT_FILES = ("agent-catalog.yaml", "config.yaml", "harnesses.yaml", "prompts.yaml")

_SNAPSHOT_DIR_MODE = 0o700
_SNAPSHOT_FILE_MODE = 0o600


class ConfigSnapshotError(RuntimeError):
    """Raised when an effective-config snapshot cannot be written or reused."""


def config_snapshot_root(artifacts_root: Path | str) -> Path:
    """Private store root holding one directory per distinct effective config state."""
    return Path(artifacts_root) / CONFIG_SNAPSHOT_DIRNAME


def publish_config_snapshot(
    config_dir: Path | str,
    store_root: Path | str,
    *,
    files: Sequence[str] = CONFIG_SNAPSHOT_FILES,
) -> dict[str, str]:
    """Copy the effective config files into a content-addressed store.

    Returns the summary reference keys ``config_snapshot_sha256`` and
    ``config_snapshot_path`` (the path is relative to the artifacts root). When
    none of the expected files exist, nothing is written and both values are
    empty, so host tooling/tests without a staged config are unaffected.

    Identical bytes reuse one snapshot; a target whose manifest or stored bytes
    disagree with the expected state is refused instead of repaired or replaced.
    """
    source_dir = Path(config_dir)
    root = Path(store_root)
    manifest, payloads = _build_manifest(source_dir, files)
    if not payloads:
        return {"config_snapshot_sha256": "", "config_snapshot_path": ""}
    digest = str(manifest["digest"])
    target = root / digest

    if not target.exists():
        _publish_new_snapshot(root, target, manifest, payloads)
    _validate_snapshot(target, manifest)

    return {
        "config_snapshot_sha256": digest,
        "config_snapshot_path": f"{CONFIG_SNAPSHOT_DIRNAME}/{digest}",
    }


def _build_manifest(source_dir: Path, files: Sequence[str]) -> tuple[dict[str, object], dict[str, bytes]]:
    entries: list[dict[str, object]] = []
    payloads: dict[str, bytes] = {}
    missing: list[str] = []
    for name in files:
        source = source_dir / name
        if source.is_symlink():
            raise ConfigSnapshotError(f"refusing symlinked effective config file: {source}")
        if not source.is_file():
            missing.append(name)
            continue
        payload = source.read_bytes()
        payloads[name] = payload
        entries.append(
            {
                "source": name,
                "path": f"files/{name}",
                "sha256": sha256(payload).hexdigest(),
                "bytes": len(payload),
            }
        )
    if not payloads:
        return {}, {}
    body: dict[str, object] = {
        "schema_version": CONFIG_SNAPSHOT_SCHEMA_VERSION,
        "files": entries,
        "missing_files": missing,
    }
    body["digest"] = _manifest_digest(body)
    return body, payloads


def _manifest_digest(body: dict[str, object]) -> str:
    # Canonical serialization over names, hashes, and byte counts only, so the
    # digest depends on content alone (never source paths, order, or timestamps).
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return sha256(canonical.encode("utf-8")).hexdigest()


def _publish_new_snapshot(root: Path, target: Path, manifest: dict[str, object], payloads: dict[str, bytes]) -> None:
    root.mkdir(parents=True, mode=_SNAPSHOT_DIR_MODE, exist_ok=True)
    _make_private(root)
    staging = Path(tempfile.mkdtemp(prefix=f".{target.name}.", dir=root))
    try:
        files_dir = staging / "files"
        files_dir.mkdir()
        _make_private(files_dir)
        for entry in manifest["files"]:  # type: ignore[union-attr]
            assert isinstance(entry, dict)
            _write_private(files_dir / str(entry["source"]), payloads[str(entry["source"])])
        _write_private(staging / CONFIG_SNAPSHOT_MANIFEST_NAME, _manifest_bytes(manifest))
        _chown_tree(staging)
        _make_private(staging)
        _sync_dir(files_dir)
        _sync_dir(staging)
        try:
            os.replace(staging, target)
        except OSError as exc:
            # A concurrent sync published the same state first; that snapshot is
            # validated by the caller. Only a still-missing target is a failure.
            if not target.exists():
                raise ConfigSnapshotError(f"config snapshot publication failed ({exc.__class__.__name__}): {target}") from exc
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def _manifest_bytes(manifest: dict[str, object]) -> bytes:
    return (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8")


def _validate_snapshot(target: Path, expected: dict[str, object]) -> None:
    manifest_path = target / CONFIG_SNAPSHOT_MANIFEST_NAME
    try:
        stored = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ConfigSnapshotError(f"existing config snapshot manifest is unreadable: {manifest_path} ({exc})") from exc
    if not isinstance(stored, dict):
        raise ConfigSnapshotError(f"existing config snapshot manifest is not an object: {manifest_path}")
    if stored.get("digest") != expected["digest"] or stored.get("files") != expected["files"]:
        raise ConfigSnapshotError(
            f"existing config snapshot {target} does not match the effective config state {expected['digest']}"
        )
    files = expected["files"]
    assert isinstance(files, list)
    for entry in files:
        assert isinstance(entry, dict)
        path = target / str(entry["path"])
        if path.is_symlink():
            raise ConfigSnapshotError(f"config snapshot file is a symlink: {path}")
        try:
            payload = path.read_bytes()
        except OSError as exc:
            raise ConfigSnapshotError(f"config snapshot file is unreadable: {path} ({exc})") from exc
        if sha256(payload).hexdigest() != entry["sha256"] or len(payload) != entry["bytes"]:
            raise ConfigSnapshotError(
                f"config snapshot file {path} does not match its recorded digest {entry['sha256']}"
            )


def _write_private(path: Path, payload: bytes) -> None:
    with open(path, "wb") as handle:
        handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())
    os.chmod(path, _SNAPSHOT_FILE_MODE)


def _make_private(path: Path) -> None:
    # Snapshot copies can carry credentials, so keep them operator-only. Failures
    # are ignored: an existing store owned by another operator keeps its modes.
    try:
        os.chmod(path, _SNAPSHOT_DIR_MODE)
    except OSError:
        return
    _chown_to_host(path)


def _chown_tree(path: Path) -> None:
    """Hand the private snapshot to the host operator when running as root in the container."""
    for current, dirnames, filenames in os.walk(path):
        for name in dirnames + filenames:
            _chown_to_host(Path(current) / name)
    _chown_to_host(path)


def _chown_to_host(path: Path) -> None:
    if os.environ.get(CONTAINER_CONTEXT_ENV) not in {"1", "true", "yes"}:
        return
    uid, gid = os.environ.get(HOST_UID_ENV), os.environ.get(HOST_GID_ENV)
    if uid is None or gid is None:
        return
    try:
        os.chown(path, int(uid), int(gid), follow_symlinks=False)
    except (OSError, ValueError):
        pass


def _sync_dir(path: Path) -> None:
    if not hasattr(os, "O_DIRECTORY"):
        return
    try:
        fd = os.open(path, os.O_DIRECTORY)
    except OSError:
        return
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
