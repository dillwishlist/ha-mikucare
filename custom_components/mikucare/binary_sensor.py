"""Miku Care."""
import logging

from homeassistant.components.binary_sensor import BinarySensorDeviceClass
from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import callback
from homeassistant.core import HomeAssistant

from .const import DATA_COORDINATORS
from .const import DOMAIN
from .coordinator import MikuCareDeviceUpdateCoordinator
from .entity import MikuCareCoordinatorEntity


_LOGGER: logging.Logger = logging.getLogger(__package__)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities
):
    data = hass.data[DOMAIN][entry.entry_id]
    coordinators = data[DATA_COORDINATORS]

    async_add_entities(
        MikuCareDevicePowerSensor(coordinator=coordinator)
        for coordinator in coordinators
    )


class MikuCareDevicePowerSensor(MikuCareCoordinatorEntity, BinarySensorEntity):
    """Miku Care device power (on when not in standby)."""

    _attr_device_class = BinarySensorDeviceClass.POWER

    def __init__(
        self,
        coordinator: MikuCareDeviceUpdateCoordinator,
    ) -> None:
        device_id = coordinator.device["deviceId"]
        device_name = coordinator.device["subjectName"]
        self._attr_name = f"{device_name} Power"
        self._attr_unique_id = f"{device_id}_power"

        super().__init__(coordinator)

    @property
    def available(self) -> bool:
        # Respect failed coordinator updates instead of showing old data, and
        # treat a monitor the cloud reports as disconnected as unreachable
        data = self.coordinator.data
        return super().available and data is not None and data.power is not None

    @property
    def is_on(self):
        data = self.coordinator.data
        if data is None:  # pragma: no cover
            return None
        return data.power

    @callback
    def _handle_coordinator_update(self) -> None:
        self.async_write_ha_state()
