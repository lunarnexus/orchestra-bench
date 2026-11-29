#!/usr/bin/env python3
"""Correct the canonical model in historical ``result.json`` files.

Runs launched against the local harness config recorded the ``LOADED`` placeholder
alias as their model. This utility replaces that alias with the actual model proven
by the archived Pi session transcripts, using the same evidence rules as the runner:

  * one distinct ``responseModel`` across parent transcripts -> that model name;
  * several distinct names -> the explicit ``multiple: a, b`` label;
  * parent transcripts without any ``responseModel`` -> the explicit ``unknown`` label;
  * no archived parent transcript -> keep the requested alias (nothing to resolve).

Already-named model fields are never rewritten, and child (orchestra-worker) models
never become the canonical model.

Only model-related metadata is written:

  * ``details.provenance.model`` — canonical field used for display/grouping/filtering
  * ``details.provenance.actual_model`` — diagnostic evidence for the rewrite

Nothing is regraded: numeric scores, evaluation, harness, timing, transcripts, and
workspaces stay byte-identical (``--verify`` proves this). Launch inputs such as
``bench_run.json`` are provenance of the launch and are deliberately not rewritten.

Usage:
    python3 scripts/backfill_model_identity.py             # dry-run (default)
    python3 scripts/backfill_model_identity.py --apply     # write changes
    python3 scripts/backfill_model_identity.py --verify    # compare backups to files

Backups of pre-correction exact bytes live outside the historical run directories and
are never overwritten:
    results/.model-backups-canonical/<run-dir-name>.result.json.bak
Recovery of one run:
    cp results/.model-backups-canonical/<name>.result.json.bak results/<name>/result.json

Idempotent: a corrected ``result.json`` no longer names the alias, so a rescan skips it.
An earlier ``provenance.actual_model`` marker does not cause a skip.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import shutil
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

# Ensure the bench package is importable when run from the repo root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bench.model_identity import (  # noqa: E402
    MULTIPLE_PREFIX,
    UNKNOWN,
    canonicalize_provenance_model,
    is_requested_alias,
)

BACKUP_DIR_NAME = ".model-backups-canonical"
# The only metadata paths this utility is allowed to change; --verify ignores these
# paths when deep-comparing a backup against the current result.json.
MODEL_PATHS = ("model", "actual_model")


@dataclass(frozen=True)
class Change:
    result_path: Path
    before_model: str
    after_model: str

    @property
    def category(self) -> str:
        if self.after_model == UNKNOWN:
            return "unknown"
        if self.after_model.startswith(MULTIPLE_PREFIX):
            return "multiple"
        return "single"


def _provenance(data: dict) -> dict:
    details = data.get("details")
    if not isinstance(details, dict):
        details = {}
        data["details"] = details
    provenance = details.get("provenance")
    if not isinstance(provenance, dict):
        provenance = {}
        details["provenance"] = provenance
    return provenance


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _without_model_paths(payload: dict) -> dict:
    trimmed = copy.deepcopy(payload)
    provenance = (trimmed.get("details") or {}).get("provenance")
    if isinstance(provenance, dict):
        for key in MODEL_PATHS:
            provenance.pop(key, None)
    return trimmed


def _write_atomic(path: Path, data: dict) -> None:
    tmp_fd, tmp_path = tempfile.mkstemp(dir=str(path.parent), prefix=".result.json.model.", suffix=".tmp")
    try:
        with os.fdopen(tmp_fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, sort_keys=False, ensure_ascii=False)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp_path, 0o644)
        os.replace(tmp_path, str(path))
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def collect(results_dir: Path) -> tuple[list[Change], dict[str, int]]:
    """Return the pending canonical-model changes and scan statistics (no writes)."""
    changes: list[Change] = []
    stats = {"scanned": 0, "named": 0, "unresolved": 0, "no_model": 0, "errors": 0}

    for run_dir in sorted(results_dir.iterdir()):
        if not run_dir.is_dir() or run_dir.name.startswith("."):
            continue
        result_path = run_dir / "result.json"
        if not result_path.is_file():
            continue
        stats["scanned"] += 1
        try:
            data = _load(result_path)
        except (OSError, json.JSONDecodeError, RecursionError) as exc:
            print(f"  ERROR reading {result_path}: {exc}", file=sys.stderr)
            stats["errors"] += 1
            continue

        provenance = _provenance(data)
        before = provenance.get("model")
        trial = copy.deepcopy(provenance)
        if not canonicalize_provenance_model(trial, run_dir):
            # Either a real model name was already recorded, or the alias cannot be
            # resolved from evidence and is retained as launch provenance.
            if is_requested_alias(before):
                stats["unresolved"] += 1
            elif isinstance(before, str) and before.strip():
                stats["named"] += 1
            else:
                stats["no_model"] += 1
            continue
        after = trial.get("model")
        if not isinstance(after, str) or after == before:
            stats["unresolved"] += 1
            continue
        changes.append(Change(result_path=result_path, before_model=str(before), after_model=after))

    stats["correct"] = len(changes)
    return changes, stats


def apply_changes(changes: list[Change], backup_dir: Path) -> int:
    backup_dir.mkdir(parents=True, exist_ok=True)
    for change in changes:
        result_path = change.result_path
        backup_path = backup_dir / f"{result_path.parent.name}.result.json.bak"
        # Never clobber a backup written by an earlier pass.
        if not backup_path.exists():
            shutil.copy2(str(result_path), str(backup_path))

        data = _load(result_path)
        provenance = _provenance(data)
        trial = copy.deepcopy(provenance)
        if not canonicalize_provenance_model(trial, result_path.parent):
            continue
        # Re-read immediately before writing so only model metadata can differ.
        if trial.get("model") != change.after_model:
            print(f"  SKIP {result_path.parent.name}: evidence changed since scan", file=sys.stderr)
            continue
        provenance["model"] = trial["model"]
        if "actual_model" in trial:
            provenance["actual_model"] = trial["actual_model"]
        _write_atomic(result_path, data)
    return len(changes)


def verify(results_dir: Path, backup_dir: Path) -> int:
    """Deep-compare every backed-up result.json, ignoring documented model paths."""
    if not backup_dir.is_dir():
        print(f"No backups to verify in {backup_dir}")
        return 0
    mismatches = 0
    checked = 0
    for backup_path in sorted(backup_dir.glob("*.result.json.bak")):
        run_name = backup_path.name[: -len(".result.json.bak")]
        result_path = results_dir / run_name / "result.json"
        checked += 1
        if not result_path.is_file():
            print(f"MISMATCH {run_name}: current result.json is missing")
            mismatches += 1
            continue
        try:
            before = _load(backup_path)
            after = _load(result_path)
        except (OSError, json.JSONDecodeError, RecursionError) as exc:
            print(f"MISMATCH {run_name}: unreadable ({exc})")
            mismatches += 1
            continue
        if _without_model_paths(before) != _without_model_paths(after):
            print(f"MISMATCH {run_name}: non-model metadata differs from the backup")
            mismatches += 1
    print(f"Verified {checked} backup(s) ignoring {', '.join(MODEL_PATHS)}: {mismatches} mismatch(es)")
    return 1 if mismatches else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="Write changes (default is dry-run)")
    parser.add_argument("--verify", action="store_true", help="Compare backups against current result.json files")
    parser.add_argument("--results-dir", type=Path, default=Path("results"))
    parser.add_argument("--backup-dir", type=Path, default=None, help=f"Default: <results-dir>/{BACKUP_DIR_NAME}")
    args = parser.parse_args(argv)

    results_dir = args.results_dir
    if not results_dir.is_dir():
        print(f"ERROR: results directory not found: {results_dir}", file=sys.stderr)
        return 1
    backup_dir = args.backup_dir or results_dir / BACKUP_DIR_NAME

    if args.verify:
        return verify(results_dir, backup_dir)

    changes, stats = collect(results_dir)
    categories = {"single": 0, "multiple": 0, "unknown": 0}
    for change in changes:
        categories[change.category] += 1

    mode = "APPLY" if args.apply else "DRY-RUN"
    print(f"[{mode}] {stats['scanned']} result.json scanned")
    print(f"  Would correct:            {stats['correct']}  "
          f"(named={categories['single']}, mixed={categories['multiple']}, unknown={categories['unknown']})")
    print(f"  Already named/canonical:  {stats['named']}")
    print(f"  Unresolved (retain alias): {stats['unresolved']}")
    if stats["no_model"]:
        print(f"  No model recorded:         {stats['no_model']}")
    if stats["errors"]:
        print(f"  Errors:                   {stats['errors']}")

    if not args.apply:
        print("\nDry-run complete. Use --apply to write changes.")
        return 0
    if not changes:
        print("\nNothing to do.")
        return 0

    apply_changes(changes, backup_dir)
    print(f"\nApplied: {stats['correct']} files updated")
    print(f"Backups: {backup_dir}/")
    print(f"Verify:  python3 scripts/backfill_model_identity.py --results-dir {results_dir} --verify")
    print(f"Recovery: cp {backup_dir}/<name>.result.json.bak results/<name>/result.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
