import math
from datetime import UTC, datetime

import pytest

from custom_components.keba_p40.api import ApiError
from custom_components.keba_p40.models import (
    boolean,
    config_number,
    config_pairs,
    number,
    parse_sessions,
    parse_wallbox,
    timestamp_ms,
)


def test_real_response_scaling_and_semantics(payloads):
    w = parse_wallbox(payloads["wallbox"])
    assert w["vehicle_plugged"] is True
    assert w["session_active"] is True
    assert w["charging"] is False
    assert w["charging_state"] == "READY_FOR_CHARGING"
    assert w["active_power"] == 0
    assert w["current_offered"] == 16
    assert [w[f"current_l{i}"] for i in (1, 2, 3)] == [0.005, 0.004, 0.005]
    assert [w[f"voltage_l{i}"] for i in (1, 2, 3)] == [231, 233, 234]
    assert w["total_energy"] == 123.4567
    assert w["temperature"] == 31.10
    assert w["power_factor"] == 0
    assert w["baseio_firmware"] == "5.0.1"
    assert w["authorization_enabled"] is False
    assert w["error"] is False


def test_precise_session_energy_timestamps_duration(payloads):
    session = parse_sessions(payloads["sessions"], "12345678")
    assert session["session_energy"] == 15.1234
    assert session["session_energy"] != payloads["sessions"]["sessions"][0]["energyConsumedInKwh"]
    assert session["session_start"] == datetime(2026, 1, 5, 9, 12, 13, 728000, UTC)
    assert session["session_end"] is None
    assert session["session_duration"] == 7200.0
    assert session["session_status"] == "BLOCKED"


def test_closed_session_and_other_device_filtered(payloads):
    payloads["sessions"]["sessions"][0]["wallboxSerialNumber"] = "another-device"
    s = parse_sessions(payloads["sessions"], "12345678")
    assert s["session_status"] == "CLOSED"
    assert (s["session_end"] - s["session_start"]).total_seconds() == s["session_duration"]
    assert parse_sessions({"sessions": []}, "12345678") == {}


def test_missing_fields_do_not_become_zero():
    w = parse_wallbox({})
    assert w["active_power"] is None
    assert w["charging"] is None
    assert w["current_l1"] is None
    assert boolean("false") is None
    assert number(True) is None
    assert number(float("nan")) is None
    assert number(math.inf) is None
    assert timestamp_ms("1767604333728") is None
    assert timestamp_ms(10**30) is None
    assert config_number({}, "unknown") is None
    assert config_number({"x": "invalid"}, "x") is None
    with pytest.raises(ApiError):
        config_pairs({"configs": "wrong"})
    with pytest.raises(ApiError):
        parse_sessions({}, "12345678")


def test_energy_requires_real_session_reset_timestamp():
    s = parse_sessions(
        {
            "sessions": [
                {
                    "id": 1,
                    "wallboxSerialNumber": "12345678",
                    "status": "BLOCKED",
                    "energyConsumed": 100,
                }
            ]
        },
        "12345678",
    )
    assert s["session_energy"] is None


@pytest.mark.parametrize(
    "state,charging,error",
    [
        ("CHARGING", True, False),
        ("SUSPENDED", False, False),
        ("DEGRADED", False, True),
        ("UNRECOVERABLE_ERROR", False, True),
        ("UNAVAILABLE", False, False),
        ("not-documented", None, None),
    ],
)
def test_charging_uses_state_not_session_or_pwm(state, charging, error):
    w = parse_wallbox(
        {
            "state": state,
            "sessionActive": True,
            "meter": {"currentOffered": 16000, "totalActivePower": 0},
        }
    )
    assert w["charging"] is charging
    assert w["error"] is error


def test_malformed_enum_and_negative_celsius_are_handled():
    assert parse_wallbox({"state": {"invalid": True}})["charging"] is None
    assert parse_wallbox({"meter": {"temperature": -500}})["temperature"] == -5
    assert (
        parse_sessions(
            {"sessions": [{"status": [], "wallboxSerialNumber": "12345678"}]}, "12345678"
        )
        == {}
    )


