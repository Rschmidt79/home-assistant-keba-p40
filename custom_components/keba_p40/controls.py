"""Documented control contracts. No automatic control or phase switching.

Pause is the one exception to "documented": see CONTROLS.md.
"""

from __future__ import annotations

import math
import time
from typing import Any

from homeassistant.exceptions import HomeAssistantError

from .api import ApiError, CannotConnect, ControlRefused, InvalidAuth, WrongDevice
from .diagnostics import safe_request

PROFILES_PATH = "/v2/profiles"
PROFILE_PATH = "/v2/profiles/chargepointmaxprofilezero"
WEEK = ("MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY")
DAYS = set(WEEK)


def validate_current(value: Any, maximum: float | None = 16) -> int:
    """Fail closed: 0 is not a pause API; range is 6..min(16, hardware)."""
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or maximum is None
        or not 6 <= value <= min(16, maximum)
        or round(value * 1000) != value * 1000
    ):
        raise ApiError("Charging current must be between 6 and the verified maximum (up to 16 A)")
    return round(value * 1000)


def profile_current(body: Any) -> float:
    """Only a simple, active, all-day level-zero CP maximum profile is editable.

    Accept absent/null or already-effective integer epoch-ms validFrom and
    absent/null numberOfPhases, as observed in the commissioned device profile.
    Reject expiry, future starts, schedules, Tx profiles and explicit phases.
    Parsing does not mutate the profile; control changes only the current item.
    """
    if not isinstance(body, dict):
        raise ApiError("Invalid charging profile response")
    valid_from = body.get("validFrom")
    valid_from_ok = valid_from is None or (
        type(valid_from) is int and 0 <= valid_from <= time.time() * 1000
    )
    items = body.get("items")
    if (
        not isinstance(body.get("name"), str)
        or not body["name"]
        or body.get("profilePurpose") != "CHARGE_POINT_MAX_PROFILE"
        or type(body.get("socketNumber")) is not int
        or body.get("socketNumber") != 0
        or type(body.get("stackLevel", 0)) is not int
        or body.get("stackLevel", 0) != 0
        or body.get("active", True) is not True
        or body.get("relative", False) is not False
        or not valid_from_ok
        or body.get("validTo") is not None
        or not isinstance(items, list)
        or len(items) != 1
    ):
        raise ApiError("Charging profile is not a simple editable baseline")
    item = items[0]
    if (
        not isinstance(item, dict)
        or item.get("startTime") != "00:00:00"
        or item.get("stopTime") != "24:00:00"
        or not isinstance(item.get("daysOfWeek"), list)
        or not all(isinstance(day, str) for day in item["daysOfWeek"])
        or set(item["daysOfWeek"]) != DAYS
        or item.get("numberOfPhases") is not None
    ):
        raise ApiError("Scheduled or phase-specific profile cannot be changed")
    value = item.get("maxCurrentOffered")
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ApiError("Invalid profile current")
    return value / 1000


async def require_no_charge_point_profile(api) -> None:
    """Creating must never replace or compete with a profile someone else made."""
    try:
        await api.get(PROFILE_PATH)
    except ApiError as err:
        if err.status != 404:
            raise
    else:
        raise ControlRefused("a baseline profile already exists")
    # A backend may manage the charger with another name or stack level.
    body = await api.get(PROFILES_PATH)
    profiles = body.get("profiles") if isinstance(body, dict) else None
    if not isinstance(profiles, list) or not all(
        isinstance(profile, dict) and isinstance(profile.get("profilePurpose"), str)
        for profile in profiles
    ):
        raise ApiError("Invalid profile list response")
    if any(profile["profilePurpose"] == "CHARGE_POINT_MAX_PROFILE" for profile in profiles):
        raise ControlRefused("another charge point maximum profile exists, possibly from OCPP")


