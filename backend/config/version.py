"""Application version shown in /api/health/ and the UI header.

``backend/VERSION`` holds the release number (bump it for each production
release). The commit comes from ``APP_COMMIT`` when set (e.g. Docker builds),
otherwise from the git checkout the server deploys, so every deploy shows a new
commit even without a version bump.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
SHORT_SHA_LENGTH = 7
_SHA = re.compile(r"^[0-9a-f]{40}$")


def read_version(path: Path = BACKEND_DIR / "VERSION") -> str:
    try:
        return path.read_text(encoding="utf-8").strip() or "dev"
    except OSError:
        return "dev"


def _resolve_ref(git_dir: Path, ref: str) -> str:
    loose = git_dir / ref
    if loose.is_file():
        return loose.read_text(encoding="utf-8").strip()
    packed = git_dir / "packed-refs"
    if packed.is_file():
        for line in packed.read_text(encoding="utf-8").splitlines():
            parts = line.split(" ")
            if len(parts) == 2 and parts[1] == ref:
                return parts[0]
    return ""


def read_commit(repo_dir: Path = BACKEND_DIR.parent, environ: dict | None = None) -> str:
    """Short commit SHA, read without running git; ``unknown`` when unavailable."""
    env = os.environ if environ is None else environ
    override = env.get("APP_COMMIT", "").strip().lower()
    if override:
        return override[:SHORT_SHA_LENGTH]
    git_dir = repo_dir / ".git"
    try:
        head = (git_dir / "HEAD").read_text(encoding="utf-8").strip()
        sha = _resolve_ref(git_dir, head[5:].strip()) if head.startswith("ref:") else head
    except OSError:
        return "unknown"
    return sha[:SHORT_SHA_LENGTH] if _SHA.match(sha) else "unknown"


APP_VERSION = read_version()
APP_COMMIT = read_commit()
