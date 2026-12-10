"""Tests for the Miku Care config flow."""
from collections.abc import Generator
from unittest.mock import AsyncMock
from unittest.mock import MagicMock
from unittest.mock import patch

import pytest
import voluptuous as vol
from botocore.exceptions import EndpointConnectionError
from homeassistant import config_entries
from homeassistant.const import CONF_PASSWORD
from homeassistant.const import CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from .common import CodeMismatchException
from .common import ExpiredCodeException
from .common import LimitExceededException
from .common import make_cognito
from .common import NotAuthorizedException
from .common import PasswordResetRequiredException
from .common import TooManyRequestsException
from .common import UserNotConfirmedException
from .common import UserNotFoundException
from .const import ENTRY_DATA
from custom_components.mikucare.config_flow import CONF_MFA_CODE
from custom_components.mikucare.const import CONF_COGNITO_USERNAME
from custom_components.mikucare.const import CONF_DEVICE_GROUP_KEY
from custom_components.mikucare.const import CONF_DEVICE_KEY
from custom_components.mikucare.const import CONF_DEVICE_PASSWORD
from custom_components.mikucare.const import CONF_REFRESH_TOKEN
from custom_components.mikucare.const import DOMAIN
from custom_components.mikucare.pycognito.exceptions import (
    ForceChangePasswordException,
)
from custom_components.mikucare.pycognito.exceptions import SMSMFAChallengeException
from custom_components.mikucare.pycognito.exceptions import (
    SoftwareTokenMFAChallengeException,
)

USERNAME = ENTRY_DATA[CONF_USERNAME]
CREDENTIALS = {CONF_USERNAME: USERNAME, CONF_PASSWORD: "password"}


@pytest.fixture
def cognito() -> Generator[MagicMock]:
    """The Cognito the flow creates. Login succeeds unless a test changes it."""
    cognito = make_cognito()
    cognito.device_group_key = None
    cognito.device_key = None
    cognito.refresh_token = "new-refresh-token"
    cognito.username = "new-cognito-user"
    with patch(
        "custom_components.mikucare.config_flow.create_cognito", return_value=cognito
    ) as create:
        cognito.create = create
        yield cognito


@pytest.fixture(autouse=True)
def mock_setup_entry() -> Generator[AsyncMock]:
    """Stop entries created by the flow from setting up for real."""
    with patch(
        "custom_components.mikucare.async_setup_entry", return_value=True
    ) as setup_entry:
        yield setup_entry


async def start_flow(hass: HomeAssistant):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "auth"
    assert result["errors"] == {}
    return result


async def submit(hass: HomeAssistant, result, user_input):
    return await hass.config_entries.flow.async_configure(result["flow_id"], user_input)


async def to_mfa_step(hass: HomeAssistant, cognito):
    cognito.authenticate.side_effect = SMSMFAChallengeException("sms", {})
    result = await submit(hass, await start_flow(hass), CREDENTIALS)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "mfa_auth"
    return result


async def test_login_creates_entry(hass: HomeAssistant, cognito, mock_setup_entry):
    result = await submit(hass, await start_flow(hass), CREDENTIALS)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == USERNAME
    assert result["result"].unique_id == USERNAME
    data = result["data"]
    assert data[CONF_USERNAME] == USERNAME
    assert data[CONF_PASSWORD] == "password"
    assert data[CONF_REFRESH_TOKEN] == "new-refresh-token"
    assert data[CONF_COGNITO_USERNAME] == "new-cognito-user"
    assert data[CONF_DEVICE_KEY] is None
    assert data[CONF_DEVICE_GROUP_KEY] is None
    assert isinstance(data[CONF_DEVICE_PASSWORD], str)
    assert data[CONF_DEVICE_PASSWORD]
    cognito.authenticate.assert_called_once_with(password="password")
    await hass.async_block_till_done()
    mock_setup_entry.assert_called_once()


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (NotAuthorizedException(), "invalid_auth"),
        (UserNotFoundException(), "invalid_auth"),
        (PasswordResetRequiredException(), "password_reset_required"),
        (UserNotConfirmedException(), "user_not_confirmed"),
        (TooManyRequestsException(), "too_many_attempts"),
        (LimitExceededException(), "too_many_attempts"),
        (
            EndpointConnectionError(endpoint_url="https://example.invalid"),
            "cannot_connect",
        ),
        (SoftwareTokenMFAChallengeException("totp", {}), "unsupported_app_mfa"),
        (ForceChangePasswordException("new password"), "unsupported_new_password"),
        (
            NotImplementedError("The X challenge is not supported"),
            "unsupported_challenge",
        ),
        (RuntimeError("boom"), "unknown"),
    ],
)
async def test_login_error_shows_form_then_recovers(
    hass: HomeAssistant, cognito, error, reason
):
    cognito.authenticate.side_effect = error

    result = await submit(hass, await start_flow(hass), CREDENTIALS)

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "auth"
    assert result["errors"] == {"base": reason}

    cognito.authenticate.side_effect = None
    result = await submit(hass, result, CREDENTIALS)

    assert result["type"] is FlowResultType.CREATE_ENTRY


