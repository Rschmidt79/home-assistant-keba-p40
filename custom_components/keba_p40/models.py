"""Parse only KEBA fields and units confirmed by the authenticated audit."""

from __future__ import annotations

import math
import unicodedata
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from .api import ApiError
from .const import (
    ERROR_LOCATIONS,
    ERROR_NAMES,
    ERROR_SEVERITIES,
    ERROR_STATES,
    SESSION_STATES,
    STATES,
)


def number(value: Any, divisor: float = 1, *, signed: bool = False) -> float | None:
    """Missing/invalid measurements stay unknown, never zero fallbacks."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value) or (value < 0 and not signed):
        return None
    return value / divisor


def text(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def boolean(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None


def timestamp_ms(value: Any) -> datetime | None:
    seconds = number(value, 1000)
    if seconds is None:
        return None
    try:
        return datetime.fromtimestamp(seconds, UTC)
    except OverflowError, OSError, ValueError:
        return None


def config_pairs(body: Any) -> dict[str, str]:
    """KEBA returns configuration values as strings, including booleans."""
    if not isinstance(body, dict) or not isinstance(body.get("configs"), list):
        raise ApiError("Invalid configuration response")
    return {
        pair["key"]: pair["value"]
        for pair in body["configs"]
        if isinstance(pair, dict)
        and isinstance(pair.get("key"), str)
        and isinstance(pair.get("value"), str)
    }


def config_number(values: dict[str, str], key: str, divisor: float = 1) -> float | None:
    try:
        raw = float(values[key])
    except KeyError, ValueError:
        return None
    return number(raw, divisor)


def decode_error_code(raw: Any) -> tuple[str | None, dict[str, Any]]:
    """Decode v2Wallbox.errorCode into a stable name plus details.

    The REST schema only says "string"; the layout is the one KEBA documents for
    Modbus register 1006. Decimal and hexadecimal spellings are both accepted and
    the one with a valid location/severity/reserved layout wins. Anything else is
    reported as "unknown_error" with no guessed meaning.
    """
    if raw is None or isinstance(raw, bool):
        return ("no_error" if raw is None else None), {}
    if isinstance(raw, int):
        candidates = [raw]
    elif isinstance(raw, str):
        value = raw.strip()
        if len(value) > 20:
            return "unknown_error", {}
        if not value:
            return "no_error", {}
        candidates = []
        hexadecimal = value[2:] if value[:2].lower() == "0x" else value
        if value.isascii() and value.isdigit():
            candidates.append(int(value))
        try:
            candidates.append(int(hexadecimal, 16))
        except ValueError:
            pass
        if not candidates:
            # Unrecognised spelling: keep a short, harmless excerpt for diagnosis.
            safe = "".join(c for c in value if c.isascii() and (c.isalnum() or c in "_-"))
            return "unknown_error", ({"raw": safe} if safe else {})
    else:
        return None, {}
    if any(code == 0 for code in candidates):
        return "no_error", {}
    for code in candidates:
        location, severity = code >> 28, (code >> 24) & 0xF
        if (
            0 < code <= 0xFFFFFFFF
            and location in ERROR_LOCATIONS
            and severity in ERROR_SEVERITIES
            and (code >> 16) & 0xFF == 0
        ):
            specific = code & 0xFFFF
            return ERROR_NAMES.get((location, specific), "unknown_error"), {
                "code": code,
                "hex": f"0x{code:08X}",
                "location": ERROR_LOCATIONS[location],
                "severity": ERROR_SEVERITIES[severity],
                "specific_code": specific,
            }
    code = candidates[0]
    details = {"code": code, "hex": f"0x{code:X}"} if 0 < code <= 0xFFFFFFFF else {}
    return "unknown_error", details


@dataclass(frozen=True)
class P40Data:
    """Allowlisted normalized data; never credentials, JWT or raw auth state."""

    live: dict[str, Any] = field(default_factory=dict)
    session: dict[str, Any] = field(default_factory=dict)
    configuration: dict[str, Any] = field(default_factory=dict)
    device: dict[str, Any] = field(default_factory=dict)


def parse_wallbox(body: dict[str, Any]) -> dict[str, Any]:
    meter = body.get("meter") if isinstance(body.get("meter"), dict) else {}
    raw_state = body.get("state")
    state = raw_state if isinstance(raw_state, str) and raw_state in STATES else None
    result: dict[str, Any] = {
        "vehicle_plugged": boolean(body.get("vehiclePlugged")),
        "session_active": boolean(body.get("sessionActive")),
        "charging_state": state,
        # SessionActive/currentOffered/power alone cannot mean CHARGING.
        "charging": state == "CHARGING" if state else None,
        "error": state in ERROR_STATES if state else None,
        "active_power": number(meter.get("totalActivePower"), 1000),
        "current_offered": number(meter.get("currentOffered"), 1000),
        "maximum_current": number(body.get("maxCurrent"), 1000),
        "total_energy": number(meter.get("meterValue"), 1_000_000),
        "temperature": number(meter.get("temperature"), 100, signed=True),
        "power_factor": number(meter.get("totalPowerFactor"), 10),
        "model": text(body.get("model")),
        "baseio_firmware": text(body.get("firmwareVersion")),
        "meter_firmware": text(body.get("firmwareVersionMetering")),
        "safety_firmware": text(body.get("firmwareVersionSafety")),
        "authorization_enabled": boolean(body.get("authorizationEnabled")),
    }
    # Observed 2026-11-29 (package 1.5.1): the field is omitted while there is no
    # error. Without it, a known healthy state means "no_error" and an error state
    # means an error whose code was not delivered; an unknown state stays unknown.
    if "errorCode" in body:
        result["error_code"], result["error_details"] = decode_error_code(body["errorCode"])
    elif state:
        result["error_code"] = "unknown_error" if state in ERROR_STATES else "no_error"
        result["error_details"] = {}
    lines = meter.get("lines")
    if not isinstance(lines, list):
        lines = []
    for phase in ("L1", "L2", "L3"):
        line = next(
            (line for line in lines if isinstance(line, dict) and line.get("socketPhase") == phase),
            {},
        )
        result[f"current_{phase.lower()}"] = number(line.get("current"), 1000)
        result[f"voltage_{phase.lower()}"] = number(line.get("voltage"))
    return result


def parse_sessions(body: Any, serial: str) -> dict[str, Any]:
    if not isinstance(body, dict) or not isinstance(body.get("sessions"), list):
        raise ApiError("Invalid sessions response")
    records = [
        s
        for s in body["sessions"]
        if isinstance(s, dict)
        and s.get("wallboxSerialNumber") == serial
        and isinstance(s.get("status"), str)
        and s["status"] in SESSION_STATES
        and isinstance(s.get("id"), int)
        and not isinstance(s["id"], bool)
    ]
    if not records:
        return {}
    records.sort(key=lambda s: number(s.get("startDate")) or -1, reverse=True)
    # Prefer the open session; after closing expose the latest completed session.
    selected = next(
        (s for s in records if s["status"] != "CLOSED" and s.get("endDate") is None), records[0]
    )
    start = timestamp_ms(selected.get("startDate"))
    return {
        "session_id": selected["id"],
        "session_end_present": selected.get("endDate") is not None,
        "session_token_id": session_token_id(selected.get("tokenId")),
        "session_end_absent": selected.get("endDate") is None,
        "session_status": selected["status"],
        "session_start": start,
        "session_end": timestamp_ms(selected.get("endDate")),
        "session_duration": number(selected.get("duration"), 1000),
        # Audit confirmed rounded energyConsumedInKwh differs from exact energyConsumed.
        # A known reset timestamp is required for correct TOTAL statistics.
        "session_energy": number(selected.get("energyConsumed"), 1_000_000) if start else None,
    }


def session_token_id(value: Any) -> str | None:
    """Preserve opaque Token.id; reject missing/invalid HA state values."""
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > 255
        or value.casefold() in {"unknown", "unavailable"}
        or any(unicodedata.category(char) == "Cc" for char in value)
    ):
        return None
    return value
