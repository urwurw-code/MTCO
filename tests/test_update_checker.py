"""Read-only update check parsing (no network in tests)."""

from __future__ import annotations

import io
import json

from mtco import update_checker as module
from mtco.update_checker import check_for_updates, is_newer_version


class _Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def test_version_comparison():
    assert is_newer_version("0.3.0", "0.2.0")
    assert is_newer_version("v0.10.1", "0.9.9")
    assert not is_newer_version("0.2.0", "0.2.0")
    assert not is_newer_version("0.2.0", "0.3.0")


def test_check_for_updates_uses_public_api_and_returns_assets(monkeypatch):
    calls = []

    def fake_urlopen(request, timeout=0):
        calls.append((request, timeout))
        return _Response(json.dumps({
            "tag_name": "v0.3.0",
            "html_url": "https://github.com/urwurw-code/MTCO/releases/tag/v0.3.0",
            "published_at": "2026-12-30T00:00:00Z",
            "body": "Release notes",
            "assets": [{
                "name": "MTCO-0.3.0-win64.zip", "size": 123,
                "browser_download_url": "https://github.com/urwurw-code/MTCO/releases/download/v0.3.0/MTCO-0.3.0-win64.zip",
                "digest": "sha256:abc",
            }],
        }).encode("utf-8"))

    monkeypatch.setattr(module.urllib.request, "urlopen", fake_urlopen)
    info = check_for_updates(current_version="0.2.0")
    assert info.update_available is True
    assert info.latest_version == "0.3.0" and info.current_version == "0.2.0"
    assert info.release_url.endswith("/v0.3.0")
    assert info.notes == "Release notes"
    assert info.assets[0]["name"] == "MTCO-0.3.0-win64.zip"
    assert info.assets[0]["sha256"] == "sha256:abc"
    assert calls and "api.github.com/repos/urwurw-code/MTCO/releases/latest" in calls[0][0].full_url
    assert calls[0][0].get_header("User-agent").startswith("MTCO/")


def test_check_for_updates_handles_current_and_bad_api(monkeypatch):
    monkeypatch.setattr(module.urllib.request, "urlopen", lambda request, timeout=0: _Response(json.dumps({
        "tag_name": "0.2.0", "html_url": "x", "assets": [],
    }).encode("utf-8")))
    info = check_for_updates(current_version="0.2.0")
    assert info.update_available is False and info.latest_version == "0.2.0"

    def boom(*args, **kwargs):
        raise OSError("offline")

    monkeypatch.setattr(module.urllib.request, "urlopen", boom)
    try:
        check_for_updates(current_version="0.2.0")
    except Exception as exc:
        assert "offline" in str(exc)
    else:
        raise AssertionError("network failure must be reported")
