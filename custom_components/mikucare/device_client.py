# Modified from https://github.com/fuatakgun/eufy_security/blob/master/custom_components/eufy_security/eufy_security_api/web_socket_client.py
import asyncio
import logging
import traceback

import aiohttp
from aiohttp import WSMessage
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .api import MikuCareApi
from .exceptions import WebSocketConnectionException

_LOGGER = logging.getLogger(__name__)


def _describe_message(message) -> str:
    """Summarise a WebSocket message for logs: topic and event key names only.

    Never includes payload values. Must not raise.
    """
    try:
        data = message.json()
        event = data.get("event")
        keys = sorted(event) if isinstance(event, dict) else []
        return f"topic={data.get('topic')} event_keys={keys}"
    except Exception:
        return "unparseable"


class MikuCareDeviceClient:
    """Websocket client for Miku Care device"""

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: ConfigEntry,
        api: MikuCareApi,
        device_id: str,
        message_callback,
    ):
        self._hass = hass
        self._config_entry = config_entry
        self._device_id = device_id
        self._message_callback = message_callback
        self.api = api
        self.socket: aiohttp.ClientWebSocketResponse = None
        self.task = None

    async def connect(self):
        try:
            _LOGGER.debug("connect: device=%s", self._device_id)
            self.socket = await self.api.session.ws_connect(
                f"wss://api.mikucloud.com/devices/{self._device_id}/events",
                headers=self.api.get_headers(),
                heartbeat=60,
            )
        except Exception as exc:
            raise WebSocketConnectionException(f"{type(exc).__name__}: {exc}") from exc
        # Tied to the config entry so Home Assistant cancels it on unload
        # and shutdown
        self.task = self._config_entry.async_create_background_task(
            self._hass,
            self._process_messages(),
            f"mikucare device {self._device_id} websocket",
        )
        self.task.add_done_callback(self._on_task_done)
        await self._on_open()

    async def disconnect(self):
        _LOGGER.debug("disconnect: device=%s", self._device_id)
        if self.socket is not None:
            await self.socket.close()
            self.socket = None
        if self.task is not None:
            self.task.cancel()
            self.task = None

    async def _on_open(self) -> None:
        _LOGGER.debug("_on_open: device=%s", self._device_id)

    async def _process_messages(self):
        async for msg in self.socket:
            await self._on_message(msg)

    async def _on_message(self, message: WSMessage):
        try:
            _LOGGER.debug(
                "_on_message: device=%s, %s",
                self._device_id,
                _describe_message(message),
            )
            await self._message_callback(message)
        except Exception as err:
            _LOGGER.error(
                "_on_message: %s Error processing message (%s): %s",
                self._device_id,
                _describe_message(message),
                type(err).__name__,
            )
            # Stack frames only: the exception message can carry payload values
            _LOGGER.debug(
                "_on_message: %s Traceback:\n%s",
                self._device_id,
                "".join(traceback.format_tb(err.__traceback__)),
            )

    def _on_task_done(self, task: asyncio.Task) -> None:
        # Retrieve the exception so asyncio does not warn that it was never
        # retrieved. Log the type only: the message can carry payload values.
        if not task.cancelled() and (exc := task.exception()) is not None:
            _LOGGER.debug(
                "_on_task_done: device=%s reader failed: %s",
                self._device_id,
                type(exc).__name__,
            )
        # Socket closed by the server. Clear state so the coordinator's next
        # poll reconnects. Ignore tasks replaced by a newer connection.
        if task is self.task:
            _LOGGER.debug("_on_task_done: device=%s", self._device_id)
            self.socket = None
            self.task = None

    async def send_message(self, message):
        if self.socket is None:
            raise WebSocketConnectionException("Socket is not open")
        await self.socket.send_str(message)
