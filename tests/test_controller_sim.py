"""Controller + simulated GRBL. Never touches real hardware."""

import time

import pytest

from plotter.grbl.controller import GrblError, clean_line


def wait_job(job, timeout=30):
    t = time.time()
    while job.active and time.time() - t < timeout:
        time.sleep(0.02)
    return job


def test_connect_reads_banner_and_settings(ctrl):
    assert ctrl.connected
    assert ctrl.banner.startswith("Grbl 1.1h")
    assert 130 in ctrl.grbl_settings


def test_alarm_at_boot_when_homing_enabled(sim, ctrl):
    assert ctrl.command("$22=1").ok
    ctrl.disconnect()
    ctrl.connect("SIM")  # re-open = power-up reset of the Uno
    assert ctrl.wait_status(lambda s: s.state == "Alarm", 2)
    assert ctrl.command("G0X1").error == 9  # G-code locked
    with pytest.raises(GrblError):
        ctrl.start_job("x", ["G0X1"])


def test_homing_gives_negative_machine_coordinates(sim, ctrl):
    for line in ("$22=1", "$23=1", "$27=1", "$130=220", "$131=330", "$132=32"):
        assert ctrl.command(line).ok
    ctrl.read_settings()
    assert ctrl.home().ok and ctrl.homed
    ctrl.wait_status(lambda s: True, 1)
    x, y, z = ctrl.mpos
    assert x == pytest.approx(-219) and y == pytest.approx(-1) and z == pytest.approx(-1)


def test_streaming_never_overflows_rx_buffer(sim, ctrl):
    lines = ["G21", "G90", "G0Z5"] + [f"G1X{i % 97}.125Y{(i * 7) % 61}.375F6000" for i in range(600)] + ["G0X0Y0"]
    job = wait_job(ctrl.start_job("stress", lines))
    assert job.state == "done", job.message
    assert job.acked == job.total
    assert ctrl.max_inflight_seen <= 127
    assert sim.overflow_bytes == 0
    assert sim.lines_received[-len(lines):] == [clean_line(x) for x in lines]


def test_comments_and_blank_lines_are_not_sent(sim, ctrl):
    job = wait_job(ctrl.start_job("c", ["(title)", "", "G21 ; mm", "G0 X1 (move)"]))
    assert job.state == "done"
    assert sim.lines_received[-2:] == ["G21", "G0X1"]


def test_job_end_position(ctrl):
    ctrl.command("G10L20P1X0Y0Z0")
    job = wait_job(ctrl.start_job("sq", ["G90", "G1X10Y0F3000", "G1X10Y10", "G1X3Y7"]))
    assert job.state == "done"
    ctrl.wait_status(lambda s: True, 1)
    assert ctrl.wpos[0] == pytest.approx(3) and ctrl.wpos[1] == pytest.approx(7)


def test_safe_stop_keeps_position_and_lifts_pen(sim, ctrl):
    sim.speed = 5.0
    ctrl.command("G10L20P1X0Y0Z0")
    job = ctrl.start_job("long", ["G90", "G1Z-0.5F500", "G1X200F600", "G1Y100"])
    assert ctrl.wait_status(lambda s: s.state == "Run" and s.mpos[0] > 2, 10)
    summary = ctrl.safe_stop()
    assert "hold complete" in summary and "pen up" in summary
    assert job.state == "stopped"
    assert ctrl.state == "Idle"  # no ALARM: position kept
    ctrl.wait_idle(5)
    assert ctrl.wpos[2] == pytest.approx(5.0)
    assert 0 < ctrl.wpos[0] < 200


def test_raw_reset_during_motion_loses_position(sim, ctrl):
    sim.speed = 5.0
    ctrl.start_job("long", ["G1X200F600"])
    assert ctrl.wait_status(lambda s: s.state == "Run", 5)
    ctrl.realtime(b"\x18")
    assert ctrl.wait_status(lambda s: s.state == "Alarm", 2)
    assert ctrl.job.state == "stopped" or ctrl.job.state == "failed"


def test_error_during_job_stops_it(sim, ctrl):
    job = wait_job(ctrl.start_job("bad", ["G21", "G1X1F1000", "G99", "G1X50", "G1X60"]))
    time.sleep(0.3)
    assert job.state == "failed"
    assert "error 20" in job.message


