"""The built web app's catch-all route, on a fresh app over a throwaway build
(`fermata.main.app` mounts it only when FERMATA_WEB_DIST was set at import)."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fermata import api, main

SHELL = "<!doctype html><title>shell</title>"


@pytest.fixture
def client(app_env, tmp_path):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text(SHELL)
    (dist / "favicon.svg").write_text("<svg/>")
    app = FastAPI()
    app.include_router(api.router)
    main.mount_spa(app, dist)
    return TestClient(app)


@pytest.mark.parametrize(
    "path", ["/api/no-such-thing", "/api/scores/1/no-such-thing", "/api", "/api/"]
)
@pytest.mark.parametrize("method", ["GET", "HEAD"])
def test_an_unknown_api_path_is_a_json_404_not_the_app_shell(client, method, path):
    res = client.request(method, path)

    assert res.status_code == 404
    assert res.headers["content-type"] == "application/json"
    if method == "GET":
        assert res.json() == {"detail": "not found"}


def test_real_api_routes_still_answer(client):
    res = client.get("/api/health")

    assert res.status_code == 200
    assert res.headers["content-type"] == "application/json"


@pytest.mark.parametrize("path", ["/", "/library", "/scores/12", "/apiary"])
def test_app_routes_still_get_the_shell(client, path):
    res = client.get(path)

    assert res.status_code == 200
    assert res.text == SHELL


def test_files_in_the_build_are_still_served(client):
    assert client.get("/favicon.svg").text == "<svg/>"
    assert client.get("/missing.woff2").status_code == 404
