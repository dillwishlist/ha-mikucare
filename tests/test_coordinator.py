"""Tests for the device coordinator: polling and WebSocket updates."""
from unittest.mock import MagicMock
from unittest.mock import patch

import pytest
from aiohttp import WSMsgType
from homeassistant.const import STATE_OFF
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant

from .common import entity_id
from .common import ws_message
from .const import DEVICE_ID
from .const import DEVICE_STANDBY
from custom_components.mikucare.const import DATA_COORDINATORS
from custom_components.mikucare.const import DOMAIN
from custom_components.mikucare.exceptions import ApiException
from custom_components.mikucare.exceptions import AuthException
from custom_components.mikucare.exceptions import WebSocketConnectionException

ANALYTICS_EVENT = {"time": 1_700_000_000, "bpm": 32, "state": "breathing"}


@pytest.fixture
def clock():
    """Replace the coordinator's monotonic clock with one tests can set."""
    fake_time = MagicMock()
    fake_time.monotonic.return_value = 1000.0
    with patch("custom_components.mikucare.coordinator.time", fake_time):
        yield fake_time


@pytest.fixture
async def coordinator(hass: HomeAssistant, config_entry, mock_api, mock_client_cls):
    """Set up the entry and return the coordinator of its one device."""
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    coordinator = hass.data[DOMAIN][config_entry.entry_id][DATA_COORDINATORS][0]
    coordinator.client_mock = mock_client_cls.clients[0]
    coordinator.send = mock_client_cls.call_args.kwargs["message_callback"]
    yield coordinator
    await hass.config_entries.async_unload(config_entry.entry_id)


async def refresh(hass: HomeAssistant, coordinator) -> None:
    await coordinator.async_refresh()
    await hass.async_block_till_done()


def state(hass: HomeAssistant, platform: str, key: str) -> str:
    return hass.states.get(entity_id(hass, platform, key)).state


async def receive_analytics(hass: HomeAssistant, coordinator) -> None:
    await coordinator.send(ws_message(f"{DEVICE_ID}/analytics", ANALYTICS_EVENT))
    await hass.async_block_till_done()


async def test_analytics_message_updates_sensors(hass: HomeAssistant, coordinator):
    await receive_analytics(hass, coordinator)

    assert state(hass, "sensor", "breaths") == "32"
    assert state(hass, "sensor", "state") == "sleeping"


async def test_rnd_data_message_updates_sensors(hass: HomeAssistant, coordinator):
    await coordinator.send(
        ws_message(f"{DEVICE_ID}/rnd_data", {"algo_state": 2, "crib_state": "in"})
    )
    await hass.async_block_till_done()

    assert state(hass, "sensor", "algorithm_state") == "2"
    assert state(hass, "sensor", "crib_state") == "in"


@pytest.mark.parametrize(
    "message",
    [
        ws_message("other-device/analytics", ANALYTICS_EVENT),
        ws_message(f"{DEVICE_ID}/unknown", ANALYTICS_EVENT),
        ws_message(f"{DEVICE_ID}/analytics", ANALYTICS_EVENT, WSMsgType.PING),
    ],
)
async def test_other_messages_are_ignored(hass: HomeAssistant, coordinator, message):
    await coordinator.send(message)
    await hass.async_block_till_done()

    assert coordinator.data.breaths is None


@pytest.mark.parametrize("time_value", ["x", 1700000000000])
async def test_analytics_with_bad_time_still_updates(
    hass: HomeAssistant, coordinator, time_value
):
    event = {**ANALYTICS_EVENT, "time": time_value}
    await coordinator.send(ws_message(f"{DEVICE_ID}/analytics", event))
    await hass.async_block_till_done()

    assert state(hass, "sensor", "breaths") == "32"
    assert state(hass, "sensor", "state") == "sleeping"


@pytest.mark.parametrize(
    "payload",
    [[1, 2], "text", {"topic": f"{DEVICE_ID}/analytics", "event": [1]}],
)
async def test_malformed_json_is_ignored(
    hass: HomeAssistant, coordinator, caplog, payload
):
    message = ws_message("x", {})
    message.json.return_value = payload

    await coordinator.send(message)
    await hass.async_block_till_done()

    assert coordinator.data.breaths is None
    assert "Error" not in caplog.text


async def test_poll_updates_power(hass: HomeAssistant, coordinator, device):
    await receive_analytics(hass, coordinator)
    device.update(DEVICE_STANDBY)

    await refresh(hass, coordinator)

    assert state(hass, "binary_sensor", "power") == STATE_OFF
    assert coordinator.data.breaths is None


async def test_standby_does_not_reconnect(hass: HomeAssistant, coordinator, device):
    device.update(DEVICE_STANDBY)
    coordinator.client_mock.socket = None

    await refresh(hass, coordinator)

    coordinator.client_mock.connect.assert_awaited_once()


