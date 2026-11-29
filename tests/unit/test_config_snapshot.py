from __future__ import annotations

import concurrent.futures
import json
import os
import threading
from hashlib import sha256
from pathlib import Path

import pytest

from bench.config_snapshot import (
    CONFIG_SNAPSHOT_DIRNAME,
    CONFIG_SNAPSHOT_FILES,
    CONFIG_SNAPSHOT_MANIFEST_NAME,
    ConfigSnapshotError,
    config_snapshot_root,
    publish_config_snapshot,
)

CATALOG_A = "default_role: builder\nroles:\n  builder:\n    auto_verify: false\n"
CATALOG_B = "default_role: builder\nroles:\n  builder:\n    auto_verify: true\n"
CONFIG_A = "default_mode: 'off'\ndefault_timeout: 1500\n"
HARNESSES = "harnesses:\n  pi: {}\n"
PROMPTS = "dispatch_ack: ok\n"


def _effective_dir(tmp_path: Path, **files: str) -> Path:
    config_dir = tmp_path / "runtime-config"
    config_dir.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (config_dir / name).write_text(text, encoding="utf-8")
    return config_dir


def _publish(config_dir: Path, store_root: Path) -> dict[str, object]:
    return publish_config_snapshot(config_dir, store_root)


def _manifest(snapshot_dir: Path) -> dict[str, object]:
    return json.loads((snapshot_dir / CONFIG_SNAPSHOT_MANIFEST_NAME).read_text(encoding="utf-8"))


def test_publish_copies_exact_effective_file_bytes(tmp_path: Path) -> None:
    config_dir = _effective_dir(
        tmp_path,
        **{"agent-catalog.yaml": CATALOG_A, "config.yaml": CONFIG_A, "harnesses.yaml": HARNESSES, "prompts.yaml": PROMPTS},
    )
    store = tmp_path / "artifacts" / CONFIG_SNAPSHOT_DIRNAME

    refs = _publish(config_dir, store)

    snapshot = store / str(refs["config_snapshot_sha256"])
    assert refs["config_snapshot_path"] == f"{CONFIG_SNAPSHOT_DIRNAME}/{refs['config_snapshot_sha256']}"
    assert (snapshot / "files" / "agent-catalog.yaml").read_bytes() == CATALOG_A.encode("utf-8")
    assert (snapshot / "files" / "config.yaml").read_bytes() == CONFIG_A.encode("utf-8")
    assert (snapshot / "files" / "harnesses.yaml").read_bytes() == HARNESSES.encode("utf-8")
    assert (snapshot / "files" / "prompts.yaml").read_bytes() == PROMPTS.encode("utf-8")
    # Byte-preserving copy: no YAML re-serialization (quoting/key order preserved verbatim).
    assert (snapshot / "files" / "config.yaml").read_text(encoding="utf-8") == CONFIG_A


def test_manifest_records_relative_paths_hashes_and_byte_counts(tmp_path: Path) -> None:
    config_dir = _effective_dir(tmp_path, **{"agent-catalog.yaml": CATALOG_A, "config.yaml": CONFIG_A})
    store = tmp_path / "artifacts" / CONFIG_SNAPSHOT_DIRNAME

    refs = _publish(config_dir, store)

    manifest = _manifest(store / str(refs["config_snapshot_sha256"]))
    entries = {entry["source"]: entry for entry in manifest["files"]}
    assert set(entries) == {"agent-catalog.yaml", "config.yaml"}
    assert manifest["missing_files"] == ["harnesses.yaml", "prompts.yaml"]
    for name, entry in entries.items():
        payload = (config_dir / name).read_bytes()
        assert entry["path"] == f"files/{name}"
        assert entry["sha256"] == sha256(payload).hexdigest()
        assert entry["bytes"] == len(payload)
        stored = (store / str(refs["config_snapshot_sha256"]) / entry["path"]).read_bytes()
        assert sha256(stored).hexdigest() == entry["sha256"]
        assert len(stored) == entry["bytes"]


def test_publish_copies_only_the_effective_config_files(tmp_path: Path) -> None:
    config_dir = _effective_dir(tmp_path, **{"agent-catalog.yaml": CATALOG_A, "config.yaml": CONFIG_A})
    (config_dir / "models.json").write_text('{"providers": {"vllm": {"apiKey": "secret"}}}\n', encoding="utf-8")
    (config_dir / "settings.json").write_text('{"enableInstallTelemetry": false}\n', encoding="utf-8")
    (config_dir / "skills").mkdir()
    (config_dir / "skills" / "builder.md").write_text("skill\n", encoding="utf-8")
    store = tmp_path / "artifacts" / CONFIG_SNAPSHOT_DIRNAME

    refs = _publish(config_dir, store)

    snapshot = store / str(refs["config_snapshot_sha256"])
    stored = sorted(path.relative_to(snapshot).as_posix() for path in snapshot.rglob("*") if path.is_file())
    assert stored == sorted(
        [CONFIG_SNAPSHOT_MANIFEST_NAME]
        + [f"files/{name}" for name in sorted(CONFIG_SNAPSHOT_FILES) if (config_dir / name).is_file()]
    )
    assert not (snapshot / "files" / "models.json").exists()
    assert not (snapshot / "files" / "settings.json").exists()
    assert not (snapshot / "files" / "skills").exists()


