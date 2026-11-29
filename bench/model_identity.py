"""Resolve the actual model identity of a run from saved Pi session transcripts.

Structured provider response evidence only — never inferred from prose, notes,
or the current endpoint. ``provenance.model`` is the canonical model field used
by recording, reporting, grouping, and filtering; when it holds the ``LOADED``
placeholder alias it is replaced by the actual model at save time. The requested
launch config (including the alias) stays in each run's ``.bench_run.json`.
``provenance.actual_model`` is diagnostic evidence for the extraction (including
per-child models); nothing reads it for display or filtering.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

# Explicit sentinel for runs where no responseModel was found.
UNKNOWN = "unknown"
# Prefix for an explicit multi-model label; the exact names follow, never a guess.
MULTIPLE_PREFIX = "multiple: "
# Placeholder model token in the local harness config (for example ``vllm/LOADED``).
LOADED_ALIAS_TOKEN = "LOADED"
_SESSIONS_SUBPATH = Path("artifacts") / "pi-sessions"
_CHILD_SESSION_MARKER = "orchestra-worker"


def extract_actual_model(
    pi_sessions_dir: Path | str,
) -> dict[str, Any]:
    """Extract actual model identity from parent Pi session transcripts.

    Returns a dict with:
      - ``parent``: str — the actual model used by the parent agent.
        Single model name if all parent messages agree; ``"multiple: a, b"``
        if distinct models are observed; ``"unknown"`` if none found.
      - ``children``: dict mapping session name prefix to model string (same
        rules as parent), only present when child sessions carry
        responseModel evidence.

    Child (orchestra-worker) sessions are never merged into the parent identity.
    """
    sessions_dir = Path(pi_sessions_dir)
    if not sessions_dir.is_dir():
        return {"parent": UNKNOWN}

    parent_models: set[str] = set()
    child_models: dict[str, set[str]] = {}

    for session_file in sorted(sessions_dir.rglob("*.jsonl")):
        is_child = _CHILD_SESSION_MARKER in session_file.name
        models = _scan_file_for_response_models(session_file)
        if not models:
            continue
        if is_child:
            key = _child_session_key(session_file)
            child_models.setdefault(key, set()).update(models)
        else:
            parent_models.update(models)

    parent = _resolve_model_label(parent_models)
    children: dict[str, str] = {}
    for key, models in sorted(child_models.items()):
        children[key] = _resolve_model_label(models)

    result: dict[str, Any] = {"parent": parent}
    if children:
        result["children"] = children
    return result


def _scan_file_for_response_models(path: Path) -> set[str]:
    """Return set of distinct responseModel values in a single JSONL file."""
    models: set[str] = set()
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except (ValueError, RecursionError):
                    continue
                if not isinstance(entry, dict):
                    continue
                message = entry.get("message")
                if not isinstance(message, dict):
                    continue
                if message.get("role") != "assistant":
                    continue
                rm = message.get("responseModel")
                if isinstance(rm, str) and rm.strip():
                    models.add(rm.strip())
    except OSError:
        pass
    return models


def _sessions_dir(run_dir: Path | str) -> Path:
    return Path(run_dir) / _SESSIONS_SUBPATH


def _parent_session_files(sessions_dir: Path) -> list[Path]:
    """Return parent (non worker) session transcripts, if any are archived."""
    if not sessions_dir.is_dir():
        return []
    return [path for path in sorted(sessions_dir.rglob("*.jsonl")) if _CHILD_SESSION_MARKER not in path.name]


def is_requested_alias(model: Any) -> bool:
    """Return True when ``model`` is the ``LOADED`` placeholder alias.

    Covers the bare token, provider-qualified forms (``vllm/LOADED``), and forms
    carrying a reasoning-effort suffix (``vllm/LOADED:low``). Real model names are
    never treated as aliases.
    """
    if not isinstance(model, str):
        return False
    token = model.strip().rsplit("/", 1)[-1].split(":", 1)[0]
    return token.upper() == LOADED_ALIAS_TOKEN


def canonicalize_provenance_model(provenance: dict[str, Any], run_dir: Path | str) -> bool:
    """Replace a ``LOADED`` alias in ``provenance["model"]`` with the actual model.

    Resolution is evidence-only and never guesses:
      * single ``responseModel`` across parent transcripts -> that model name;
      * several distinct names -> the explicit ``multiple: a, b`` label;
      * parent transcripts without ``responseModel`` -> the explicit ``unknown`` label;
      * no archived parent transcript -> keep the requested alias (nothing to resolve).

    Already-named model fields are never rewritten. Child (orchestra-worker) models
    never become the canonical model. Returns True when the model field changed.
    """
    if not is_requested_alias(provenance.get("model")):
        return False

    identity = extract_and_summarize(run_dir)
    parent = identity.get("parent") if isinstance(identity, dict) else None
    if isinstance(parent, str) and parent and parent != UNKNOWN:
        provenance["model"] = parent
        if identity is not None:
            provenance["actual_model"] = identity
        return True

    # Fall back to diagnostic evidence recorded earlier, when the transcripts
    # themselves are no longer on disk.
    recorded = provenance.get("actual_model")
    if isinstance(recorded, dict):
        recorded_parent = recorded.get("parent")
        if isinstance(recorded_parent, str) and recorded_parent and recorded_parent != UNKNOWN:
            provenance["model"] = recorded_parent
            return True

    if _parent_session_files(_sessions_dir(run_dir)):
        # Transcripts exist but carry no model evidence: say so instead of guessing.
        provenance["model"] = UNKNOWN
        return True
    return False


def _child_session_key(path: Path) -> str:
    """Derive a stable short key for a child session file."""
    name = path.stem
    # Truncate to something recognizable without being the full UUID path.
    return name[:48] if len(name) > 48 else name


def _resolve_model_label(models: set[str]) -> str:
    """Resolve a set of model names to a display label."""
    if not models:
        return UNKNOWN
    if len(models) == 1:
        return next(iter(models))
    return "multiple: " + ", ".join(sorted(models))


def extract_and_summarize(run_dir: Path | str) -> dict[str, Any] | None:
    """Extract actual model from a run directory's pi-sessions.

    Returns None if no pi-sessions directory exists or no evidence found.
    Returns a compact summary suitable for provenance persistence:
      {"parent": "...", "children": {...}}  (children omitted if empty)
    """
    sessions_dir = _sessions_dir(run_dir)
    if not sessions_dir.is_dir():
        return None
    data = extract_actual_model(sessions_dir)
    if data["parent"] == UNKNOWN and not data.get("children"):
        return None
    return data
