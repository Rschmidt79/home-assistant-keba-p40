"""Read-only P40 sensors with audited units and reset semantics."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfEnergy,
    UnitOfPower,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import P40ConfigEntry
from .const import ERROR_STATES_TEXT
from .entity import P40Entity

PARALLEL_UPDATES = 0


def measurement(key, name, device_class, unit, *, category=None):
    return SensorEntityDescription(
        key=key,
        name=name,
        device_class=device_class,
        native_unit_of_measurement=unit,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=category,
    )


SENSORS = (
    SensorEntityDescription(
        key="control_result", name="Control result", entity_category=EntityCategory.DIAGNOSTIC
    ),
    SensorEntityDescription(key="charging_state", name="Charging state"),
    SensorEntityDescription(
        key="error_code",
        name="Error code",
        device_class=SensorDeviceClass.ENUM,
        options=list(ERROR_STATES_TEXT),
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(key="session_status", name="Session status"),
    SensorEntityDescription(
        key="session_token_id",
        name="Session token ID",
        icon="mdi:card-account-details-outline",
        # RFID tag IDs authorize charging; as a state they reach history, the
        # logbook and the recorder database, so users must opt in.
        entity_registry_enabled_default=False,
    ),
    measurement("active_power", "Active power", SensorDeviceClass.POWER, UnitOfPower.WATT),
    *(
        measurement(
            f"current_l{i}",
            f"Current L{i}",
            SensorDeviceClass.CURRENT,
            UnitOfElectricCurrent.AMPERE,
        )
        for i in (1, 2, 3)
    ),
    *(
        measurement(
            f"voltage_l{i}",
            f"Voltage L{i}",
            SensorDeviceClass.VOLTAGE,
            UnitOfElectricPotential.VOLT,
        )
        for i in (1, 2, 3)
    ),
    measurement(
        "current_offered",
        "Current offered",
        SensorDeviceClass.CURRENT,
        UnitOfElectricCurrent.AMPERE,
    ),
    measurement(
        "maximum_current",
        "Maximum current",
        SensorDeviceClass.CURRENT,
        UnitOfElectricCurrent.AMPERE,
    ),
    SensorEntityDescription(
        key="total_energy",
        name="Total energy",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SensorStateClass.TOTAL_INCREASING,
    ),
    SensorEntityDescription(
        key="session_energy",
        name="Session energy",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SensorStateClass.TOTAL,
    ),
    measurement(
        "temperature", "Temperature", SensorDeviceClass.TEMPERATURE, UnitOfTemperature.CELSIUS
    ),
    measurement("power_factor", "Power factor", SensorDeviceClass.POWER_FACTOR, PERCENTAGE),
    SensorEntityDescription(
        key="session_start", name="Session start", device_class=SensorDeviceClass.TIMESTAMP
    ),
    SensorEntityDescription(
        key="session_end", name="Session end", device_class=SensorDeviceClass.TIMESTAMP
    ),
    measurement(
        "session_duration", "Session duration", SensorDeviceClass.DURATION, UnitOfTime.SECONDS
    ),
    *(
        SensorEntityDescription(key=key, name=name, entity_category=EntityCategory.DIAGNOSTIC)
        for key, name in (
            ("model", "Model"),
            ("serial", "Serial number"),
            ("package_version", "Package version"),
            ("baseio_firmware", "BaseIO firmware"),
            ("meter_firmware", "Meter firmware"),
            ("safety_firmware", "Safety firmware"),
            ("api_version", "API version"),
            ("rest_alias", "REST alias"),
        )
    ),
    measurement(
        "failsafe_current",
        "Failsafe current",
        SensorDeviceClass.CURRENT,
        UnitOfElectricCurrent.AMPERE,
        category=EntityCategory.DIAGNOSTIC,
    ),
    measurement(
        "failsafe_timeout",
        "Failsafe timeout",
        SensorDeviceClass.DURATION,
        UnitOfTime.SECONDS,
        category=EntityCategory.DIAGNOSTIC,
    ),
)


SENSORS = tuple(
    replace(description, name=None, translation_key=description.key) for description in SENSORS
)


async def async_setup_entry(
    hass, entry: P40ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities(P40Sensor(entry.runtime_data, description) for description in SENSORS)


class P40Sensor(P40Entity, SensorEntity):
    """Missing/API-failed values are unavailable, not synthetic zero."""

    def __init__(self, coordinator, description: SensorEntityDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        if self._key in {"total_energy", "control_result"}:
            self.async_on_remove(
                self.coordinator.async_add_meter_listener(self.async_write_ha_state)
            )

    @property
    def native_value(self):
        if self._key == "control_result":
            return self.coordinator.last_control.get("outcome", "none")
        return self.data_value()

    @property
    def available(self):
        return True if self._key == "control_result" else super().available

    @property
    def extra_state_attributes(self):
        """Passive continuity evidence; fetch bounds are not device timestamps."""
        if self._key == "control_result":
            return dict(
                self.coordinator.last_control,
                start_receipt=self.coordinator.control_receipts.get("start"),
                stop_receipt=self.coordinator.control_receipts.get("stop"),
            )
        if self._key == "error_code":
            return dict(self.coordinator.data.live.get("error_details") or {})
        if self._key == "session_token_id":
            data = self.coordinator.data
            session = data.session
            return {
                "session_id": session.get("session_id"),
                "session_start": session.get("session_start"),
                "session_end": session.get("session_end"),
                "session_status": session.get("session_status"),
                "active_session": (
                    self.coordinator.last_update_success
                    and data.live.get("session_active") is True
                    and session.get("session_status") in {"INITIATED", "PWM_CHARGING", "BLOCKED"}
                    and session.get("session_start") is not None
                    and session.get("session_end") is None
                    and session.get("session_end_absent") is True
                ),
            }

        if self._key != "total_energy":
            return None
        history = self.coordinator.meter_observations
        return {
            "continuity_token": self.coordinator.meter_continuity_token if history else None,
            "continuity_start": self.coordinator.meter_continuity_start if history else None,
            "observation_end": history[-1]["end"] if history else None,
            "observed_meter_kwh": history[-1]["meter"] if history else None,
            "observation_count": len(history),
        }

    @property
    def last_reset(self) -> datetime | None:
        if self._key == "session_energy":
            return self.coordinator.data.session.get("session_start")
        return None
