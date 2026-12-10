"""Tests for the device WebSocket client."""
import asyncio
from unittest.mock import AsyncMock
from unittest.mock import MagicMock
from unittest.mock import patch

import pytest

from custom_components.mikucare.device_client import MikuCareDeviceClient
from custom_components.mikucare.exceptions import WebSocketConnectionException


class FakeSocket:
    """A WebSocket whose messages tests push in.

    None ends the stream; an exception is raised from the reader.
    """

    def __init__(self) -> None:
        self.queue: asyncio.Queue = asyncio.Queue()
        self.close = AsyncMock(side_effect=self._close)
        self.send_str = AsyncMock()

    async def _close(self) -> None:
        await self.queue.put(None)

    def __aiter__(self):
        return self

    async def __anext__(self):
        message = await self.queue.get()
        if message is None:
            raise StopAsyncIteration
        if isinstance(message, Exception):
            raise message
        return message


@pytest.fixture
def socket() -> FakeSocket:
    return FakeSocket()


@pytest.fixture
def api(socket) -> MagicMock:
    api = MagicMock()
    api.get_headers.return_value = {"authorization": "Bearer token"}
    api.session.ws_connect = AsyncMock(return_value=socket)
    return api


@pytest.fixture
async def client(hass, config_entry, api):
    client = MikuCareDeviceClient(
        hass, config_entry, api, "device-1", message_callback=AsyncMock()
    )
    yield client
    await client.disconnect()


async def settle() -> None:
    for _ in range(3):
        await asyncio.sleep(0)


async def test_connect_opens_socket(client, api, socket):
    await client.connect()

    api.session.ws_connect.assert_awaited_once_with(
        "wss://api.mikucloud.com/devices/device-1/events",
        headers={"authorization": "Bearer token"},
        heartbeat=60,
    )
    assert client.socket is socket
    assert client.task is not None


async def test_connect_failure_raises(client, api):
    api.session.ws_connect.side_effect = OSError("refused")

    with pytest.raises(WebSocketConnectionException, match="OSError: refused"):
        await client.connect()

    assert client.socket is None


async def test_messages_reach_callback(client, socket):
    await client.connect()

    await socket.queue.put("first")
    await socket.queue.put("second")
    await settle()

    assert [c.args[0] for c in client._message_callback.await_args_list] == [
        "first",
        "second",
    ]


async def test_callback_errors_do_not_stop_processing(client, socket, caplog):
    client._message_callback.side_effect = [ValueError("bad"), None]
    await client.connect()

    await socket.queue.put("bad")
    await socket.queue.put("good")
    await settle()

    assert client._message_callback.await_count == 2
    assert "Error processing message" in caplog.text


async def test_server_close_clears_socket(client, socket):
    await client.connect()
    task = client.task

    await socket.queue.put(None)
    await task
    await settle()

    assert client.socket is None
    assert client.task is None


async def test_reader_task_belongs_to_config_entry(client, hass, config_entry):
    with patch.object(
        config_entry,
        "async_create_background_task",
        wraps=config_entry.async_create_background_task,
    ) as create_task:
        await client.connect()

    create_task.assert_called_once()
    assert create_task.call_args.args[0] is hass
    assert client.task is create_task.return_value


async def test_reader_error_is_logged_and_clears_socket(client, socket, caplog):
    caplog.set_level("DEBUG")
    await client.connect()

    await socket.queue.put(RuntimeError("SECRET-MARKER-123"))
    await settle()

    assert client.socket is None
    assert client.task is None
    assert "reader failed: RuntimeError" in caplog.text
    assert "SECRET-MARKER-123" not in caplog.text


async def test_old_connection_closing_keeps_new_one(client, api):
    old, new = FakeSocket(), FakeSocket()
    api.session.ws_connect.side_effect = [old, new]
    await client.connect()
    old_task = client.task
    # A real ws_connect waits on the network, so the first reader starts
    # before the second connection opens
    await settle()
    await client.connect()

    await old.queue.put(None)
    await old_task
    await settle()

    assert client.socket is new
    assert client.task is not None


async def test_disconnect_closes_socket(client, socket):
    await client.connect()
    task = client.task

    await client.disconnect()
    await settle()

    socket.close.assert_awaited_once()
    assert client.socket is None
    assert client.task is None
    assert task.done()


async def test_disconnect_when_not_connected(client):
    await client.disconnect()

    assert client.socket is None


async def test_send_message(client, socket):
    await client.connect()

    await client.send_message("hello")

    socket.send_str.assert_awaited_once_with("hello")


async def test_send_without_socket_raises(client):
    with pytest.raises(WebSocketConnectionException):
        await client.send_message("hello")


def text_message(payload) -> MagicMock:
    message = MagicMock()
    message.json.return_value = payload
    return message


async def test_message_logs_exclude_event_values(client, socket, caplog):
    caplog.set_level("DEBUG")
    client._message_callback.side_effect = [None, ValueError("SECRET-MARKER-123")]
    await client.connect()

    event = {"topic": "device-1/analytics", "event": {"temp": "SECRET-MARKER-123"}}
    await socket.queue.put(text_message(event))
    await socket.queue.put(text_message(event))
    await settle()

    assert "SECRET-MARKER-123" not in caplog.text
    assert "topic=device-1/analytics event_keys=['temp']" in caplog.text
    assert "Error processing message" in caplog.text
    assert "Traceback" in caplog.text


@pytest.mark.parametrize(
    "payload", [["SECRET-MARKER-123"], {"event": "SECRET-MARKER-123"}]
)
async def test_message_description_handles_odd_shapes(client, socket, caplog, payload):
    caplog.set_level("DEBUG")
    await client.connect()

    await socket.queue.put(text_message(payload))
    await settle()

    assert "SECRET-MARKER-123" not in caplog.text
