"""What build is running, for GET /api/version (#119). `commit` and `built`
come from Docker build args in the environment, "dev" when absent."""

import os
import tomllib
from importlib import metadata
from pathlib import Path

PACKAGE_NAME = "fermata"

# server/pyproject.toml - one level up from this file.
_PYPROJECT = Path(__file__).resolve().parent.parent / "pyproject.toml"


def _version_from_pyproject() -> str:
    """The version in pyproject.toml, for when no distribution is installed."""
    try:
        with _PYPROJECT.open("rb") as f:
            return tomllib.load(f)["project"]["version"]
    except (OSError, KeyError, tomllib.TOMLDecodeError):
        return "unknown"


def version() -> str:
    try:
        return metadata.version(PACKAGE_NAME)
    except metadata.PackageNotFoundError:
        return _version_from_pyproject()


def info() -> dict:
    return {
        "version": version(),
        "commit": os.environ.get("FERMATA_BUILD_COMMIT") or "dev",
        "built": os.environ.get("FERMATA_BUILD_DATE") or "dev",
    }
