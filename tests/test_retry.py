"""Tests for async_call_with_retry."""
import asyncio
from unittest.mock import AsyncMock
from unittest.mock import MagicMock
from unittest.mock import patch

import pytest

from .common import make_cognito
from custom_components.mikucare.api import MikuCareApi
from custom_components.mikucare.coordinator import async_call_with_retry
from custom_components.mikucare.exceptions import ApiException
from custom_components.mikucare.exceptions import AuthException


@pytest.fixture
def api():
    api = AsyncMock()
    return api


async def test_success_calls_once(api):
    func = AsyncMock(return_value="device")

    assert await async_call_with_retry(api, func, ["d1"]) == "device"

    func.assert_awaited_once_with("d1")
    api.login.assert_not_awaited()


async def test_no_args(api):
    func = AsyncMock(return_value="ok")

    assert await async_call_with_retry(api, func) == "ok"
    func.assert_awaited_once_with()


async def test_expired_token_logs_in_and_retries(api):
    api.access_token = "old-token"
    func = AsyncMock(side_effect=[AuthException(), "device"])

    assert await async_call_with_retry(api, func, ["d1"]) == "device"

    # login() is told which token failed, so it can skip a repeat login
    api.login.assert_awaited_once_with("old-token")
    assert func.await_count == 2


async def test_timeout_retries_without_login(api):
    func = AsyncMock(side_effect=[asyncio.TimeoutError(), "device"])

    assert await async_call_with_retry(api, func, ["d1"]) == "device"

    api.login.assert_not_awaited()
    assert func.await_count == 2


async def test_second_failure_is_raised(api):
    func = AsyncMock(side_effect=[AuthException(), AuthException()])

    with pytest.raises(AuthException):
        await async_call_with_retry(api, func, ["d1"])

    api.login.assert_awaited_once()
    assert func.await_count == 2


async def test_second_timeout_is_raised(api):
    func = AsyncMock(side_effect=[asyncio.TimeoutError(), asyncio.TimeoutError()])

    with pytest.raises(asyncio.TimeoutError):
        await async_call_with_retry(api, func, ["d1"])

    api.login.assert_not_awaited()
    assert func.await_count == 2


async def test_other_errors_are_not_retried(api):
    func = AsyncMock(side_effect=ApiException("boom"))

    with pytest.raises(ApiException):
        await async_call_with_retry(api, func, ["d1"])

    assert func.await_count == 1


def response(json: dict) -> MagicMock:
    resp = MagicMock()
    resp.json = AsyncMock(return_value=json)
    return resp


async def test_concurrent_expired_tokens_log_in_once():
    """Two coordinators hitting an expired token share one re-login."""
    session = MagicMock()

    async def get(url, headers, **kwargs):
        if headers.get("authorization") == "Bearer old-token":
            return response(
                {"statusCode": 401, "attributes": {"error": "Expired token"}}
            )
        return response({"device": {"deviceId": url.rsplit("/", 1)[-1]}})

    session.get = AsyncMock(side_effect=get)
    session.post = AsyncMock(return_value=response({"token": "new-token"}))
    real_api = MikuCareApi(make_cognito(), session, "password", "device-password")
    real_api.access_token = "old-token"

    async def slow_cognito_login(*args):
        # Yield so the second caller reaches login() while the first is in it
        await asyncio.sleep(0)

    with patch(
        "custom_components.mikucare.api.cognito_login",
        new=AsyncMock(side_effect=slow_cognito_login),
    ) as cognito_login:
        results = await asyncio.gather(
            async_call_with_retry(real_api, real_api.get_device, ["d1"]),
            async_call_with_retry(real_api, real_api.get_device, ["d2"]),
        )

    assert results == [{"deviceId": "d1"}, {"deviceId": "d2"}]
    assert cognito_login.await_count == 1
    assert session.post.await_count == 1
    assert real_api.access_token == "new-token"
