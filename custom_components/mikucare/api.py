import asyncio
import logging
import math
from datetime import datetime
from datetime import timedelta

from homeassistant.exceptions import ConfigEntryAuthFailed

from .cognito import login as cognito_login
from .exceptions import ApiException
from .exceptions import AuthException
from .pycognito import Cognito

_LOGGER = logging.getLogger(__name__)


def _summarize_device(device) -> dict:
    """Return only the non-identifying fields of a device that are safe to log."""
    device = device or {}
    return {
        "deviceId": device.get("deviceId"),
        "connectionStatus": device.get("connectionStatus"),
        "standbyMode": (device.get("state") or {}).get("standbyMode"),
        "mikuVersion": device.get("mikuVersion"),
    }


BASE_URL = "https://api.mikucloud.com"
TIMEOUT = 60


class MikuCareApi:
    def __init__(
        self,
        cognito: Cognito,
        session,
        password: str,
        device_password: str,
        on_login=None,
    ):
        self.cognito = cognito
        self._on_login = on_login
        self.session = session
        self.access_token = None
        # One coordinator per device shares this API: serialise re-logins so
        # concurrent 401s do not race on the shared Cognito token state
        self._login_lock = asyncio.Lock()

        self._device_password = device_password
        self._password = password

    async def login(self, used_token=None):
        """Log in to Cognito and the Miku API.

        used_token is the access token a failed request was sent with. If
        another caller has already replaced it, skip the login: the caller
        just retries with the new token.
        """
        async with self._login_lock:
            if used_token is not None and used_token != self.access_token:
                _LOGGER.debug("login: token already renewed by another caller")
                return None
            await cognito_login(self.cognito, self._password, self._device_password)
            if self._on_login is not None:
                self._on_login()
            _LOGGER.debug("login: Miku log in")
            user = await self._http(
                context="login",
                path="users/login",
                method="post",
                payload={"cognitoToken": self.cognito.id_token},
            )
            # The response holds the Miku API token: never log its values
            _LOGGER.debug("login: Miku login ok, response fields=%s", sorted(user))

            self.access_token = user["token"]
            return user

    async def list_devices(self):
        response = await self._http(context="list_devices", path="users/me/devices")
        devices = response["devices"]
        _LOGGER.debug(
            "list_devices: devices=%s", [_summarize_device(d) for d in devices]
        )
        return devices

    async def get_device(self, device_id: str):
        response = await self._http(context="get_device", path=f"devices/{device_id}")
        device = response["device"]
        _LOGGER.debug("get_device(%s): device=%s", device_id, _summarize_device(device))
        return device

    async def list_analytics(
        self, device_id: str, start: datetime = None, end: datetime = None
    ):
        if end is None:
            end = datetime.now()
        if start is None:
            start = end - timedelta(minutes=1)
        response = await self._http(
            context="list_analytics",
            path=f"devices/{device_id}/analytics",
            params={
                "from": math.floor(start.timestamp()),
                "until": math.ceil(end.timestamp()),
            },
        )
        data = response["data"]
        _LOGGER.debug("list_analytics(%s): %s samples", device_id, len(data or []))
        return data

    def get_headers(self):
        headers = {}
        if self.access_token:
            headers["authorization"] = f"Bearer {self.access_token}"
        return headers

    async def _call_cognito(self, func, args):
        try:
            loop = asyncio.get_event_loop()
            return await loop.run_in_executor(None, func, *args)
        except (
            self.cognito.client.exceptions.NotAuthorizedException,
            self.cognito.client.exceptions.UserNotFoundException,
        ) as err:
            _LOGGER.warning("call_cognito: Invalid credentials")
            raise ConfigEntryAuthFailed("Invalid credentials") from err

    async def _http(self, context, path, method="get", params=None, payload=None):
        try:
            async with asyncio.timeout(TIMEOUT):
                response = await getattr(self.session, method)(
                    f"{BASE_URL}/{path}",
                    headers=self.get_headers(),
                    params=params,
                    json=payload,
                )
        except Exception as err:
            # Debug only: the caller raises and the coordinator logs once
            _LOGGER.debug(
                "_http: %s %s %s: error=%s",
                context,
                method,
                path,
                err,
            )
            raise err

        json = await response.json()

        status = json.get("statusCode")
        if status is not None:
            if (
                status == 401
                and (json.get("attributes") or {}).get("error") == "Expired token"
            ):
                raise AuthException(json)

            # The body can echo tokens or personal data: keep only these fields
            message = f"{context}: HTTP {status} {json.get('error')}"
            _LOGGER.debug("_http: %s %s: %s", method, path, message)
            raise ApiException(message)

        return json
