"""Tests for async_call_with_retry."""
import asyncio
from unittest.mock import AsyncMock

import pytest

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
    func = AsyncMock(side_effect=[AuthException(), "device"])

    assert await async_call_with_retry(api, func, ["d1"]) == "device"

    api.login.assert_awaited_once()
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
