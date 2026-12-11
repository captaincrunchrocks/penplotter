import time

import pytest

from plotter import config
from plotter.grbl.controller import Controller
from plotter.web.routes import create_app
from plotter.wizard import calibrate, compute_limits, pen_room, steps_check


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


def test_manual_limits_save(client):
    c, ctrl = client
    r = c.post("/api/wizard/save", json={"confirm": True, "manual": {"130": 30, "131": 300, "132": 28}})
    assert r.status_code == 400 and "X" in r.json["error"]
    r = c.post("/api/wizard/save", json={"confirm": True, "manual": {"130": 205, "131": 300, "132": 28}}).json
    assert r["ok"]
    g = ctrl.grbl_settings
    assert (g[130], g[131], g[132], g[20]) == (205, 300, 28, 1)


def test_measuring_turns_off_the_jog_clamp(client):
    c, ctrl = client
    c.post("/api/wizard/softlimits_off", json={"confirm": True})
    c.post("/api/wizard/home")
    ctrl.grbl_settings[20] = 1  # stale copy claiming soft limits are on
    assert ctrl.clamp_jog(500, 0, 0) == ((500, 0, 0), [])


def test_paper_setup_and_fit(client):
    c, ctrl = client
    r = c.post("/api/paper", json={"paper_name": "Custom", "paper_w": 180, "paper_h": 250, "margin": 8}).json
    assert r["paper"] == {"name": "Custom", "w": 180.0, "h": 250.0, "margin": 8.0}
    assert c.post("/api/home").json["ok"]
    assert "Mark the paper" in c.get("/api/paper").json["fit"]["note"]
    jog_and_wait(c, ctrl, x=10, y=-300)  # front-left corner of the paper
    assert c.post("/api/origin/set").json["ok"]
    time.sleep(0.4)
    fit = c.get("/api/paper").json["fit"]
    assert fit["checked"] and fit["problems"] == []
    assert fit["z_problems"]  # pen height not set: pen-up would go above the Z travel
    assert "Printer setup" in c.post("/api/paper/frame").json["error"]
    jog_and_wait(c, ctrl, z=-15)
    assert c.post("/api/wizard/penheight", json={"confirm": True}).json["ok"]
    time.sleep(0.4)
    assert c.get("/api/paper").json["fit"]["z_problems"] == []
    assert c.post("/api/paper/frame").json["ok"]
    assert ctrl.wait_idle(10)
    c.post("/api/paper", json={"paper_w": 250})  # wider than the 220 mm X travel
    fit = c.get("/api/paper").json["fit"]
    assert fit["problems"]
    assert not c.post("/api/paper/frame").json["ok"]


def test_steps_check_flags_factory_values():
    assert steps_check({100: 80.0, 101: 80.0, 102: 50.93}) == []
    assert steps_check({100: 40.0, 101: 40.0, 102: 25.465}) == []
    w = steps_check({100: 250.0, 101: 250.0, 102: 250.0})
    assert any("factory" in x for x in w) and any("wrong number of mm" in x for x in w)


def test_calibrate_maths():
    assert calibrate(250.0, 100.0, 500.0) == 50.0  # moved 5x too far -> 5x fewer steps
    assert calibrate(80.0, 100.0, 99.0) == pytest.approx(80.808, abs=0.001)
    with pytest.raises(ValueError):
        calibrate(80.0, 100.0, 0.5)