def field_default(result, name: str):
    for key in result["data_schema"].schema:
        if key == name:
            return key.default() if callable(key.default) else key.default
    raise AssertionError(f"No {name} field")


async def test_error_form_keeps_username_but_not_password(hass: HomeAssistant, cognito):
    cognito.authenticate.side_effect = NotAuthorizedException()

    result = await submit(hass, await start_flow(hass), CREDENTIALS)

    assert result["errors"] == {"base": "invalid_auth"}
    assert field_default(result, CONF_USERNAME) == USERNAME
    assert field_default(result, CONF_PASSWORD) is vol.UNDEFINED


async def test_expired_code_form_does_not_contain_stored_password(
    hass: HomeAssistant, cognito, config_entry
):
    # The expired-code form is rebuilt from the flow's saved data, which
    # holds the password (stored on reauth, then the one just typed)
    config_entry.add_to_hass(hass)
    result = await config_entry.start_reauth_flow(hass)
    cognito.authenticate.side_effect = SMSMFAChallengeException("sms", {})
    result = await submit(hass, result, CREDENTIALS)
    cognito.respond_to_sms_mfa_challenge.side_effect = ExpiredCodeException()

    result = await submit(hass, result, {CONF_MFA_CODE: "123456"})

    assert result["errors"] == {"base": "session_expired"}
    assert field_default(result, CONF_USERNAME) == USERNAME
    assert field_default(result, CONF_PASSWORD) is vol.UNDEFINED


async def test_same_account_twice_aborts(hass: HomeAssistant, cognito, config_entry):
    config_entry.add_to_hass(hass)

    result = await submit(hass, await start_flow(hass), CREDENTIALS)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    cognito.authenticate.assert_not_called()


async def test_sms_code_creates_entry(hass: HomeAssistant, cognito):
    result = await to_mfa_step(hass, cognito)

    result = await submit(hass, result, {CONF_MFA_CODE: "123456"})

    assert result["type"] is FlowResultType.CREATE_ENTRY
    cognito.respond_to_sms_mfa_challenge.assert_called_once_with("123456")
    cognito.confirm_device.assert_not_called()


async def test_sms_code_with_device_key_confirms_device(hass: HomeAssistant, cognito):
    result = await to_mfa_step(hass, cognito)
    cognito.device_key = "device-key"
    cognito.device_group_key = "device-group-key"

    result = await submit(hass, result, {CONF_MFA_CODE: "123456"})

    assert result["type"] is FlowResultType.CREATE_ENTRY
    data = result["data"]
    assert data[CONF_DEVICE_KEY] == "device-key"
    assert data[CONF_DEVICE_GROUP_KEY] == "device-group-key"
    cognito.confirm_device.assert_called_once()
    kwargs = cognito.confirm_device.call_args.kwargs
    assert kwargs["device_password"] == data[CONF_DEVICE_PASSWORD]


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (CodeMismatchException(), "invalid_mfa_code"),
        (TooManyRequestsException(), "too_many_attempts"),
        (LimitExceededException(), "too_many_attempts"),
        (
            EndpointConnectionError(endpoint_url="https://example.invalid"),
            "cannot_connect",
        ),
        (RuntimeError(), "unknown"),
    ],
)
async def test_bad_sms_code_asks_again(hass: HomeAssistant, cognito, error, reason):
    result = await to_mfa_step(hass, cognito)
    cognito.respond_to_sms_mfa_challenge.side_effect = error

    result = await submit(hass, result, {CONF_MFA_CODE: "000000"})

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "mfa_auth"
    assert result["errors"] == {"base": reason}

    cognito.respond_to_sms_mfa_challenge.side_effect = None
    result = await submit(hass, result, {CONF_MFA_CODE: "123456"})

    assert result["type"] is FlowResultType.CREATE_ENTRY


