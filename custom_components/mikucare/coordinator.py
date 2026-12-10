"""Miku Care Coordinator"""
import asyncio
import logging
import time
from datetime import timedelta
from typing import Any

from aiohttp import ClientError
from aiohttp import WSMessage
from aiohttp import WSMsgType
from botocore.exceptions import BotoCoreError
from botocore.exceptions import ClientError as BotoClientError
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.helpers.update_coordinator import UpdateFailed

from .api import MikuCareApi
from .const import DOMAIN
from .device_client import MikuCareDeviceClient
from .exceptions import AuthException
from .exceptions import BaseMikuCareException
from .exceptions import WebSocketConnectionException


ALGO_STATE_MAP = {}
CRIB_STATE_MAP = {}
STATE_MAP = {"breathing": "sleeping"}
SPEAKER_STATE_MAP = {
    0: "none",
    1: "music",
    2: "streaming",
}

# Analytics arrive about once a minute over the WebSocket. Older data is
# cleared rather than reported as current.
ANALYTICS_MAX_AGE = timedelta(minutes=3)

_LOGGER: logging.Logger = logging.getLogger(__package__)


async def async_call_with_retry(api, func, args=None):
    if args is None:
        args = []
    # The token this request is sent with: login() skips if it has changed
    used_token = api.access_token
    try:
        return await func(*args)
    except AuthException:
        await api.login(used_token)
        return await func(*args)
    except asyncio.TimeoutError:
        # Retry for timeouts
        return await func(*args)


class MikuCareDeviceData:
    def __init__(
        self,
    ) -> None:
        # Analytics
        # Local monotonic receive time: immune to DST and device clock skew
        self.analytics_received: float | None = None
        self.breaths = None
        self.humidity = None
        self.state = None
        self.temperature = None
        self.illuminance_avg = None
        self.illuminance_max = None
        self.illuminance_min = None
        self.sound_avg = None
        self.sound_max = None
        self.sound_min = None
        self.speaker_state = None
        # device
        self.power = None
        # rnd_data
        self.algorithm_state = None
        self.crib_state = None

    def update_from_analytics_data(
        self,
        data: None | dict[str:Any] = None,
    ) -> None:
        if data is None:
            data = {}

        self.analytics_received = time.monotonic() if data else None
        self.breaths = data.get("bpm")
        self.humidity = data.get("humid")
        state = data.get("state")
        self.state = STATE_MAP.get(state, state)
        self.temperature = data.get("temp")
        self.illuminance_avg = data.get("lux")
        self.illuminance_max = data.get("maxLux")
        self.illuminance_min = data.get("minLux")
        self.sound_avg = data.get("avgSound")
        self.sound_max = data.get("maxSound")
        self.sound_min = data.get("minSound")
        sound_state = data.get("soundState")
        self.speaker_state = SPEAKER_STATE_MAP.get(sound_state, sound_state)

    def update_from_device(
        self,
        data: None | dict[str:Any] = None,
    ) -> None:
        if data is None:
            data = {}

        if data.get("connectionStatus") == "connected":
            self.power = (data.get("state") or {}).get("standbyMode") == "inactive"
        else:
            self.power = None
        if not self.power:
            # In standby or offline: no live readings to report
            self.clear_live_data()

    def clear_live_data(self) -> None:
        self.update_from_analytics_data({})
        self.update_from_rnd_data({})

    def analytics_stale(self) -> bool:
        return self.analytics_age() > ANALYTICS_MAX_AGE

    def analytics_age(self) -> timedelta:
        if self.analytics_received is None:
            return timedelta.max
        return timedelta(seconds=time.monotonic() - self.analytics_received)

    def update_from_rnd_data(
        self,
        data: None | dict[str:Any] = None,
    ) -> None:
        if data is None:
            data = {}

        algorithm_state = data.get("algo_state")
        self.algorithm_state = ALGO_STATE_MAP.get(algorithm_state, algorithm_state)
        crib_state = data.get("crib_state")
        self.crib_state = CRIB_STATE_MAP.get(crib_state, crib_state)


class MikuCareDeviceUpdateCoordinator(DataUpdateCoordinator):
    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: ConfigEntry,
        api: MikuCareApi,
        device,
    ) -> None:
        self.api = api
        self.device = device

        device_id = device["deviceId"]
        self.client = MikuCareDeviceClient(
            hass,
            config_entry,
            api,
            device_id,
            message_callback=self._message_callback,
        )

        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name=f"{DOMAIN}-device-{device_id}",
            update_interval=timedelta(minutes=1),
        )
        # Must come after __init__
        self.data = MikuCareDeviceData()
        self.data.update_from_device(device)

    async def connect(
        self,
    ):
        await self.client.connect()

    async def _async_update_data(self) -> MikuCareDeviceData:
        try:
            device = await async_call_with_retry(
                self.api, self.api.get_device, [self.device["deviceId"]]
            )
        except (
            BaseMikuCareException,
            BotoClientError,
            BotoCoreError,
            ClientError,
            TimeoutError,
        ) as err:
            raise UpdateFailed(f"Miku device poll failed: {err}") from err
        if device is None:
            # Keep the existing data object: callbacks and later polls use it
            raise UpdateFailed("Miku device poll returned no device")

        self.device = device
        self.data.update_from_device(device)

        if self.data.power:
            # We should get analytics data every minute, close and reopen client if no data for 2 minutes
            if self.client.socket is not None and self.data.analytics_age() > timedelta(
                minutes=2
            ):
                _LOGGER.debug(
                    "_async_update_data: Analytics data is more than 2 minutes old. Closing client."
                )
                await self.client.disconnect()
            if self.client.socket is None:
                # Re-connect web-socket if not in standby
                try:
                    await self.connect()
                except WebSocketConnectionException as err:
                    # Keep the device poll result; retry on the next poll
                    _LOGGER.warning("Miku WebSocket reconnect failed: %s", err)
            if self.data.analytics_stale():
                _LOGGER.debug("_async_update_data: Clearing stale analytics data")
                self.data.clear_live_data()
        return self.data

    async def _message_callback(self, message: WSMessage):
        if message.type == WSMsgType.TEXT:
            data = message.json()
            if not isinstance(data, dict):
                return
            if not isinstance(data.get("event"), (dict, type(None))):
                return
            topic = data.get("topic")
            device_id = self.device["deviceId"]
            if topic == f"{device_id}/analytics":
                self.data.update_from_analytics_data(data.get("event"))
                self._set_updated_data(self.data)
            if topic == f"{device_id}/rnd_data":
                self.data.update_from_rnd_data(data.get("event"))
                self._set_updated_data(self.data)

    def _set_updated_data(self, data: MikuCareDeviceData) -> None:
        self.data = data
        # Leave last_update_success to the REST poll: setting it here made
        # entities flap between unavailable and available during a cloud
        # outage and reset the coordinator's log-once logic. Do not use
        # async_set_updated_data either: it reschedules the poll on every
        # message, so power/standby would never refresh.
        self.async_update_listeners()

    async def disconnect(self):
        await self.client.disconnect()