async def execute_control(coordinator, action: str, current: float | None) -> None:
    """Accepted command is followed by physical reads; never cache a wish."""
    api, serial = coordinator.api, coordinator.serial
    coordinator.last_control.update(phase="preflight")
    api.last_request = {}
    api.control_result = {}
    try:
        if not coordinator.last_update_success:
            raise ApiError("P40 state is unavailable")
        if action in ("current", "pause", "create_profile"):
            # Pause = the same baseline profile with 0 mA offered. The session is
            # expected to stay open (SUSPENDED); writing a 6..16 A limit resumes.
            maximum = coordinator.data.live.get("maximum_current")
            if action == "pause":
                ma = 0
            elif action == "create_profile":
                # Highest value the limit entity supports, never a remembered wish.
                ma = validate_current(None if maximum is None else min(16, maximum), maximum)
            else:
                ma = validate_current(current, maximum)
            # Baseline is charge-point-wide: require exactly this one wallbox.
            boxes = await api.get("/v2/wallboxes")
            if (
                not isinstance(boxes, dict)
                or not isinstance(boxes.get("wallboxes"), list)
                or len(boxes["wallboxes"]) != 1
                or boxes["wallboxes"][0].get("serialNumber") != serial
            ):
                raise ApiError("Current control requires a single-wallbox installation")
            if action == "create_profile":
                await require_no_charge_point_profile(api)
                # No numberOfPhases: KEBA then issues no phase toggle.
                item = {
                    "startTime": "00:00:00",
                    "stopTime": "24:00:00",
                    "daysOfWeek": list(WEEK),
                }
            else:
                existing = await api.get(PROFILE_PATH)
                profile_current(existing)
                item = dict(existing["items"][0])
            item["maxCurrentOffered"] = ma
            await api.control(PROFILE_PATH, {"profileItems": [item]})
            confirmed = profile_current(await api.get(PROFILE_PATH))
            if confirmed != ma / 1000:
                raise ApiError("Physical profile does not confirm requested limit")
            coordinator._config_due = 0
        elif action in ("start", "stop"):
            await api.control(f"/v2/wallboxes/{serial}/{action}-charging")
        elif action in ("enable", "disable"):
            await api.control(
                f"/v2/wallboxes/{serial}/change-availability",
                {"available": action == "enable"},
            )
        else:
            raise ApiError("Unsupported control")
        coordinator.last_control.update(
            outcome="accepted",
            **safe_request(getattr(api, "last_request", {})),
            write_attempted=getattr(api, "control_result", {}).get("write_attempted") is True,
            accepted=getattr(api, "control_result", {}).get("accepted") is True,
        )
    except ApiError as err:
        # Allowlisted classes and integer HTTP status only; NEVER exception text.
        kind = {
            CannotConnect: "transport",
            InvalidAuth: "authentication",
            WrongDevice: "identity",
            ControlRefused: "refused",
            ApiError: "protocol",
        }.get(type(err), "protocol")
        status = err.status if type(err.status) is int and 100 <= err.status <= 599 else None
        diagnostic = safe_request(getattr(api, "last_request", {}))
        if diagnostic["phase"] == "unknown":
            diagnostic["phase"] = "preflight"
        if status is not None:
            diagnostic["status"] = status
        elif (
            kind == "protocol"
            and diagnostic.get("status") in (200, 202)
            and diagnostic["subtype"] == "http"
        ):
            diagnostic["subtype"] = "schema"
        receipt = getattr(api, "control_result", {})
        sent, accepted = receipt.get("write_attempted") is True, receipt.get("accepted") is True
        outcome = (
            "feedback_failed"
            if accepted
            else (
                "failed_before_write"
                if not sent
                else (
                    "rejected"
                    if diagnostic.get("status") is not None and diagnostic["status"] >= 400
                    else "uncertain"
                )
            )
        )
        coordinator.last_control.update(
            outcome=outcome, **diagnostic, write_attempted=sent, accepted=accepted
        )
        detail = f"{kind}; HTTP {status}" if status is not None else kind
        detail += f"; phase={diagnostic['phase']}; subtype={diagnostic['subtype']}"
        if diagnostic["elapsed_ms"] is not None:
            detail += f"; elapsed_ms={diagnostic['elapsed_ms']}"
        if isinstance(err, ControlRefused):
            # The only exception text ever shown: a fixed literal from this module.
            raise HomeAssistantError(f"KEBA control refused: {err}; nothing was changed") from None
        raise HomeAssistantError(
            f"KEBA control failed ({detail}); inspect refreshed physical state"
        ) from None