def test_steps_preset_and_ruler_calibration(client):
    c, ctrl = client
    for line in ("$100=250", "$101=250", "$102=250", "$130=43", "$131=79", "$132=4"):
        ctrl.command(line)
    ctrl.read_settings()
    w = c.get("/api/wizard").json["wizard"]
    assert any("factory" in x for x in w["steps_warnings"])
    assert c.post("/api/wizard/steps_preset", json={"microsteps": 16}).status_code == 428
    r = c.post("/api/wizard/steps_preset", json={"microsteps": 16, "confirm": True}).json
    assert r["ok"] and r["wizard"]["steps_warnings"] == []
    g = ctrl.grbl_settings
    assert (g[100], g[101], g[102]) == (80.0, 80.0, 50.93)
    assert (g[130], g[131], g[132]) == (220, 330, 32)  # raised so homing can reach the switches
    assert not ctrl.homed

    # Ruler check: soft limits on -> 409, then off, home, move X 100 mm away from its switch.
    assert c.post("/api/wizard/testmove", json={"axis": "X", "distance": 100}).status_code == 409
    assert c.post("/api/wizard/softlimits_off", json={"confirm": True}).json["ok"]
    assert c.post("/api/home").json["ok"] and ctrl.wait_idle(10)
    x0 = ctrl.mpos[0]
    r = c.post("/api/wizard/testmove", json={"axis": "X", "distance": 100}).json
    assert r["ok"] and r["direction"] == "+"  # X homes to minus ($23=1), so away is plus
    time.sleep(0.3)
    assert ctrl.wait_idle(10)
    assert ctrl.mpos[0] - x0 == pytest.approx(100, abs=0.01)
    assert c.post("/api/wizard/testmove", json={"axis": "Y", "distance": 10}).json["direction"] == "-"
    time.sleep(0.3)
    assert ctrl.wait_idle(10)

    r = c.post("/api/wizard/calibrate", json={"axis": "X", "commanded": 100, "measured": 98, "confirm": True}).json
    assert r["ok"] and r["new"] == pytest.approx(81.633, abs=0.001)
    assert ctrl.grbl_settings[100] == pytest.approx(81.633, abs=0.001)
    assert not ctrl.homed and r["wizard"]["home"] is None
    bad = c.post("/api/wizard/calibrate", json={"axis": "X", "commanded": 100, "measured": 1, "confirm": True})
    assert not bad.json["ok"]


def test_paper_corner_marked_at_wrong_end_explains_why(client):
    c, ctrl = client
    c.post("/api/paper", json={"paper_name": "A5 landscape", "paper_w": 210, "paper_h": 148, "margin": 10})
    assert c.post("/api/home").json["ok"] and ctrl.wait_idle(10)
    jog_and_wait(c, ctrl, x=210, y=-20)  # right end, near the back: wrong corner
    assert c.post("/api/origin/set").json["ok"]
    time.sleep(0.4)
    fit = c.get("/api/paper").json["fit"]
    text = " ".join(fit["problems"])
    assert "RIGHT half" in text and "BACK half" in text and "$3 / $23" in text
    err = c.post("/api/paper/frame").json["error"]
    assert err.startswith("Can't trace the outline.") and ".;" not in err


def test_wizard_with_switches_at_right_and_front(client):
    """Layout since 11 Dec 2026: X homes right (+), Y homes front (-), Z up: $23=2."""
    c, ctrl = client
    ctrl.command("$23=2")
    ctrl.read_settings()
    assert c.post("/api/wizard/softlimits_off", json={"confirm": True}).json["ok"]
    w = c.post("/api/wizard/home").json["wizard"]
    assert w["home"] == pytest.approx([-1.0, -329.0, -1.0], abs=0.01)  # right end, front end, top
    jog_and_wait(c, ctrl, x=-205)  # to the left end
    jog_and_wait(c, ctrl, y=300)   # to the back end
    jog_and_wait(c, ctrl, z=-28)
    for axis in "XYZ":
        assert c.post("/api/wizard/mark", json={"axis": axis}).json["ok"]
    w = c.get("/api/wizard").json["wizard"]
    assert w["problems"] == [] and w["settings"] == {"130": 206, "131": 301, "132": 29}
    # Ruler check moves away from the switch: X towards minus now, Y towards plus.
    assert c.post("/api/wizard/testmove", json={"axis": "X", "distance": 5}).json["direction"] == "-"
    time.sleep(0.3)
    assert ctrl.wait_idle(10)
    assert c.post("/api/wizard/testmove", json={"axis": "Y", "distance": 5}).json["direction"] == "+"
