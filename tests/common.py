"""Shared test helpers for Miku Care tests."""
from unittest.mock import MagicMock


class NotAuthorizedException(Exception):
    """Stands in for the boto3 Cognito client exception."""


class UserNotFoundException(Exception):
    """Stands in for the boto3 Cognito client exception."""


class CodeMismatchException(Exception):
    """Stands in for the boto3 Cognito client exception."""


class ExpiredCodeException(Exception):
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
    return cognito
