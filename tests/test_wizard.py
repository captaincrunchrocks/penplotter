import time

import pytest

from plotter import config
from plotter.grbl.controller import Controller
from plotter.web.routes import create_app
from plotter.wizard import compute_limits, pen_room


def test_compute_limits_adds_pull_off_and_rounds_down():
    home = [-219.0, -1.0, -1.0]
    ends = {"X": [-12.4, -1.0, -1.0], "Y": [-219.0, -301.7, -1.0], "Z": [-219.0, -1.0, -29.0]}
    r = compute_limits(home, ends, 1.0)
    assert r["problems"] == []
    assert r["settings"] == {130: 207, 131: 301, 132: 29}  # 206.6+1, 300.7+1, 28+1


def test_compute_limits_reports_missing_and_tiny_moves():
    r = compute_limits([-219.0, -1.0, -1.0], {"X": [-215.0, -1.0, -1.0]}, 1.0)
    assert any("X moved only" in p for p in r["problems"])
    assert any("Y end not recorded" in p for p in r["problems"])
    assert compute_limits(None, {}, 1.0)["problems"] == ["Home first."]


def test_pen_room_warns_when_pen_sticks_out_too_far():
    assert pen_room(-15.0, 32.0, 5.0, -0.5)["warnings"] == []
    assert "slide it up" in pen_room(-3.0, 32.0, 5.0, -0.5)["warnings"][0]
    assert "slide it down" in pen_room(-31.8, 32.0, 5.0, -0.5)["warnings"][0]


@pytest.fixture
def client(tmp_path, monkeypatch, sim):
    monkeypatch.setattr(config, "data_dir", lambda: tmp_path)
    sim.speed = 100.0
    ctrl = Controller(lambda port: sim)
    app = create_app(ctrl, config.Settings(), simulated=True)
    c = app.test_client()
    assert c.post("/api/connect", json={"port": "SIM"}).json["ok"]
    for line in ("$22=1", "$20=1", "$23=1", "$27=1", "$130=220", "$131=330", "$132=32"):
        ctrl.command(line)
    ctrl.read_settings()
    yield c, ctrl
    ctrl.disconnect()


def jog_and_wait(c, ctrl, **d):
    assert c.post("/api/jog", json=d).json["ok"]
    time.sleep(0.3)
    assert ctrl.wait_idle(10)


def test_wizard_end_to_end(client):
    c, ctrl = client
    assert c.post("/api/wizard/softlimits_off", json={}).status_code == 428
    assert c.post("/api/wizard/softlimits_off", json={"confirm": True}).json["ok"]
    assert ctrl.grbl_settings[20] == 0
    assert not c.post("/api/wizard/mark", json={"axis": "X"}).json["ok"]  # not homed by the wizard yet
    w = c.post("/api/wizard/home").json["wizard"]
    assert w["home"] == pytest.approx([-219.0, -1.0, -1.0], abs=0.01)
    # The real machine is bigger than the guess: soft limits are off, so we can go past it.
    jog_and_wait(c, ctrl, x=230)
    jog_and_wait(c, ctrl, y=-300)
    jog_and_wait(c, ctrl, z=-28)
    for axis in "XYZ":
        assert c.post("/api/wizard/mark", json={"axis": axis}).json["ok"]
    w = c.get("/api/wizard").json["wizard"]
    assert w["problems"] == [] and w["settings"] == {"130": 231, "131": 301, "132": 29}
    assert c.post("/api/wizard/save", json={}).status_code == 428
    r = c.post("/api/wizard/save", json={"confirm": True}).json
    assert r["ok"] and not ctrl.homed
    g = ctrl.grbl_settings
    assert (g[130], g[131], g[132], g[20]) == (231, 301, 29, 1)
    assert c.post("/api/home").json["ok"]
    assert ctrl.wait_status(lambda s: s.mpos is not None and abs(s.mpos[0] + 230) < 0.01, 3)


def test_wizard_pen_height_reports_room(client):
    c, ctrl = client
    assert c.post("/api/wizard/softlimits_off", json={"confirm": True}).json["ok"]
    assert c.post("/api/wizard/home").json["ok"]
    jog_and_wait(c, ctrl, z=-15)
    r = c.post("/api/wizard/penheight", json={"confirm": True}).json
    assert r["ok"] and r["room"]["above"] == pytest.approx(16, abs=0.01) and r["room"]["warnings"] == []
    assert ctrl.wco[2] == pytest.approx(-16, abs=0.01)


def test_wizard_refuses_to_measure_with_stale_soft_limits(client):
    """Small limits on the Uno + soft limits on, set behind the app's back: the wizard must notice."""
    c, ctrl = client
    for line in ("$20=0", "$130=41", "$131=80", "$132=8"):
        ctrl.command(line)
    ctrl.read_settings()
    ctrl.command("$20=1")  # app's copy still says 0
    r = c.post("/api/wizard/home")
    assert r.status_code == 409 and r.json["soft_limits_on"]
    assert c.post("/api/wizard/softlimits_off", json={"confirm": True}).json["ok"]
    assert ctrl.grbl_settings[20] == 0
    assert c.post("/api/wizard/home").json["ok"]
    jog_and_wait(c, ctrl, x=150)  # far past the old 41 mm limit
    assert c.post("/api/wizard/mark", json={"axis": "X"}).json["wizard"]["travel"]["X"] == pytest.approx(150, abs=0.01)


def test_console_setting_write_refreshes_app_copy(client):
    c, ctrl = client
    assert c.post("/api/command", json={"line": "$20=0", "confirm": True}).json["ok"]
    assert ctrl.grbl_settings[20] == 0
