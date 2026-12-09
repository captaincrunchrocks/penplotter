from plotter.config import GRBL_SETTINGS_FILE
from plotter.grbl.messages import alarm_text, describe, error_text
from plotter.grbl.status import parse_setting_line, parse_settings_file, parse_status


def test_parse_full_report():
    r = parse_status("<Hold:0|MPos:-10.000,-20.500,-1.000|Bf:15,128|FS:0,0|Pn:XZ|WCO:-200.000,-150.000,-20.000>")
    assert r.state == "Hold" and r.substate == 0
    assert r.mpos == (-10.0, -20.5, -1.0)
    assert r.wco == (-200.0, -150.0, -20.0)
    assert (r.planner_free, r.rx_free) == (15, 128)
    assert r.pins == "XZ"


def test_parse_wpos_and_overrides():
    r = parse_status("<Run|WPos:1.000,2.000,3.000|FS:1000,0|Ov:100,100,100>")
    assert r.state == "Run" and r.wpos == (1.0, 2.0, 3.0) and r.mpos is None
    assert r.overrides == (100, 100, 100) and r.feed == 1000


def test_not_a_report():
    assert parse_status("ok") is None
    assert parse_status("[MSG:x]") is None


def test_malformed_field_is_skipped():
    r = parse_status("<Idle|MPos:a,b,c|Bf:15,128>")
    assert r.state == "Idle" and r.mpos is None and r.planner_free == 15


def test_error_and_alarm_text():
    assert "Home" in error_text(9) or "unlock" in error_text(9)
    assert "pull-off" in alarm_text(8)
    assert describe("error:22").startswith("Feed rate")
    assert describe("ALARM:3").startswith("Reset while moving")
    assert describe("ok") is None
    assert "Unknown" in error_text(999)


def test_settings_lines():
    assert parse_setting_line("$100=80.000") == (100, 80.0)
    assert parse_setting_line("$0=10 (step pulse, usec)") == (0, 10.0)
    assert parse_setting_line("ok") is None


def test_repo_settings_file_is_safe():
    rows = dict(parse_settings_file(GRBL_SETTINGS_FILE.read_text()))
    assert rows[1] == "255", "$1 must be 255: the pen slide drops otherwise"
    assert rows[100] == "80.000" and rows[101] == "80.000" and rows[102] == "50.930"
    assert (rows[130], rows[131], rows[132]) == ("220.000", "330.000", "32.000")
    assert rows[10] == "3"
    assert rows[32] == "0"
