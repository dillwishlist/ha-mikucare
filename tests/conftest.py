"""Shared fixtures for Miku Care tests."""
import copy
from collections.abc import Generator
from unittest.mock import create_autospec
from unittest.mock import MagicMock
from unittest.mock import patch

import pytest
from homeassistant.const import CONF_USERNAME
from pytest_homeassistant_custom_component.common import MockConfigEntry

from .common import make_cognito
from .const import DEVICE_ACTIVE
from .const import ENTRY_DATA
from custom_components.mikucare.api import MikuCareApi
from custom_components.mikucare.const import CONF_COGNITO_USERNAME
from custom_components.mikucare.const import CONF_REFRESH_TOKEN
from custom_components.mikucare.const import DOMAIN
from custom_components.mikucare.device_client import MikuCareDeviceClient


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
    cognito = make_cognito()
    cognito.refresh_token = ENTRY_DATA[CONF_REFRESH_TOKEN]
    cognito.username = ENTRY_DATA[CONF_COGNITO_USERNAME]
    with patch(
        "custom_components.mikucare.create_cognito", return_value=cognito
    ) as create:
        cognito.create = create
        yield cognito


@pytest.fixture
def mock_api_cls(mock_cognito, device) -> Generator[MagicMock]:
    """Replace the Miku cloud API class used at setup.

    The instance is mock_api_cls.return_value. Like the real API, login()
    calls the on_login callback passed to the constructor.
    """
    api = create_autospec(MikuCareApi, instance=True)

    async def login(used_token=None):
        on_login = api_cls.call_args.kwargs.get("on_login")
        if on_login is not None:
            on_login()

    api.access_token = None
    api.login.side_effect = login
    api.list_devices.side_effect = lambda: [device]
    api.get_device.side_effect = lambda device_id: device
    with patch("custom_components.mikucare.MikuCareApi", return_value=api) as api_cls:
        yield api_cls


@pytest.fixture
def mock_api(mock_api_cls) -> MagicMock:
    """The mocked Miku cloud API instance."""
    return mock_api_cls.return_value


@pytest.fixture
def mock_client_cls() -> Generator[MagicMock]:
    """Replace the device WebSocket client class: no sockets are opened.

    Each construction returns a new client, also appended to
    mock_client_cls.clients. connect() opens a fake socket and
    disconnect() clears it, like the real client.
    """
    clients = []

    def new_client(*args, **kwargs):
        client = create_autospec(MikuCareDeviceClient, instance=True)
        client.socket = None

        async def connect():
            client.socket = MagicMock()

        async def disconnect():
            client.socket = None

        client.connect.side_effect = connect
        client.disconnect.side_effect = disconnect
        clients.append(client)
        return client

    with patch(
        "custom_components.mikucare.coordinator.MikuCareDeviceClient",
        side_effect=new_client,
    ) as client_cls:
        client_cls.clients = clients
        yield client_cls
