"""Tests for Miku Care setup and unload."""
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .const import DEVICE_ID
from custom_components.mikucare.const import DOMAIN


def entity_id(hass: HomeAssistant, platform: str, key: str) -> str:
    """Find an entity by unique ID: entity IDs vary across HA versions."""
    return er.async_get(hass).async_get_entity_id(
        platform, DOMAIN, f"{DEVICE_ID}_{key}"
    )


async def test_setup_and_unload(
    hass: HomeAssistant, config_entry, mock_api, mock_client_cls
):
    config_entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    assert config_entry.state is ConfigEntryState.LOADED
    mock_api.login.assert_awaited_once()
    (client,) = mock_client_cls.clients
    client.connect.assert_awaited_once()
    power = entity_id(hass, "binary_sensor", "power")
    assert power is not None
    assert hass.states.get(power).state == STATE_ON
    assert entity_id(hass, "sensor", "breaths") is not None

    assert await hass.config_entries.async_unload(config_entry.entry_id)
    await hass.async_block_till_done()

    assert config_entry.state is ConfigEntryState.NOT_LOADED
    client.disconnect.assert_awaited_once()
    assert client.socket is None
