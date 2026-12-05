"""Updater tests: GitHub is faked, nothing is downloaded or installed for real."""

import hashlib
import io
import json
import urllib.error

import pytest

from plotter import updater
from plotter.updater import UpdateError, Updater, check, download, is_newer, parse_version

INSTALLER = b"MZ fake installer bytes" * 100
SHA = hashlib.sha256(INSTALLER).hexdigest()


def release(tag="v0.5.0", sha=SHA, with_sha=True):
    assets = [{"name": f"A5Plotter-{tag[1:]}-setup.exe", "size": len(INSTALLER),
               "browser_download_url": f"https://github.com/o/r/releases/download/{tag}/A5Plotter-{tag[1:]}-setup.exe"}]
    if with_sha:
        assets.append({"name": assets[0]["name"] + ".sha256", "size": 80,
                       "browser_download_url": assets[0]["browser_download_url"] + ".sha256"})
    return {"tag_name": tag, "name": f"A5 Plotter {tag[1:]}", "body": "Fixes", "html_url": "https://github.com/o/r",
            "assets": assets}, sha


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


@pytest.fixture
def fake_github(monkeypatch):
    state = {"release": release()}

    def urlopen(req, timeout=None):
        url = req.full_url
        rel, sha = state["release"]
        if "api.github.com" in url:
            if state.get("status"):
                raise urllib.error.HTTPError(url, state["status"], "x", {}, None)
            return FakeResp(json.dumps(rel).encode())
        if url.endswith(".sha256"):
            return FakeResp(f"{sha}  file.exe".encode())
        return FakeResp(INSTALLER)

    monkeypatch.setattr(updater.urllib.request, "urlopen", urlopen)
    return state


def test_versions():
    assert parse_version("v0.4.1") == (0, 4, 1)
    assert parse_version("1.2") == (1, 2, 0)
    assert is_newer("v0.10.0", "0.9.9")
    assert not is_newer("v0.4.0", "0.4.0")
    with pytest.raises(UpdateError):
        parse_version("latest")


def test_check_finds_newer_release(fake_github):
    info = check("o/r", "0.4.0")
    assert info["available"] and info["latest"] == "0.5.0"
    assert info["installer"]["name"] == "A5Plotter-0.5.0-setup.exe"
    assert info["checksum_url"].endswith(".sha256")


def test_check_up_to_date(fake_github):
    assert check("o/r", "0.5.0")["available"] is False


def test_private_repo_message(fake_github):
    fake_github["status"] = 404
    with pytest.raises(UpdateError, match="private"):
        check("o/r", "0.4.0")


def test_bad_repo_name():
    with pytest.raises(UpdateError):
        check("../evil", "0.4.0")


def test_download_verifies_checksum(fake_github, tmp_path):
    path = download(check("o/r", "0.4.0"), tmp_path)
    assert path.read_bytes() == INSTALLER


def test_download_rejects_wrong_checksum(fake_github, tmp_path):
    fake_github["release"] = release(sha="0" * 64)
    with pytest.raises(UpdateError, match="Checksum mismatch"):
        download(check("o/r", "0.4.0"), tmp_path)
    assert not list(tmp_path.glob("*.exe"))


def test_download_refuses_without_checksum(fake_github, tmp_path):
    fake_github["release"] = release(with_sha=False)
    with pytest.raises(UpdateError, match="unverified"):
        download(check("o/r", "0.4.0"), tmp_path)


def test_refuses_other_hosts():
    with pytest.raises(UpdateError):
        updater._check_url("https://evil.example.com/setup.exe")
    with pytest.raises(UpdateError):
        updater._check_url("http://github.com/x")  # not https


def test_updater_state_machine(fake_github, monkeypatch, tmp_path):
    monkeypatch.setattr(updater.tempfile, "gettempdir", lambda: str(tmp_path))
    u = Updater("0.4.0", lambda: "o/r")
    assert u.check()["state"] == "ready"
    u.start_download()
    import time

    t = time.time()
    while u.status()["state"] == "downloading" and time.time() - t < 5:
        time.sleep(0.02)
    assert u.status()["state"] == "downloaded" and u.file.exists()


def test_install_refused_during_job(tmp_path, monkeypatch, sim):
    from plotter import config
    from plotter.grbl.controller import Controller
    from plotter.web.routes import create_app

    monkeypatch.setattr(config.Path, "home", lambda: tmp_path)
    ctrl = Controller(lambda port: sim)
    ctrl.auto_reconnect = False
    u = Updater("0.4.0", lambda: "o/r")
    app = create_app(ctrl, config.Settings(), simulated=True, updater=u)
    c = app.test_client()
    c.post("/api/connect", json={"port": "SIM"})
    sim.speed = 1.0
    ctrl.start_job("long", ["G1X100F300"])
    assert c.post("/api/update/install", json={}).status_code == 428
    r = c.post("/api/update/install", json={"confirm": True})
    assert r.status_code == 400 and "job is running" in r.json["error"]
    ctrl.safe_stop()
    ctrl.disconnect()


def test_update_api_disabled_from_source(tmp_path, monkeypatch, sim):
    from plotter import config
    from plotter.grbl.controller import Controller
    from plotter.web.routes import create_app

    monkeypatch.setattr(config.Path, "home", lambda: tmp_path)
    app = create_app(Controller(lambda p: sim), config.Settings(), simulated=True)
    r = app.test_client().get("/api/update").json
    assert r["enabled"] is False


def test_blocked_installer_is_reported_not_crashing(monkeypatch, tmp_path):
    """Windows Smart App Control refusing the installer (WinError 4551) gives a clear error."""
    import plotter.updater as up

    def blocked(*a, **k):
        exc = OSError("An Application Control policy has blocked this file")
        exc.winerror = 4551
        raise exc

    monkeypatch.setattr(up.sys, "platform", "win32")
    monkeypatch.setattr(up.subprocess, "Popen", blocked)
    with pytest.raises(up.InstallerBlocked, match="Open download folder"):
        up.launch_installer(tmp_path / "A5Plotter-0.4.1-setup.exe")
