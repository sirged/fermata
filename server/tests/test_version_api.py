import tomllib
from importlib import metadata
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fermata import api, version as version_mod


@pytest.fixture
def client():
    """The router alone: this endpoint needs no database or library."""
    app = FastAPI()
    app.include_router(api.router)
    return TestClient(app)


def test_a_dev_server_reports_dev_for_commit_and_built(client, monkeypatch):
    """No baked build args: "dev" for both, never a 500."""
    monkeypatch.delenv("FERMATA_BUILD_COMMIT", raising=False)
    monkeypatch.delenv("FERMATA_BUILD_DATE", raising=False)
    body = client.get("/api/version").json()
    assert body["commit"] == "dev"
    assert body["built"] == "dev"
    assert body["version"]


def test_a_built_image_reports_its_baked_commit_and_date(client, monkeypatch):
    monkeypatch.setenv("FERMATA_BUILD_COMMIT", "abc1234")
    monkeypatch.setenv("FERMATA_BUILD_DATE", "2026-08-23")
    body = client.get("/api/version").json()
    assert body["commit"] == "abc1234"
    assert body["built"] == "2026-08-23"


def test_version_is_read_from_the_installed_packages_own_metadata():
    assert version_mod.version() == metadata.version("fermata")


def test_version_falls_back_to_pyproject_toml_when_nothing_is_installed(monkeypatch):
    """Compared against pyproject.toml parsed here, not by version.py's own parser."""

    def not_installed(name):
        raise metadata.PackageNotFoundError(name)

    monkeypatch.setattr(version_mod.metadata, "version", not_installed)

    pyproject = Path(__file__).resolve().parents[1] / "pyproject.toml"
    with pyproject.open("rb") as f:
        expected = tomllib.load(f)["project"]["version"]

    assert version_mod.version() == expected
