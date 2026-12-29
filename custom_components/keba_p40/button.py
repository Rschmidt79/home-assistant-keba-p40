"""Explicit start/stop/pause/create-profile actions. Never invoked by setup or polling."""

from homeassistant.components.button import ButtonEntity
from homeassistant.helpers.entity import EntityCategory

from .entity import P40Entity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(
        [
            *(P40ChargingButton(entry.runtime_data, a) for a in ("start", "stop", "pause")),
            P40CreateProfileButton(entry.runtime_data),
        ]
    )


class P40ChargingButton(P40Entity, ButtonEntity):
    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator, action):
        super().__init__(coordinator, f"{action}_charging")
        self._action = action
        self._attr_translation_key = f"{action}_charging"

    @property
    def available(self):
        return (
            self.coordinator.last_update_success
            and self.coordinator.data.live.get("charging_state") is not None
        )

    async def async_press(self):
        await self.coordinator.async_control(self._action)


class P40CreateProfileButton(P40Entity, ButtonEntity):
    """Create the baseline profile the current limit edits, only where it is missing."""

    _attr_entity_registry_enabled_default = False
    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = "create_current_limit_profile"

    def __init__(self, coordinator):
        super().__init__(coordinator, "create_current_limit_profile")

    @property
    def available(self):
        maximum = self.coordinator.data.live.get("maximum_current")
        return (
            self.coordinator.last_update_success
            and self.coordinator.profile_observation.get("outcome") == "not_found"
            and maximum is not None
            and maximum >= 6
        )

    async def async_press(self):
        await self.coordinator.async_control("create_profile")