def test_snapshot_digest_is_deterministic_and_dedups_identical_bytes(tmp_path: Path) -> None:
    first = _effective_dir(tmp_path / "one", **{"agent-catalog.yaml": CATALOG_A, "config.yaml": CONFIG_A})
    second = _effective_dir(tmp_path / "two", **{"agent-catalog.yaml": CATALOG_A, "config.yaml": CONFIG_A})
    # Distinct mtimes must not change the digest.
    os.utime(second / "agent-catalog.yaml", (0, 0))
    store = tmp_path / "artifacts" / CONFIG_SNAPSHOT_DIRNAME

    first_refs = _publish(first, store)
    second_refs = _publish(second, store)

    assert first_refs == second_refs
    assert sorted(path.name for path in store.iterdir()) == [str(first_refs["config_snapshot_sha256"])]


def test_snapshot_digest_changes_when_effective_bytes_change(tmp_path: Path) -> None:
    first = _effective_dir(tmp_path / "one", **{"agent-catalog.yaml": CATALOG_A, "config.yaml": CONFIG_A})
    second = _effective_dir(tmp_path / "two", **{"agent-catalog.yaml": CATALOG_B, "config.yaml": CONFIG_A})
    store = tmp_path / "artifacts" / CONFIG_SNAPSHOT_DIRNAME

    first_refs = _publish(first, store)
    second_refs = _publish(second, store)

    assert first_refs["config_snapshot_sha256"] != second_refs["config_snapshot_sha256"]
    assert sorted(path.name for path in store.iterdir()) == sorted(
        [str(first_refs["config_snapshot_sha256"]), str(second_refs["config_snapshot_sha256"])]
    )
    assert (store / str(first_refs["config_snapshot_sha256"]) / "files" / "agent-catalog.yaml").read_text() == CATALOG_A
    assert (store / str(second_refs["config_snapshot_sha256"]) / "files" / "agent-catalog.yaml").read_text() == CATALOG_B


def test_publish_reuses_existing_snapshot_without_rewriting_it(tmp_path: Path) -> None:
    config_dir = _effective_dir(tmp_path, **{"agent-catalog.yaml": CATALOG_A, "config.yaml": CONFIG_A})
    store = tmp_path / "artifacts" / CONFIG_SNAPSHOT_DIRNAME

    first_refs = _publish(config_dir, store)
    snapshot = store / str(first_refs["config_snapshot_sha256"])
    manifest_mtime = (snapshot / CONFIG_SNAPSHOT_MANIFEST_NAME).stat().st_mtime_ns
    first_refs_again = _publish(config_dir, store)

    assert first_refs_again == first_refs
    assert (snapshot / CONFIG_SNAPSHOT_MANIFEST_NAME).stat().st_mtime_ns == manifest_mtime
    assert sorted(path.name for path in store.iterdir()) == [str(first_refs["config_snapshot_sha256"])]


def test_publish_refuses_existing_snapshot_with_mismatched_digest(tmp_path: Path) -> None:
    config_dir = _effective_dir(tmp_path, **{"agent-catalog.yaml": CATALOG_A, "config.yaml": CONFIG_A})
    store = tmp_path / "artifacts" / CONFIG_SNAPSHOT_DIRNAME
    digest = publish_config_snapshot(config_dir, store, files=("agent-catalog.yaml",))["config_snapshot_sha256"]
    target = store / str(digest)
    tampered = json.loads((target / CONFIG_SNAPSHOT_MANIFEST_NAME).read_text(encoding="utf-8"))
    tampered["files"][0]["sha256"] = "0" * 64
    original_bytes = (target / "files" / "agent-catalog.yaml").read_bytes()
    (target / CONFIG_SNAPSHOT_MANIFEST_NAME).write_text(json.dumps(tampered), encoding="utf-8")

    with pytest.raises(ConfigSnapshotError, match="does not match"):
        publish_config_snapshot(config_dir, store, files=("agent-catalog.yaml",))

    # The refused snapshot is left exactly as found (no silent repair or overwrite).
    assert json.loads((target / CONFIG_SNAPSHOT_MANIFEST_NAME).read_text(encoding="utf-8")) == tampered
    assert (target / "files" / "agent-catalog.yaml").read_bytes() == original_bytes


def test_publish_refuses_stored_file_that_does_not_match_manifest(tmp_path: Path) -> None:
    config_dir = _effective_dir(tmp_path, **{"agent-catalog.yaml": CATALOG_A, "config.yaml": CONFIG_A})
    store = tmp_path / "artifacts" / CONFIG_SNAPSHOT_DIRNAME
    digest = publish_config_snapshot(config_dir, store, files=("agent-catalog.yaml",))["config_snapshot_sha256"]
    stored_file = store / str(digest) / "files" / "agent-catalog.yaml"
    stored_file.write_text("silently rewritten\n", encoding="utf-8")

    with pytest.raises(ConfigSnapshotError, match="does not match"):
        publish_config_snapshot(config_dir, store, files=("agent-catalog.yaml",))


