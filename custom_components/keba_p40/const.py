"""Constants for the read-only KEBA P40 integration."""

DOMAIN = "keba_p40"
DEFAULT_PORT = 8443
CONF_FINGERPRINT = "certificate_sha256"
LIVE_INTERVAL = 5
SESSION_INTERVAL = 20
CONFIG_INTERVAL = 120
STATIC_INTERVAL = 21600
STATES = frozenset(
    {
        "CHARGING",
        "IDLE",
        "READY_FOR_CHARGING",
        "RECOVER_FROM_ERROR",
        "INSTALLER_MODE",
        "SUSPENDED",
        "TOKEN_PROGRAMMING_MODE",
        "UNRECOVERABLE_ERROR",
        "UNAVAILABLE",
        "OFFLINE",
        "DEGRADED",
    }
)
ERROR_STATES = frozenset({"RECOVER_FROM_ERROR", "UNRECOVERABLE_ERROR", "DEGRADED"})
SESSION_STATES = frozenset({"INITIATED", "PWM_CHARGING", "BLOCKED", "CLOSED"})

# REST v2Wallbox.errorCode uses the layout KEBA documents for Modbus register 1006
# (Modbus TCP Programmers Guide V1.04): 0x | location | severity | 00 | specific code.
ERROR_LOCATIONS = {1: "baseio", 2: "metering", 3: "safety"}
ERROR_SEVERITIES = {1: "normal", 2: "system", 3: "critical"}
ERROR_NAMES = {
    (1, 1): "internal_error",
    (1, 2): "overcurrent",
    (1, 3): "connector_lock_failure",
    (1, 4): "high_temperature",
    (1, 5): "power_meter_frozen",
    (1, 6): "session_inconsistency",
    (2, 1): "internal_error",
    (2, 2): "power_meter_failure",
    (3, 1): "internal_error",
    (3, 2): "ground_failure",
    (3, 3): "power_switch_failure",
    (3, 4): "high_temperature",
    (3, 5): "ev_communication_error",
}
ERROR_STATES_TEXT = ("no_error", "unknown_error", *sorted(set(ERROR_NAMES.values())))
