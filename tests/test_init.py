"""Tests for Miku Care setup and unload."""
from unittest.mock import patch

import pytest
from aiohttp import ClientError
from botocore.exceptions import BotoCoreError
from botocore.exceptions import ClientError as BotoClientError
from homeassistant.config_entries import ConfigEntryState
from homeassistant.config_entries import SOURCE_REAUTH
from homeassistant.const import CONF_USERNAME
from homeassistant.const import STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from .common import entity_id
from .const import DEVICE_ACTIVE
from .const import DEVICE_ID
from .const import ENTRY_DATA
from custom_components.mikucare.const import CONF_COGNITO_USERNAME
from custom_components.mikucare.const import CONF_DEVICE_GROUP_KEY
from custom_components.mikucare.const import CONF_DEVICE_KEY
from custom_components.mikucare.const import CONF_REFRESH_TOKEN
from custom_components.mikucare.const import DOMAIN
from custom_components.mikucare.exceptions import ApiException
from custom_components.mikucare.exceptions import WebSocketConnectionException


async def setup_integration(hass: HomeAssistant, config_entry) -> None:
    if hass.config_entries.async_get_entry(config_entry.entry_id) is None:
        config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()


async def test_setup_and_unload(
    hass: HomeAssistant, config_entry, mock_api, mock_client_cls
):
    await setup_integration(hass, config_entry)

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
    assert config_entry.entry_id not in hass.data[DOMAIN]
    client.disconnect.assert_awaited_once()
    assert client.socket is None


async def test_setup_uses_stored_tokens(
    hass: HomeAssistant, mock_cognito, mock_api, mock_client_cls
):
    config_entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            **ENTRY_DATA,
            CONF_DEVICE_KEY: "device-key",
            CONF_DEVICE_GROUP_KEY: "device-group-key",
        },
    )
    await setup_integration(hass, config_entry)

    kwargs = mock_cognito.create.call_args.kwargs
    assert kwargs["username"] == ENTRY_DATA[CONF_COGNITO_USERNAME]
    assert kwargs["refresh_token"] == ENTRY_DATA[CONF_REFRESH_TOKEN]
    assert kwargs["device_key"] == "device-key"
    assert kwargs["device_group_key"] == "device-group-key"


async def test_entry_without_cognito_username_uses_username(
    hass: HomeAssistant, mock_cognito, mock_api, mock_client_cls
):
    data = {k: v for k, v in ENTRY_DATA.items() if k != CONF_COGNITO_USERNAME}
    config_entry = MockConfigEntry(domain=DOMAIN, data=data)

    await setup_integration(hass, config_entry)

    kwargs = mock_cognito.create.call_args.kwargs
    assert kwargs["username"] == ENTRY_DATA[CONF_USERNAME]


@pytest.mark.parametrize(
    "error",
    [
        ApiException("cloud error"),
        BotoClientError({"Error": {"Code": "InternalError"}}, "InitiateAuth"),
        BotoCoreError(),
        ClientError("network down"),
        TimeoutError(),
    ],
)
async def test_cloud_errors_retry_setup(
    hass: HomeAssistant, config_entry, mock_api, mock_client_cls, error
):
    mock_api.login.side_effect = error

    await setup_integration(hass, config_entry)

    assert config_entry.state is ConfigEntryState.SETUP_RETRY


async def test_device_list_error_retries_setup(
    hass: HomeAssistant, config_entry, mock_api, mock_client_cls
):
    mock_api.list_devices.side_effect = ApiException("cloud error")

    await setup_integration(hass, config_entry)

    assert config_entry.state is ConfigEntryState.SETUP_RETRY


async def test_auth_failure_starts_reauth(
    hass: HomeAssistant, config_entry, mock_api, mock_client_cls
):
    mock_api.login.side_effect = ConfigEntryAuthFailed("SMS MFA code needed")

    await setup_integration(hass, config_entry)

    assert config_entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert [flow["context"]["source"] for flow in flows] == [SOURCE_REAUTH]


async def test_websocket_failure_does_not_fail_setup(
    hass: HomeAssistant, config_entry, mock_api, mock_client_cls, caplog
):
    new_client = mock_client_cls.side_effect

    def failing_client(*args, **kwargs):
        client = new_client(*args, **kwargs)
        client.connect.side_effect = WebSocketConnectionException("refused")
        return client

    mock_client_cls.side_effect = failing_client

    await setup_integration(hass, config_entry)

    assert config_entry.state is ConfigEntryState.LOADED
    assert "WebSocket connect failed" in caplog.text


async def test_rotated_tokens_are_saved(
    hass: HomeAssistant, config_entry, mock_cognito, mock_api, mock_client_cls
):
    mock_cognito.refresh_token = "rotated-refresh-token"
    mock_cognito.username = "rotated-user"

    await setup_integration(hass, config_entry)

    assert config_entry.data[CONF_REFRESH_TOKEN] == "rotated-refresh-token"
    assert config_entry.data[CONF_COGNITO_USERNAME] == "rotated-user"


async def test_unchanged_tokens_leave_entry_alone(
    hass: HomeAssistant, config_entry, mock_cognito, mock_api, mock_client_cls
):
    config_entry.add_to_hass(hass)

    with patch.object(hass.config_entries, "async_update_entry") as update_entry:
        await setup_integration(hass, config_entry)

    update_entry.assert_not_called()


async def test_legacy_power_switch_is_removed(
    hass: HomeAssistant, config_entry, mock_api, mock_client_cls
):
    config_entry.add_to_hass(hass)
    registry = er.async_get(hass)
    switch = registry.async_get_or_create(
        "switch", DOMAIN, f"{DEVICE_ID}_power", config_entry=config_entry
    )

    await setup_integration(hass, config_entry)

    assert registry.async_get(switch.entity_id) is None
    assert entity_id(hass, "binary_sensor", "power") is not None


async def test_each_device_gets_entities(
    hass: HomeAssistant, config_entry, mock_api, mock_client_cls
):
    second = {**DEVICE_ACTIVE, "deviceId": "device-2", "subjectName": "Twin"}
    mock_api.list_devices.side_effect = lambda: [dict(DEVICE_ACTIVE), second]

    await setup_integration(hass, config_entry)

    assert len(mock_client_cls.clients) == 2
    assert entity_id(hass, "binary_sensor", "power") is not None
    assert entity_id(hass, "binary_sensor", "power", "device-2") is not None
