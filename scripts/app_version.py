"""Derive the application version from git.

Release tags are ``vMAJOR.MINOR``; the version is ``MAJOR.MINOR.N`` where ``N`` is the
number of commits since that tag. ``APP_VERSION`` overrides the derived value.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FALLBACK_VERSION = "0.0.0"
_DESCRIBE_RE = re.compile(r"^v(?P<major>\d+)\.(?P<minor>\d+)-(?P<distance>\d+)-g[0-9a-f]+$")


def _git(*args: str) -> str | None:
    """Run a git command in the repository root and return its output, or None on failure."""
    try:
        result = subprocess.run(  # noqa: S603
            ["git", *args],  # noqa: S607
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    return result.stdout.strip()


def compute_version() -> str:
    """Return the application version, falling back to ``0.0.<commits>`` when no release tag exists."""
    override = os.environ.get("APP_VERSION", "").strip()
    if override:
        return override

    described = _git("describe", "--tags", "--long", "--match", "v[0-9]*.[0-9]*", "--exclude", "v*.*.*")
    if described and (match := _DESCRIBE_RE.match(described)):
        return f"{int(match['major'])}.{int(match['minor'])}.{match['distance']}"

    commit_count = _git("rev-list", "--count", "HEAD")
    if commit_count and commit_count.isdigit():
        return f"0.0.{commit_count}"
    return FALLBACK_VERSION


__version__ = compute_version()

if __name__ == "__main__":
    print(__version__)