def test_publish_refuses_unreadable_existing_manifest(tmp_path: Path) -> None:
    config_dir = _effective_dir(tmp_path, **{"agent-catalog.yaml": CATALOG_A, "config.yaml": CONFIG_A})
    store = tmp_path / "artifacts" / CONFIG_SNAPSHOT_DIRNAME
    digest = publish_config_snapshot(config_dir, store, files=("agent-catalog.yaml",))["config_snapshot_sha256"]
    (store / str(digest) / CONFIG_SNAPSHOT_MANIFEST_NAME).write_text("{ truncated", encoding="utf-8")

    with pytest.raises(ConfigSnapshotError, match="manifest"):
        publish_config_snapshot(config_dir, store, files=("agent-catalog.yaml",))


def test_publish_refuses_symlinked_effective_file(tmp_path: Path) -> None:
    outside = tmp_path / "outside.yaml"
    outside.write_text("arbitrary file outside the config dir\n", encoding="utf-8")
    config_dir = _effective_dir(tmp_path, **{"config.yaml": CONFIG_A})
    (config_dir / "agent-catalog.yaml").symlink_to(outside)
    store = tmp_path / "artifacts" / CONFIG_SNAPSHOT_DIRNAME

    with pytest.raises(ConfigSnapshotError, match="symlink"):
        _publish(config_dir, store)

    assert not store.exists() or not any(path.is_dir() for path in store.iterdir())


def test_publish_records_missing_files_and_skips_when_none_present(tmp_path: Path) -> None:
    config_dir = tmp_path / "runtime-config"
    config_dir.mkdir(parents=True)
    store = tmp_path / "artifacts" / CONFIG_SNAPSHOT_DIRNAME

    refs = _publish(config_dir, store)

    assert refs == {"config_snapshot_sha256": "", "config_snapshot_path": ""}
    assert not store.exists()


def test_partial_effective_set_snapshots_what_exists(tmp_path: Path) -> None:
    config_dir = _effective_dir(tmp_path, **{"agent-catalog.yaml": CATALOG_A})
    store = tmp_path / "artifacts" / CONFIG_SNAPSHOT_DIRNAME

    refs = _publish(config_dir, store)

    manifest = _manifest(store / str(refs["config_snapshot_sha256"]))
    assert [entry["source"] for entry in manifest["files"]] == ["agent-catalog.yaml"]
    assert manifest["missing_files"] == ["config.yaml", "harnesses.yaml", "prompts.yaml"]


def test_stored_snapshot_uses_private_modes(tmp_path: Path) -> None:
    config_dir = _effective_dir(tmp_path, **{"agent-catalog.yaml": CATALOG_A, "config.yaml": CONFIG_A})
    store = config_snapshot_root(tmp_path / "artifacts")

    refs = _publish(config_dir, store)

    snapshot = store / str(refs["config_snapshot_sha256"])
    assert oct(store.stat().st_mode & 0o777) == "0o700"
    assert oct(snapshot.stat().st_mode & 0o777) == "0o700"
    assert oct((snapshot / "files").stat().st_mode & 0o777) == "0o700"
    assert oct((snapshot / CONFIG_SNAPSHOT_MANIFEST_NAME).stat().st_mode & 0o777) == "0o600"
    assert oct((snapshot / "files" / "agent-catalog.yaml").stat().st_mode & 0o777) == "0o600"


def test_concurrent_publishes_of_one_state_leave_one_snapshot(tmp_path: Path) -> None:
    config_dir = _effective_dir(tmp_path, **{"agent-catalog.yaml": CATALOG_A, "config.yaml": CONFIG_A})
    store = config_snapshot_root(tmp_path / "artifacts")
    barrier = threading.Barrier(4)

    def publish_once() -> str:
        barrier.wait()
        return str(publish_config_snapshot(config_dir, store)["config_snapshot_sha256"])

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        digests = list(pool.map(lambda _: publish_once(), range(4)))

    assert len(set(digests)) == 1
    assert sorted(path.name for path in store.iterdir()) == digests[:1]
    manifest = _manifest(store / digests[0])
    assert manifest["digest"] == digests[0]


def test_manifest_digest_is_independent_of_source_layout(tmp_path: Path) -> None:
    config_dir = _effective_dir(tmp_path, **{"agent-catalog.yaml": CATALOG_A, "config.yaml": CONFIG_A})
    store_a = tmp_path / "artifacts-a" / CONFIG_SNAPSHOT_DIRNAME
    store_b = tmp_path / "deeply" / "nested" / CONFIG_SNAPSHOT_DIRNAME

    refs_a = _publish(config_dir, store_a)
    refs_b = _publish(config_dir, store_b)

    manifest_a = _manifest(store_a / str(refs_a["config_snapshot_sha256"]))
    manifest_b = _manifest(store_b / str(refs_b["config_snapshot_sha256"]))
    assert manifest_a["digest"] == manifest_b["digest"] == refs_a["config_snapshot_sha256"]
    assert manifest_a["schema_version"] == 1
