"""Shared test helpers for Miku Care tests."""
from unittest.mock import MagicMock

from aiohttp import WSMsgType
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .const import DEVICE_ID
from custom_components.mikucare.const import DOMAIN


def entity_id(
    hass: HomeAssistant, platform: str, key: str, device_id: str = DEVICE_ID
) -> str | None:
    """Find an entity by unique ID: entity IDs vary across HA versions."""
    return er.async_get(hass).async_get_entity_id(
        platform, DOMAIN, f"{device_id}_{key}"
    )


class NotAuthorizedException(Exception):
    """Stands in for the boto3 Cognito client exception."""


class UserNotFoundException(Exception):
    """Stands in for the boto3 Cognito client exception."""


class CodeMismatchException(Exception):
    """Stands in for the boto3 Cognito client exception."""


class ExpiredCodeException(Exception):
    """Stands in for the boto3 Cognito client exception."""


class TooManyRequestsException(Exception):
    """Stands in for the boto3 Cognito client exception."""


class LimitExceededException(Exception):
    """Stands in for the boto3 Cognito client exception."""


class PasswordResetRequiredException(Exception):
    """Stands in for the boto3 Cognito client exception."""


class UserNotConfirmedException(Exception):
    """Stands in for the boto3 Cognito client exception."""


def make_cognito() -> MagicMock:
    """A fake Cognito whose client exposes real exception classes.

    The integration catches cognito.client.exceptions.*, which must be
    exception classes for except clauses to work.
    """
    cognito = MagicMock()
    exceptions = cognito.client.exceptions
    exceptions.NotAuthorizedException = NotAuthorizedException
    exceptions.UserNotFoundException = UserNotFoundException
    exceptions.CodeMismatchException = CodeMismatchException
    exceptions.ExpiredCodeException = ExpiredCodeException
    exceptions.TooManyRequestsException = TooManyRequestsException
    exceptions.LimitExceededException = LimitExceededException
    exceptions.PasswordResetRequiredException = PasswordResetRequiredException
    exceptions.UserNotConfirmedException = UserNotConfirmedException
    return cognito


def ws_message(topic: str, event: dict, msg_type=WSMsgType.TEXT) -> MagicMock:
    """A WebSocket message as the device client hands it to callbacks."""
    message = MagicMock()
    message.type = msg_type
    message.json.return_value = {"topic": topic, "event": event}
    return message