async def test_failed_poll_makes_entities_unavailable(
    hass: HomeAssistant, coordinator, mock_api
):
    mock_api.get_device.side_effect = ApiException("cloud error")

    await refresh(hass, coordinator)

    assert not coordinator.last_update_success
    assert state(hass, "binary_sensor", "power") == STATE_UNAVAILABLE
    assert state(hass, "sensor", "breaths") == STATE_UNAVAILABLE


async def test_message_after_failed_poll_keeps_entities_unavailable(
    hass: HomeAssistant, coordinator, mock_api, device
):
    mock_api.get_device.side_effect = ApiException("cloud error")
    await refresh(hass, coordinator)

    await receive_analytics(hass, coordinator)

    # Only a successful poll makes entities available again
    assert not coordinator.last_update_success
    assert coordinator.data.breaths == 32
    assert state(hass, "sensor", "breaths") == STATE_UNAVAILABLE

    mock_api.get_device.side_effect = lambda device_id: device
    await refresh(hass, coordinator)

    assert coordinator.last_update_success
    assert state(hass, "sensor", "breaths") == "32"


async def test_failed_polls_log_one_error(
    hass: HomeAssistant, coordinator, mock_api, caplog
):
    mock_api.get_device.side_effect = ApiException("cloud error")

    await refresh(hass, coordinator)
    await receive_analytics(hass, coordinator)
    await refresh(hass, coordinator)

    errors = [r for r in caplog.records if r.levelname == "ERROR"]
    assert len(errors) == 1


async def test_expired_token_logs_in_again(
    hass: HomeAssistant, coordinator, mock_api, device
):
    mock_api.get_device.side_effect = [AuthException(), device]

    await refresh(hass, coordinator)

    assert coordinator.last_update_success
    assert mock_api.login.await_count == 2


async def test_closed_socket_reconnects(hass: HomeAssistant, coordinator):
    coordinator.client_mock.socket = None

    await refresh(hass, coordinator)

    assert coordinator.client_mock.connect.await_count == 2
    assert coordinator.client_mock.socket is not None


async def test_failed_reconnect_keeps_poll_result(
    hass: HomeAssistant, coordinator, caplog
):
    client = coordinator.client_mock
    client.socket = None
    client.connect.side_effect = WebSocketConnectionException("refused")

    await refresh(hass, coordinator)

    assert coordinator.last_update_success
    assert "WebSocket reconnect failed" in caplog.text


async def test_silent_socket_is_reopened(hass: HomeAssistant, coordinator, clock):
    await receive_analytics(hass, coordinator)
    clock.monotonic.return_value = 1000.0 + 150

    await refresh(hass, coordinator)

    client = coordinator.client_mock
    client.disconnect.assert_awaited_once()
    assert client.connect.await_count == 2
    # Under the 3-minute limit, so readings are kept
    assert coordinator.data.breaths == 32


async def test_fresh_socket_is_kept(hass: HomeAssistant, coordinator, clock):
    await receive_analytics(hass, coordinator)
    clock.monotonic.return_value = 1000.0 + 60

    await refresh(hass, coordinator)

    coordinator.client_mock.disconnect.assert_not_awaited()
    assert coordinator.data.breaths == 32


async def test_stale_readings_are_cleared(hass: HomeAssistant, coordinator, clock):
    await receive_analytics(hass, coordinator)
    clock.monotonic.return_value = 1000.0 + 200

    await refresh(hass, coordinator)

    assert coordinator.data.breaths is None
    assert state(hass, "sensor", "breaths") == "unknown"


async def test_null_device_poll_fails_update(
    hass: HomeAssistant, coordinator, mock_api
):
    mock_api.get_device.side_effect = [None]

    await refresh(hass, coordinator)

    assert not coordinator.last_update_success
    assert coordinator.data is not None
    assert state(hass, "binary_sensor", "power") == STATE_UNAVAILABLE


async def test_message_after_null_device_poll(
    hass: HomeAssistant, coordinator, mock_api
):
    mock_api.get_device.side_effect = [None]
    await refresh(hass, coordinator)

    await receive_analytics(hass, coordinator)

    # The data object survives, but entities wait for a successful poll
    assert coordinator.data.breaths == 32
    assert state(hass, "sensor", "breaths") == STATE_UNAVAILABLE


async def test_recovers_after_null_device(
    hass: HomeAssistant, coordinator, mock_api, device
):
    mock_api.get_device.side_effect = [None, device]

    await refresh(hass, coordinator)
    await refresh(hass, coordinator)

    assert coordinator.last_update_success
    assert coordinator.data is not None
