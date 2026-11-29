import io
import json
import urllib.error
from types import SimpleNamespace

import pytest

from craftbar import update
from craftbar.update import (is_dev_checkout, is_newer, latest_release, start_update, updater_path)
from tests.engine_server import serve


def test_is_newer():
    assert is_newer("0.2.0", "0.1.0")
    assert not is_newer("0.1.0", "0.1.0")
    assert is_newer("0.10.0", "0.9.3")
    assert is_newer("v0.2.0", "0.1.0")
    assert not is_newer("garbage", "0.1.0")


def test_latest_release_parses_github():
    r = latest_release(lambda url: {"tag_name": "v0.2.0", "name": "Agrandisseur", "html_url": "https://x/y"})
    assert r == {"version": "0.2.0", "title": "Agrandisseur", "url": "https://x/y"}


def test_latest_release_is_none_when_github_fails():
    def boom(url):
        raise urllib.error.URLError("offline")
    assert latest_release(boom) is None


def test_latest_release_is_none_when_rate_limited():
    def limited(url):
        raise urllib.error.HTTPError(url, 403, "rate limit", {}, io.BytesIO())
    assert latest_release(limited) is None


def test_latest_release_is_none_on_malformed_answer():
    assert latest_release(lambda url: {"nope": 1}) is None


def test_dev_checkout_never_offers_updates(tmp_path):
    assert not is_dev_checkout(tmp_path)
    (tmp_path / ".git").mkdir()
    assert is_dev_checkout(tmp_path)


def _paths(tmp_path):
    return SimpleNamespace(root=tmp_path)


def test_updater_path(tmp_path):
    assert updater_path(_paths(tmp_path)) == tmp_path / "CraftBar-Setup.exe"


def test_start_update_downloads_the_latest_installer_and_runs_it_with_update(tmp_path, monkeypatch):
    data = b"MZ" + b"x" * 20000
    base, stop = serve({"CraftBar-Setup.exe": data})
    monkeypatch.setenv("CRAFTBAR_RELEASE_BASE", base)
    launched, seen = [], []
    try:
        ok = start_update(_paths(tmp_path), progress=lambda f, l: seen.append((f, l)),
                          launch=lambda cmd: launched.append(cmd))
    finally:
        stop()
    dest = tmp_path / "downloads" / "CraftBar-Setup.exe"
    assert ok is True
    assert dest.read_bytes() == data
    assert not (tmp_path / "downloads" / "CraftBar-Setup.exe.part").exists()
    assert launched == [[str(dest), "/UPDATE"]]
    assert seen and seen[-1][0] == 1.0


def test_start_update_download_failure_keeps_going_with_a_french_message(tmp_path, monkeypatch):
    base, stop = serve({}, fail=500)
    monkeypatch.setenv("CRAFTBAR_RELEASE_BASE", base)
    launched = []
    try:
        with pytest.raises(update.UpdateError) as e:
            start_update(_paths(tmp_path), launch=launched.append)
    finally:
        stop()
    assert "téléchar" in str(e.value).lower()
    assert launched == []
    assert not list((tmp_path / "downloads").glob("*.exe*"))
