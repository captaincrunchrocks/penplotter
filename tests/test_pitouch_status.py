import json
import time

from plotter.pitouch_status import StatusWriter, status_from, write_status


def test_write_is_atomic_and_safe(tmp_path):
    assert write_status("x", {"a": 1}, str(tmp_path))
    assert json.loads((tmp_path / "x.json").read_text()) == {"a": 1}
    assert [p.name for p in tmp_path.iterdir()] == ["x.json"]
    assert not write_status("big", {"a": "y" * 20000}, str(tmp_path))
    blocker = tmp_path / "file"
    blocker.write_text("")
    assert not write_status("x", {"a": 1}, str(blocker / "sub"))  # False, no exception


def snap(**kw):
    base = {"connected": True, "connecting": False, "port": "COM5", "state": "Idle", "homed": True,
            "alarm": None, "needs_reset": False, "last_error": None, "job": None}
    base.update(kw)
    return base


def test_states():
    assert status_from(snap())["state"] == "idle"
    assert status_from(snap(connected=False))["state"] == "offline"
    assert status_from(snap(connected=False, connecting=True))["state"] == "connecting"
    assert status_from(snap(state="Home"))["state"] == "homing"
    assert status_from(snap(state="Jog"))["state"] == "busy"
    s = status_from(snap(state="Alarm", alarm={"code": 9, "text": "Homing fail"}))
    assert s["state"] == "alarm" and s["last_error"] == "ALARM 9: Homing fail"
    assert status_from(snap(), closed=True)["state"] == "closed"
    assert status_from(snap(), simulated=True)["device"] == "A5 pen plotter (simulator)"


def test_job_progress():
    job = {"name": "cat.svg", "state": "running", "progress": 0.25, "elapsed_s": 60.4, "estimate_s": 400.0,
           "message": ""}
    s = status_from(snap(state="Run", job=job))
    assert s["state"] == "plotting"
    assert s["job"] == {"name": "cat.svg", "progress": 25.0, "elapsed_s": 60, "estimate_s": 400,
                        "remaining_s": 300}
    s = status_from(snap(state="Hold:0", job=dict(job, state="paused", estimate_s=None)))
    assert s["state"] == "paused" and s["job"]["remaining_s"] == 181
    s = status_from(snap(job=dict(job, state="stopped", message="Stopped by user")))
    assert s["state"] == "idle" and s["job"] is None and s["message"] == "Stopped by user"


def test_writer_with_simulator(ctrl, tmp_path):
    w = StatusWriter(ctrl, simulated=True, directory=str(tmp_path), every=0.05).start()
    f = tmp_path / "plotter.json"
    t0 = time.time()
    while not f.exists() and time.time() - t0 < 3:
        time.sleep(0.02)
    data = json.loads(f.read_text())
    assert data["connected"] and data["kind"] == "plotter" and data["port"] == "SIM"
    w.stop()
    assert json.loads(f.read_text())["state"] == "closed"
