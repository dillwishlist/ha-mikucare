"""Tests for the Miku cloud HTTP API client."""
import asyncio
import time
from datetime import datetime
from unittest.mock import AsyncMock
from unittest.mock import MagicMock
from unittest.mock import patch

import pytest
from aiohttp import ClientError
from homeassistant.exceptions import ConfigEntryAuthFailed

from .common import make_cognito
from .common import NotAuthorizedException
from .common import UserNotFoundException
from custom_components.mikucare.api import BASE_URL
from custom_components.mikucare.api import MikuCareApi
from custom_components.mikucare.exceptions import ApiException
from custom_components.mikucare.exceptions import AuthException


def response(json: dict) -> MagicMock:
    resp = MagicMock()
    resp.json = AsyncMock(return_value=json)
    return resp


@pytest.fixture
def session() -> MagicMock:
    session = MagicMock()
    session.get = AsyncMock(return_value=response({}))
    session.post = AsyncMock(return_value=response({}))
    return session


@pytest.fixture
def api(session) -> MikuCareApi:
    return MikuCareApi(make_cognito(), session, "password", "device-password")


async def test_get_returns_json(api, session):
    session.get.return_value = response({"ok": True})

    assert await api._http(context="test", path="some/path") == {"ok": True}

    session.get.assert_awaited_once_with(
        f"{BASE_URL}/some/path", headers={}, params=None, json=None
    )


async def test_requests_carry_bearer_token(api, session):
    api.access_token = "api-token"

    await api._http(context="test", path="some/path")

    headers = session.get.call_args.kwargs["headers"]
    assert headers == {"authorization": "Bearer api-token"}


async def test_expired_token_raises_auth_exception(api, session):
    session.get.return_value = response(
        {"statusCode": 401, "attributes": {"error": "Expired token"}}
    )

    with pytest.raises(AuthException):
        await api._http(context="test", path="some/path")


@pytest.mark.parametrize(
    "json",
    [
        {"statusCode": 500},
        {"statusCode": 401, "attributes": {"error": "Forbidden"}},
        {"statusCode": 401, "attributes": None},
        {"statusCode": 404, "message": "Not found"},
    ],
)
async def test_error_status_raises_api_exception(api, session, json, caplog):
    session.get.return_value = response(json)

    with pytest.raises(ApiException):
        await api._http(context="test", path="some/path")

    assert not [r for r in caplog.records if r.levelname == "ERROR"]


async def test_network_error_is_raised(api, session, caplog):
    session.get.side_effect = ClientError("connection reset")

    with pytest.raises(ClientError):
        await api._http(context="test", path="some/path")

    # The coordinator logs the failure once; _http must not add errors
    assert not [r for r in caplog.records if r.levelname == "ERROR"]


async def test_slow_request_times_out(api, session):
    async def hang(*args, **kwargs):
        await asyncio.sleep(1)

    session.get.side_effect = hang

    with patch("custom_components.mikucare.api.TIMEOUT", 0.01):
        with pytest.raises(TimeoutError):
            await api._http(context="test", path="some/path")


async def test_login_stores_token_and_calls_on_login(session):
    cognito = make_cognito()
    cognito.id_token = "id-token"
    on_login = MagicMock()
    api = MikuCareApi(cognito, session, "password", "device-password", on_login)
    session.post.return_value = response({"token": "api-token"})

    with patch(
        "custom_components.mikucare.api.cognito_login", new=AsyncMock()
    ) as cognito_login:
        await api.login()

    cognito_login.assert_awaited_once_with(cognito, "password", "device-password")
    on_login.assert_called_once()
    assert session.post.call_args.kwargs["json"] == {"cognitoToken": "id-token"}
    assert api.access_token == "api-token"


async def test_login_without_on_login(api, session):
    session.post.return_value = response({"token": "api-token"})

    with patch("custom_components.mikucare.api.cognito_login", new=AsyncMock()):
        await api.login()

    assert api.access_token == "api-token"