@pytest.mark.parametrize("error", [ExpiredCodeException(), NotAuthorizedException()])
async def test_expired_sms_code_restarts_login(hass: HomeAssistant, cognito, error):
    result = await to_mfa_step(hass, cognito)
    cognito.respond_to_sms_mfa_challenge.side_effect = error

    result = await submit(hass, result, {CONF_MFA_CODE: "123456"})

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "auth"
    assert result["errors"] == {"base": "session_expired"}

    cognito.authenticate.side_effect = None
    result = await submit(hass, result, CREDENTIALS)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    # A used or expired MFA session cannot be reused: login starts over
    assert cognito.create.call_count == 2


async def test_reauth_updates_entry_and_reloads(
    hass: HomeAssistant, cognito, config_entry, mock_setup_entry
):
    config_entry.add_to_hass(hass)

    result = await config_entry.start_reauth_flow(hass)

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "auth"

    result = await submit(
        hass, result, {CONF_USERNAME: USERNAME, CONF_PASSWORD: "new-password"}
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert config_entry.data[CONF_PASSWORD] == "new-password"
    assert config_entry.data[CONF_REFRESH_TOKEN] == "new-refresh-token"
    assert config_entry.data[CONF_COGNITO_USERNAME] == "new-cognito-user"
    assert config_entry.data[CONF_DEVICE_PASSWORD] == ENTRY_DATA[CONF_DEVICE_PASSWORD]
    mock_setup_entry.assert_called_once()


async def test_reauth_reloads_entry(hass: HomeAssistant, cognito, config_entry):
    config_entry.add_to_hass(hass)
    result = await config_entry.start_reauth_flow(hass)

    with patch.object(hass.config_entries, "async_reload") as reload:
        result = await submit(hass, result, CREDENTIALS)

    assert result["reason"] == "reauth_successful"
    reload.assert_awaited_once_with(config_entry.entry_id)


@pytest.mark.parametrize(
    ("error", "reason"),
    [(NotAuthorizedException(), "invalid_auth"), (RuntimeError(), "unknown")],
)
async def test_reauth_error_then_recovers(
    hass: HomeAssistant, cognito, config_entry, error, reason
):
    config_entry.add_to_hass(hass)
    result = await config_entry.start_reauth_flow(hass)
    cognito.authenticate.side_effect = error

    result = await submit(hass, result, CREDENTIALS)

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "auth"
    assert result["errors"] == {"base": reason}

    cognito.authenticate.side_effect = None
    result = await submit(hass, result, CREDENTIALS)
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert config_entry.data[CONF_REFRESH_TOKEN] == "new-refresh-token"


async def test_reauth_with_sms_code(hass: HomeAssistant, cognito, config_entry):
    config_entry.add_to_hass(hass)
    result = await config_entry.start_reauth_flow(hass)
    cognito.authenticate.side_effect = SMSMFAChallengeException("sms", {})

    result = await submit(hass, result, CREDENTIALS)

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "mfa_auth"

    result = await submit(hass, result, {CONF_MFA_CODE: "123456"})
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    cognito.respond_to_sms_mfa_challenge.assert_called_once_with("123456")
    assert config_entry.data[CONF_REFRESH_TOKEN] == "new-refresh-token"


async def test_reauth_as_other_account_is_refused(
    hass: HomeAssistant, cognito, config_entry
):
    config_entry.add_to_hass(hass)
    result = await config_entry.start_reauth_flow(hass)

    result = await submit(
        hass, result, {CONF_USERNAME: "other@example.com", CONF_PASSWORD: "pw"}
    )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "auth"
    assert result["errors"] == {"base": "wrong_account"}
    assert field_default(result, CONF_USERNAME) == USERNAME
    cognito.authenticate.assert_not_called()
    assert config_entry.data[CONF_USERNAME] == USERNAME

    result = await submit(hass, result, CREDENTIALS)
    await hass.async_block_till_done()

    assert result["reason"] == "reauth_successful"


async def test_reauth_username_case_is_ignored(
    hass: HomeAssistant, cognito, config_entry
):
    config_entry.add_to_hass(hass)
    result = await config_entry.start_reauth_flow(hass)

    result = await submit(
        hass,
        result,
        {CONF_USERNAME: f" {USERNAME.upper()} ", CONF_PASSWORD: "password"},
    )
    await hass.async_block_till_done()

    assert result["reason"] == "reauth_successful"
    assert config_entry.data[CONF_USERNAME] == USERNAME
    cognito.create.assert_called_once_with(USERNAME)


async def test_reauth_form_prefills_username(
    hass: HomeAssistant, cognito, config_entry
):
    config_entry.add_to_hass(hass)

    result = await config_entry.start_reauth_flow(hass)

    assert field_default(result, CONF_USERNAME) == USERNAME
    assert field_default(result, CONF_PASSWORD) is vol.UNDEFINED
