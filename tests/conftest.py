"""Shared fixtures for Miku Care tests."""
import copy
from collections.abc import Generator
from unittest.mock import AsyncMock
from unittest.mock import MagicMock
from unittest.mock import patch

import pytest
from homeassistant.const import CONF_PASSWORD
from homeassistant.const import CONF_USERNAME
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.mikucare.const import CONF_COGNITO_USERNAME
from custom_components.mikucare.const import CONF_DEVICE_PASSWORD
from custom_components.mikucare.const import CONF_REFRESH_TOKEN
from custom_components.mikucare.const import DOMAIN

DEVICE_ID = "device-1"

DEVICE_ACTIVE = {
    "deviceId": DEVICE_ID,
    "subjectName": "Baby",
    "partNumber": "MIKU-2",
    "mikuVersion": "1.0.0",
    "connectionStatus": "connected",
    "state": {"standbyMode": "inactive"},
}
DEVICE_STANDBY = {**DEVICE_ACTIVE, "state": {"standbyMode": "active"}}
DEVICE_OFFLINE = {**DEVICE_ACTIVE, "connectionStatus": "disconnected"}

ENTRY_DATA = {
    CONF_USERNAME: "user@example.com",
    CONF_PASSWORD: "password",
    CONF_DEVICE_PASSWORD: "device-password",
    CONF_REFRESH_TOKEN: "refresh-token",
    CONF_COGNITO_USERNAME: "cognito-user",
}


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Let Home Assistant load the integration from custom_components."""
    yield


@pytest.fixture
def config_entry() -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title=ENTRY_DATA[CONF_USERNAME],
        unique_id=ENTRY_DATA[CONF_USERNAME],
        data=dict(ENTRY_DATA),
    )


@pytest.fixture
def device() -> dict:
    """The device the mocked cloud returns. Tests may change it."""
    return copy.deepcopy(DEVICE_ACTIVE)


@pytest.fixture
def mock_cognito() -> Generator[MagicMock]:
    """Replace Cognito creation at setup: boto3 is never called."""
    cognito = MagicMock()
    cognito.refresh_token = ENTRY_DATA[CONF_REFRESH_TOKEN]
    cognito.username = ENTRY_DATA[CONF_COGNITO_USERNAME]
    with patch(
        "custom_components.mikucare.create_cognito", return_value=cognito
    ):
        yield cognito


@pytest.fixture
def mock_api(mock_cognito, device) -> Generator[MagicMock]:
    """Replace the Miku cloud API used at setup and by the coordinator."""
    api = MagicMock()
    api.login = AsyncMock()
    api.list_devices = AsyncMock(side_effect=lambda: [device])
    api.get_device = AsyncMock(side_effect=lambda device_id: device)
    with patch("custom_components.mikucare.MikuCareApi", return_value=api):
        yield api


@pytest.fixture
def mock_client() -> Generator[MagicMock]:
    """Replace the device WebSocket client: no sockets are opened."""
    client = MagicMock()
    client.socket = None
    client.connect = AsyncMock()
    client.disconnect = AsyncMock()
    with patch(
        "custom_components.mikucare.coordinator.MikuCareDeviceClient",
        return_value=client,
    ):
        yield client
