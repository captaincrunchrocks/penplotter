import shutil
import time

import pytest

from plotter import config
from plotter.jobs import PlotOptions, prepare_svg, safe_filename
from plotter.web.routes import create_app


def test_safe_filename():
    assert safe_filename("../../etc/passwd") == "passwd"
    assert safe_filename("my drawing (1).SVG") == "my_drawing_1.svg"


def test_prepare_svg(tmp_path, files):
    s = config.Settings()
    p = prepare_svg(files / "first_plot_star.svg", PlotOptions(page="a5_landscape"), s, {}, tmp_path)
    assert p.stats["strokes"] == 2
    gcode = (tmp_path / p.gcode_file).read_text().splitlines()
    assert gcode[1:4] == ["G21", "G90", "G54"]
    assert all(len(x) <= 80 for x in gcode)
    x0, y0, x1, y1 = p.stats["bounds"]
    assert x0 >= 10 - 1e-6 and y0 >= 10 - 1e-6 and x1 <= 200 + 1e-6 and y1 <= 138 + 1e-6


@pytest.fixture
def client(tmp_path, monkeypatch, files, sim):
    monkeypatch.setattr(config.Path, "home", lambda: tmp_path)
    from plotter.grbl.controller import Controller

    ctrl = Controller(lambda port: sim)
    ctrl.auto_reconnect = False
    app = create_app(ctrl, config.Settings(), simulated=True)
    c = app.test_client()
    yield c, ctrl, files
    ctrl.disconnect()


def test_web_flow(client):
    c, ctrl, files = client
    assert c.post("/api/connect", json={"port": "SIM"}).json["ok"]
    with open(files / "letter_F.svg", "rb") as fh:
        r = c.post("/api/upload", data={"file": (fh, "letter F.svg")}, content_type="multipart/form-data")
    assert r.json["name"] == "letter_F.svg"
    r = c.post("/api/prepare", json={"file": "letter_F.svg", "page": "a6_landscape"})
    assert r.json["ok"], r.json
    job_id = r.json["job"]["id"]
    for line in ("$130=220", "$131=330", "$132=32"):
        ctrl.command(line)
    ctrl.read_settings()
    ctrl.command("G53G0X-230Y-170Z-20")  # paper's front-left corner, pen touching
    ctrl.wait_idle(5)
    assert c.post("/api/origin/set").json["ok"]
    assert c.post("/api/penheight/set").json["ok"]
    r = c.post("/api/job/start", json={"id": job_id})
    assert r.json["ok"], r.json
    t = time.time()
    while ctrl.job.active and time.time() - t < 30:
        time.sleep(0.05)
    assert ctrl.job.state == "done"


def test_settings_write_needs_confirm(client):
    c, ctrl, _ = client
    c.post("/api/connect", json={"port": "SIM"})
    assert c.post("/api/command", json={"line": "$100=80"}).status_code == 428
    assert c.post("/api/command", json={"line": "$1=25", "confirm": False}).status_code == 428
    assert c.post("/api/grbl/setting", json={"key": 1, "value": 25, "confirm": True}).json["ok"] is False
    assert c.post("/api/grbl/defaults", json={}).status_code == 428


def test_apply_defaults_keeps_direction_and_homing(client):
    c, ctrl, _ = client
    c.post("/api/connect", json={"port": "SIM"})
    ctrl.command("$3=5")
    ctrl.command("$22=1")
    preview = c.get("/api/grbl/defaults").json
    keys = {ch["key"] for ch in preview["changes"]}
    assert 3 not in keys and 22 not in keys and 1 in keys
    r = c.post("/api/grbl/defaults", json={"confirm": True}).json
    assert r["ok"] and all(x["ok"] for x in r["results"])
    s = ctrl.read_settings()
    assert s[3] == 5 and s[22] == 1 and s[1] == 255 and s[100] == 80 and s[131] == 220


def test_out_of_envelope_job_refused(client):
    c, ctrl, files = client
    c.post("/api/connect", json={"port": "SIM"})
    for line in ("$130=220", "$131=330", "$132=32"):
        ctrl.command(line)
    ctrl.read_settings()
    shutil.copy(files / "first_plot_star.svg", config.data_dir() / "uploads" / "star.svg")
    job_id = c.post("/api/prepare", json={"file": "star.svg"}).json["job"]["id"]
    ctrl.command("$22=1")
    ctrl.read_settings()
    assert ctrl.home().ok
    ctrl.command("G53G0X-1Y-1Z-1")
    ctrl.wait_idle(5)
    ctrl.command("G10L20P1X0Y0Z0")  # origin near machine 0,0,0: the page is beyond the travel
    r = c.post("/api/job/start", json={"id": job_id})
    assert r.status_code == 400 and "outside the machine travel" in r.json["error"]


def test_envelope_is_advisory_without_homing(client):
    c, ctrl, files = client
    c.post("/api/connect", json={"port": "SIM"})
    shutil.copy(files / "first_plot_star.svg", config.data_dir() / "uploads" / "star.svg")
    r = c.post("/api/prepare", json={"file": "star.svg", "page": "a6_landscape"}).json
    assert r["envelope"]["checked"] is False and r["envelope"]["advisory"]


def test_apply_defaults_keeps_measured_travel_and_calibrated_steps(client):
    c, ctrl, _ = client
    c.post("/api/connect", json={"port": "SIM"})
    for line in ("$100=81.6", "$131=241", "$110=500", "$120=10"):
        ctrl.command(line)
    keys = {ch["key"] for ch in c.get("/api/grbl/defaults").json["changes"]}
    assert 100 not in keys and 131 not in keys  # measured: kept
    assert {101, 102, 130, 132, 110, 120} <= keys  # still factory: replaced
    assert c.post("/api/grbl/defaults", json={"confirm": True}).json["ok"]
    s = ctrl.read_settings()
    assert s[100] == 81.6 and s[131] == 241 and s[110] == 3000 and s[120] == 500


def test_delete_file_goes_to_trash_and_can_be_restored(client):
    c, ctrl, files = client
    uploads = config.data_dir() / "uploads"
    shutil.copy(files / "first_plot_star.svg", uploads / "star.svg")
    assert c.delete("/api/files/star.svg").json["ok"]
    assert "star.svg" not in [f["name"] for f in c.get("/api/files").json["files"]]
    assert c.post("/api/files/star.svg/restore").json["ok"]
    assert (uploads / "star.svg").is_file()
    assert c.post("/api/files/star.svg/restore").status_code == 404  # nothing left in the trash


def test_old_settings_switch_to_back_left_park(tmp_path):
    import json
    p = tmp_path / "settings.json"
    p.write_text(json.dumps({"park": "origin", "pen_up_z": 6}))
    s = config.load(p)
    assert s.park == "back_left" and s.pen_up_z == 6
    p.write_text(json.dumps({"park": "origin", "settings_rev": 1}))  # chosen after the update: kept
    assert config.load(p).park == "origin"
