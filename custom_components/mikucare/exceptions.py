"""Exceptions for Miku Care."""


class BaseMikuCareException(Exception):
    """Base exception."""


class AuthException(BaseMikuCareException):
    """Miku auth exception."""


class ApiException(BaseMikuCareException):
    """Miku API returned an error response."""


class WebSocketConnectionException(BaseMikuCareException):
    """Web socket connection exception."""