@pytest.mark.parametrize("token", ["00Ab12", "00000000", "A-token-id"])
def test_session_token_is_opaque(payloads, token):
    payloads["sessions"]["sessions"][0]["tokenId"] = token
    assert parse_sessions(payloads["sessions"], "12345678")["session_token_id"] == token


@pytest.mark.parametrize(
    "token",
    [None, "", "  ", True, 123, {}, [], "x" * 256, "ab\ncd", "ab\x7f", "unknown", "unavailable"],
)
def test_invalid_session_token_unavailable(payloads, token):
    payloads["sessions"]["sessions"][0]["tokenId"] = token
    assert parse_sessions(payloads["sessions"], "12345678")["session_token_id"] is None


def test_session_token_never_falls_back_to_previous_session(payloads):
    records = payloads["sessions"]["sessions"]
    records[0].pop("tokenId", None)
    records[1]["tokenId"] = "OLD-SYNTHETIC-TAG"
    assert parse_sessions(payloads["sessions"], "12345678")["session_token_id"] is None
    records[0]["tokenId"] = "NEW-SYNTHETIC-TAG"
    assert (
        parse_sessions(payloads["sessions"], "12345678")["session_token_id"] == "NEW-SYNTHETIC-TAG"
    )


def test_malformed_session_end_is_not_an_open_session(payloads):
    payloads["sessions"]["sessions"][0]["endDate"] = "bad-date"
    session = parse_sessions(payloads["sessions"], "12345678")
    assert session["session_end"] is None
    assert session["session_end_absent"] is False


@pytest.mark.parametrize(
    ("raw", "name", "location", "severity"),
    [
        (822083586, "ground_failure", "safety", "normal"),
        ("822083586", "ground_failure", "safety", "normal"),
        ("0x32000002", "ground_failure", "safety", "system"),
        ("33000005", "ev_communication_error", "safety", "critical"),
        ("285212675", "connector_lock_failure", "baseio", "normal"),
        ("0x22000002", "power_meter_failure", "metering", "system"),
        ("0x11000004", "high_temperature", "baseio", "normal"),
        ("0x1100FFFF", "unknown_error", "baseio", "normal"),
    ],
)
def test_error_code_decoding(raw, name, location, severity):
    from custom_components.keba_p40.models import decode_error_code

    state, details = decode_error_code(raw)
    assert state == name
    assert details["location"] == location and details["severity"] == severity
    assert details["hex"].startswith("0x") and details["code"] == int(details["hex"], 16)


@pytest.mark.parametrize("raw", [None, "", "  ", "0", 0, "0x0", "00000000"])
def test_error_code_absent_means_no_error(raw):
    from custom_components.keba_p40.models import decode_error_code

    assert decode_error_code(raw) == ("no_error", {})


def test_error_code_unknown_shapes_are_never_guessed(payloads):
    from custom_components.keba_p40.const import ERROR_STATES_TEXT
    from custom_components.keba_p40.models import decode_error_code

    assert decode_error_code("NO_ERROR!") == ("unknown_error", {"raw": "NO_ERROR"})
    assert decode_error_code("x" * 21) == ("unknown_error", {})
    assert decode_error_code("0x41000001")[0] == "unknown_error"  # location 4 is undocumented
    assert decode_error_code("0x11010001")[0] == "unknown_error"  # reserved byte set
    assert decode_error_code(True) == (None, {})
    assert decode_error_code(["x"]) == (None, {})
    for raw in ("0x31000002", "junk", None):
        assert decode_error_code(raw)[0] in ERROR_STATES_TEXT
    # A body without the field stays unknown; with it the sensor gets a value.
    body = dict(payloads["wallbox"])
    body.pop("errorCode", None)
    # The charger omits the field while healthy; the state decides what that means.
    assert parse_wallbox(body)["error_code"] == "no_error"
    assert parse_wallbox({**body, "state": "DEGRADED"})["error_code"] == "unknown_error"
    assert "error_code" not in parse_wallbox({**body, "state": "NOT_A_STATE"})
    assert parse_wallbox({**body, "errorCode": None})["error_code"] == "no_error"
    parsed = parse_wallbox({**body, "errorCode": "0x31000002"})
    assert parsed["error_code"] == "ground_failure"
    assert parsed["error_details"]["severity"] == "normal"