def test_pause_resume(sim, ctrl):
    sim.speed = 5.0
    job = ctrl.start_job("p", ["G1X30F1200"])
    assert ctrl.wait_status(lambda s: s.state == "Run", 5)
    ctrl.pause()
    assert ctrl.wait_status(lambda s: s.state == "Hold" and s.substate == 0, 5)
    ctrl.resume()
    sim.speed = 200.0
    assert wait_job(job).state == "done"


def test_jog_and_cancel(sim, ctrl):
    sim.speed = 2.0
    assert ctrl.jog(dx=100, feed=600).ok
    assert ctrl.wait_status(lambda s: s.state == "Jog", 3)
    ctrl.jog_cancel()
    assert ctrl.wait_status(lambda s: s.state == "Idle", 3)
    assert 0 < ctrl.mpos[0] < 100


def test_soft_limit_rejects_jog(sim, ctrl):
    for line in ("$22=1", "$20=1", "$23=1", "$130=220", "$131=330", "$132=32"):
        ctrl.command(line)
    ctrl.read_settings()
    ctrl.home()
    reply = ctrl.jog(dy=50, feed=1000, clamp=False)  # Y homes at the back (-1): +50 is past 0
    assert reply.error == 15


def test_jog_past_soft_limit_stops_at_the_limit(sim, ctrl):
    sim.speed = 50.0
    for line in ("$22=1", "$20=1", "$23=1", "$130=220", "$131=330", "$132=32"):
        ctrl.command(line)
    ctrl.read_settings()
    ctrl.home()
    reply = ctrl.jog(dy=50, feed=1000)  # clamped: moves the last 1 mm to the limit
    assert reply.ok and "limit" in reply.text
    assert ctrl.wait_status(lambda s: s.state == "Idle" and s.mpos and s.mpos[1] > -0.1, 5)
    assert not ctrl.jog(dy=10, feed=1000).ok  # already there: refused by the app, nothing sent
    reply = ctrl.jog(dx=-10, feed=1000)  # X homed at the left (-219): -10 is past -220
    assert reply.ok and "limit" in reply.text


def test_connection_loss_fails_job(sim, ctrl):
    sim.speed = 2.0
    job = ctrl.start_job("l", ["G1X100F600"])
    assert ctrl.wait_status(lambda s: s.state == "Run", 5)
    sim.close()  # cable pulled
    t = time.time()
    while job.active and time.time() - t < 5:
        time.sleep(0.05)
    assert job.state == "failed"
    assert not ctrl.connected


def test_auto_reconnect(sim, ctrl):
    ctrl.auto_reconnect = True
    ctrl._user_disconnect = False
    sim.close()
    t = time.time()
    while ctrl.connected and time.time() - t < 3:
        time.sleep(0.05)
    assert not ctrl.connected
    t = time.time()
    while not ctrl.connected and time.time() - t < 8:
        time.sleep(0.1)
    assert ctrl.connected


def test_command_refused_during_job(sim, ctrl):
    sim.speed = 2.0
    ctrl.start_job("j", ["G1X100F600"])
    with pytest.raises(GrblError):
        ctrl.command("$$")
    ctrl.safe_stop()


def test_job_parks_pen_top_back_left(sim, ctrl):
    from plotter.geometry.gcode import EmitOptions, emit, park_machine_xyz
    for line in ("$22=1", "$20=1", "$23=2", "$27=1", "$130=330", "$131=220", "$132=32"):
        assert ctrl.command(line).ok
    ctrl.read_settings()
    assert ctrl.home().ok and ctrl.homed
    ctrl.command("G0X-250Y-200Z-20")
    # Wait until the setup move has really ended (slow CI runners): Idle AND at the target
    t = time.time()
    while not (ctrl.state == "Idle" and ctrl.mpos == pytest.approx((-250, -200, -20))) and time.time() - t < 15:
        ctrl.wait_status(lambda s: True, 0.5)
    assert ctrl.state == "Idle"
    ctrl.command("G10L20P1X0Y0Z0")  # paper corner here, pen touching
    pm = park_machine_xyz(ctrl.grbl_settings)
    lines = emit([[(0, 0), (20, 0), (20, 20)]], EmitOptions(pen_up_z=5, park="back_left", page_h=210, park_machine=pm))
    job = wait_job(ctrl.start_job("park", lines))
    assert job.state == "done", job.message
    assert ctrl.wait_status(lambda s: s.state == "Idle", 15)
    x, y, z = ctrl.mpos
    assert (x, y, z) == (pytest.approx(-328), pytest.approx(-2), pytest.approx(-2))  # left, back, top
