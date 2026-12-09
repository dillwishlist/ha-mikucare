"""Tests for Miku Care setup and unload."""
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_ON
from homeassistant.core import HomeAssistant


async def test_setup_and_unload(
    hass: HomeAssistant, config_entry, mock_api, mock_client
):
    config_entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    assert config_entry.state is ConfigEntryState.LOADED
    mock_api.login.assert_awaited_once()
    mock_client.connect.assert_awaited_once()
    assert hass.states.get("binary_sensor.baby_power").state == STATE_ON
    assert hass.states.get("sensor.baby_breaths") is not None

    assert await hass.config_entries.async_unload(config_entry.entry_id)
    await hass.async_block_till_done()

    assert config_entry.state is ConfigEntryState.NOT_LOADED
    mock_client.disconnect.assert_awaited_once()