async def test_login_with_current_token_logs_in(api, session):
    api.access_token = "old-token"
    session.post.return_value = response({"token": "new-token"})

    with patch(
        "custom_components.mikucare.api.cognito_login", new=AsyncMock()
    ) as cognito_login:
        await api.login("old-token")

    cognito_login.assert_awaited_once()
    assert api.access_token == "new-token"


async def test_login_skips_when_token_already_renewed(api, session):
    api.access_token = "new-token"

    with patch(
        "custom_components.mikucare.api.cognito_login", new=AsyncMock()
    ) as cognito_login:
        assert await api.login("old-token") is None

    cognito_login.assert_not_awaited()
    session.post.assert_not_awaited()
    assert api.access_token == "new-token"


async def test_list_devices(api, session):
    session.get.return_value = response({"devices": [{"deviceId": "d1"}]})

    assert await api.list_devices() == [{"deviceId": "d1"}]
    assert session.get.call_args.args[0] == f"{BASE_URL}/users/me/devices"


async def test_get_device(api, session):
    session.get.return_value = response({"device": {"deviceId": "d1"}})

    assert await api.get_device("d1") == {"deviceId": "d1"}
    assert session.get.call_args.args[0] == f"{BASE_URL}/devices/d1"


async def test_list_analytics_with_range(api, session):
    session.get.return_value = response({"data": [1, 2]})
    start = datetime.fromtimestamp(1000.4)
    end = datetime.fromtimestamp(2000.4)

    assert await api.list_analytics("d1", start, end) == [1, 2]
    assert session.get.call_args.kwargs["params"] == {"from": 1000, "until": 2001}


async def test_list_analytics_defaults_to_last_minute(api, session):
    session.get.return_value = response({"data": []})

    await api.list_analytics("d1")

    params = session.get.call_args.kwargs["params"]
    assert params["until"] - params["from"] in (60, 61)
    assert abs(params["until"] - time.time()) <= 2


@pytest.mark.parametrize("error", [NotAuthorizedException, UserNotFoundException])
async def test_call_cognito_bad_credentials_needs_reauth(api, error):
    def fail():
        raise error()

    with pytest.raises(ConfigEntryAuthFailed):
        await api._call_cognito(fail, [])


async def test_call_cognito_other_errors_are_not_wrapped(api):
    def fail():
        raise ValueError("boom")

    with pytest.raises(ValueError):
        await api._call_cognito(fail, [])


async def test_call_cognito_returns_result(api):
    assert await api._call_cognito(lambda x: x * 2, [21]) == 42


MARKER = "SECRET-MARKER-123"


async def test_device_logs_exclude_payload_values(api, session, caplog):
    caplog.set_level("DEBUG")
    device = {
        "deviceId": "d1",
        "connectionStatus": "online",
        "state": {"standbyMode": True, "wifiSsid": MARKER},
        "mikuVersion": "1.2",
        "owner": MARKER,
    }
    session.get.return_value = response({"devices": [device], "device": device})

    await api.list_devices()
    await api.get_device("d1")

    assert MARKER not in caplog.text
    assert "online" in caplog.text


@pytest.mark.parametrize("device", [None, {"state": None}])
async def test_device_log_tolerates_missing_fields(api, session, device):
    session.get.return_value = response({"device": device})

    assert await api.get_device("d1") == device


async def test_analytics_logs_exclude_payload_values(api, session, caplog):
    caplog.set_level("DEBUG")
    session.get.return_value = response({"data": [{"secret": MARKER}]})

    await api.list_analytics("d1")

    assert MARKER not in caplog.text
    assert "1 samples" in caplog.text


async def test_error_body_is_not_logged_or_raised(api, session, caplog):
    caplog.set_level("DEBUG")
    session.get.return_value = response(
        {
            "statusCode": 403,
            "error": "Forbidden",
            "message": "denied",
            "attributes": {"token": MARKER},
            "extra": MARKER,
        }
    )

    with pytest.raises(ApiException) as exc:
        await api._http(context="ctx", path="some/path")

    assert str(exc.value) == "ctx: HTTP 403 Forbidden"
    assert MARKER not in str(exc.value)
    assert MARKER not in caplog.text
    assert "HTTP 403 Forbidden" in caplog.text
