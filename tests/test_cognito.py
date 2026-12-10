"""Tests for Cognito creation and login."""
from unittest.mock import patch

import pytest
from homeassistant.exceptions import ConfigEntryAuthFailed

from .common import make_cognito
from .common import NotAuthorizedException
from custom_components.mikucare.cognito import create_cognito
from custom_components.mikucare.cognito import login
from custom_components.mikucare.const import COGNITO_CLIENT_ID
from custom_components.mikucare.const import COGNITO_USER_POOL_ID
from custom_components.mikucare.pycognito.exceptions import (
    DeviceSrpAuthChallengeException,
)
from custom_components.mikucare.pycognito.exceptions import (
    ForceChangePasswordException,
)
from custom_components.mikucare.pycognito.exceptions import SMSMFAChallengeException
from custom_components.mikucare.pycognito.exceptions import (
    SoftwareTokenMFAChallengeException,
)


@pytest.fixture
def cognito():
    cognito = make_cognito()
    cognito.refresh_token = None
    cognito.access_token = None
    return cognito


def test_create_cognito_passes_pool_and_tokens():
    with patch("custom_components.mikucare.cognito.Cognito") as cognito_cls:
        create_cognito("user", refresh_token="refresh", device_key="key")

    kwargs = cognito_cls.call_args.kwargs
    assert kwargs["user_pool_id"] == COGNITO_USER_POOL_ID
    assert kwargs["client_id"] == COGNITO_CLIENT_ID
    assert kwargs["username"] == "user"
    assert kwargs["refresh_token"] == "refresh"
    assert kwargs["device_key"] == "key"


async def test_refresh_token_with_access_token_checks_token(cognito):
    cognito.refresh_token = "refresh"
    cognito.access_token = "access"

    await login(cognito, "password", "device-password")

    cognito.check_token.assert_called_once()
    cognito.authenticate.assert_not_called()


async def test_refresh_token_alone_renews_access_token(cognito):
    cognito.refresh_token = "refresh"

    await login(cognito, "password", "device-password")

    cognito.renew_access_token.assert_called_once()
    cognito.authenticate.assert_not_called()


async def test_failed_refresh_falls_back_to_password(cognito):
    cognito.refresh_token = "refresh"
    cognito.renew_access_token.side_effect = NotAuthorizedException()

    await login(cognito, "password", "device-password")

    cognito.renew_access_token.assert_called_once()
    cognito.authenticate.assert_called_once_with("password")


async def test_transient_refresh_error_does_not_fall_back_to_password(cognito):
    cognito.refresh_token = "refresh"
    cognito.renew_access_token.side_effect = ConnectionError("network down")

    with pytest.raises(ConnectionError):
        await login(cognito, "password", "device-password")

    cognito.authenticate.assert_not_called()


async def test_no_refresh_token_logs_in_with_password(cognito):
    await login(cognito, "password", "device-password")

    cognito.authenticate.assert_called_once_with("password")
    cognito.renew_access_token.assert_not_called()


async def test_device_challenge_authenticates_device(cognito):
    cognito.authenticate.side_effect = DeviceSrpAuthChallengeException("device")

    await login(cognito, "password", "device-password")

    cognito.authenticate_device.assert_called_once_with("device-password")


@pytest.mark.parametrize(
    "error",
    [
        SMSMFAChallengeException("sms", {"Session": "SECRET-SESSION"}),
        SoftwareTokenMFAChallengeException("totp", {"Session": "SECRET-SESSION"}),
        ForceChangePasswordException("new password"),
        NotImplementedError("The X challenge is not supported"),
    ],
)
async def test_challenge_needs_reauth(cognito, error):
    cognito.authenticate.side_effect = error

    with pytest.raises(ConfigEntryAuthFailed) as raised:
        await login(cognito, "password", "device-password")

    # Raised "from None" so the challenge response is not logged with it
    assert raised.value.__cause__ is None
    assert raised.value.__suppress_context__


async def test_unsupported_device_challenge_needs_reauth(cognito):
    cognito.authenticate.side_effect = DeviceSrpAuthChallengeException("device")
    cognito.authenticate_device.side_effect = NotImplementedError("unsupported")

    with pytest.raises(ConfigEntryAuthFailed):
        await login(cognito, "password", "device-password")


def test_mfa_challenge_str_hides_session():
    error = SMSMFAChallengeException("x", {"Session": "MARK"})

    assert "MARK" not in str(error)
    assert "MARK" not in repr(error)
    assert error.get_tokens() == {"Session": "MARK"}


async def test_unexpected_login_error_is_raised(cognito):
    cognito.authenticate.side_effect = ValueError("boom")

    with pytest.raises(ValueError):
        await login(cognito, "password", "device-password")


async def test_bad_password_needs_reauth(cognito):
    cognito.authenticate.side_effect = NotAuthorizedException()

    with pytest.raises(ConfigEntryAuthFailed):
        await login(cognito, "password", "device-password")
