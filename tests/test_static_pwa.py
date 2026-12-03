from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import expenses.app as app_main

ROOT_FILES = {
    "manifest.webmanifest": "application/manifest+json",
    "apple-touch-icon.png": "image/png",
    "icon-192.png": "image/png",
    "icon-512.png": "image/png",
    "expenses-mark.svg": "image/svg+xml",
}


@pytest.fixture
def dist_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    (tmp_path / "index.html").write_text("<!doctype html><title>app</title>")
    for name in ROOT_FILES:
        (tmp_path / name).write_bytes(name.encode())
    (tmp_path / "secret.txt").write_text("not served")
    monkeypatch.setattr(app_main, "FRONTEND_DIST_DIR", tmp_path)
    monkeypatch.setattr(app_main, "FRONTEND_INDEX_PATH", tmp_path / "index.html")
    return tmp_path


def test_root_pwa_files_are_served_without_auth(
    anonymous_api_client: TestClient, dist_dir: Path
) -> None:
    for name, media_type in ROOT_FILES.items():
        response = anonymous_api_client.get(f"/{name}")
        assert response.status_code == 200, name
        assert response.headers["content-type"].startswith(media_type), name
        assert response.content == name.encode()
        assert "max-age" in response.headers["cache-control"]


def test_other_root_paths_fall_back_to_index(
    anonymous_api_client: TestClient, dist_dir: Path
) -> None:
    for path in ("/secret.txt", "/transactions", "/icons/icon-192.png"):
        response = anonymous_api_client.get(path)
        assert response.status_code == 200, path
        assert response.headers["content-type"].startswith("text/html"), path
        assert response.headers["cache-control"] == "no-cache"
