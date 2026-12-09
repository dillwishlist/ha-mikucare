"""
Custom integration to integrate Miku Care with Home Assistant.

For more details about this integration, please refer to
https://github.com/dillwishlist/ha-mikucare
"""
import asyncio
import logging
from functools import partial

from aiohttp import ClientError
from botocore.exceptions import BotoCoreError
from botocore.exceptions import ClientError as BotoClientError
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD
from homeassistant.const import CONF_USERNAME
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import MikuCareApi
from .cognito import create_cognito
from .const import CONF_COGNITO_USERNAME
from .const import CONF_DEVICE_GROUP_KEY
from .const import CONF_DEVICE_KEY
from .const import CONF_DEVICE_PASSWORD
from .const import CONF_REFRESH_TOKEN
from .const import DATA_API
from .const import DATA_COGNITO
from .const import DATA_COORDINATORS
from .const import DOMAIN
from .coordinator import MikuCareDeviceUpdateCoordinator
from .exceptions import BaseMikuCareException

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.SENSOR,
]

_LOGGER: logging.Logger = logging.getLogger(__package__)


async def async_create_data(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
):
    config_data = config_entry.data
    username = config_data.get(CONF_USERNAME)
    password = config_data.get(CONF_PASSWORD)
    device_group_key = config_data.get(CONF_DEVICE_GROUP_KEY)
    device_key = config_data.get(CONF_DEVICE_KEY)
    device_password = config_data.get(CONF_DEVICE_PASSWORD)
    _LOGGER.debug("async_create_data: username %s", username)
    session = async_get_clientsession(hass)

    # boto3 client creation does blocking file I/O, keep it off the event loop
    cognito = await hass.async_add_executor_job(
        partial(
            create_cognito,
            username=config_data.get(CONF_COGNITO_USERNAME) or username,
            refresh_token=config_data.get(CONF_REFRESH_TOKEN),
            device_group_key=device_group_key,
            device_key=device_key,
        )
    )

    def persist_tokens():
        # Save rotated refresh tokens so restarts don't need a new SMS code
        new_data = {
            CONF_REFRESH_TOKEN: cognito.refresh_token,
            CONF_COGNITO_USERNAME: cognito.username,
        }
        if any(config_entry.data.get(k) != v for k, v in new_data.items()):
            hass.config_entries.async_update_entry(
                config_entry, data={**config_entry.data, **new_data}
            )

    api = MikuCareApi(
        cognito, session, password, device_password, on_login=persist_tokens
    )
    await api.login()

    devices = await api.list_devices()
    _LOGGER.debug("async_create_data: Miku found %d devices", len(devices))
    device_coordinators = [
        MikuCareDeviceUpdateCoordinator(hass, config_entry, api, device)
        for device in devices
    ]
    results = await asyncio.gather(
        *[coordinator.connect() for coordinator in device_coordinators],
        return_exceptions=True,
    )
    for coordinator, result in zip(device_coordinators, results, strict=True):
        if isinstance(result, Exception):
            # The coordinator's poll reconnects, so don't fail setup
            _LOGGER.warning(
                "Miku %s: WebSocket connect failed: %s",
                coordinator.device["deviceId"],
                result,
            )

    return {
        DATA_API: api,
        DATA_COGNITO: cognito,
        DATA_COORDINATORS: device_coordinators,
    }


async def async_setup_entry(hass: HomeAssistant, config_entry: ConfigEntry):
    if hass.data.get(DOMAIN) is None:
        hass.data.setdefault(DOMAIN, {})

    try:
        data = await async_create_data(hass, config_entry)
    except (
        BaseMikuCareException,
        BotoClientError,
        BotoCoreError,
        ClientError,
        TimeoutError,
    ) as err:
        # Auth errors were already raised as ConfigEntryAuthFailed.
        # Cloud or network unavailable: let HA retry setup with backoff
        raise ConfigEntryNotReady(f"Miku cloud unavailable: {err}") from err
    hass.data[DOMAIN][config_entry.entry_id] = data

    _async_remove_legacy_switches(hass, config_entry)
    await hass.config_entries.async_forward_entry_setups(config_entry, PLATFORMS)

    return True


def _async_remove_legacy_switches(hass: HomeAssistant, config_entry: ConfigEntry):
    # Power was a read-only switch before 1.2.0; it is now a binary_sensor
    registry = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(registry, config_entry.entry_id):
        if entity.domain == Platform.SWITCH:
            _LOGGER.info("Removing legacy power switch %s", entity.entity_id)
            registry.async_remove(entity.entity_id)


async def async_unload_entry(hass: HomeAssistant, config_entry: ConfigEntry) -> bool:
    coordinators = hass.data[DOMAIN][config_entry.entry_id][DATA_COORDINATORS]
    unloaded = await hass.config_entries.async_unload_platforms(
        config_entry, PLATFORMS
    )
    if unloaded:
        await asyncio.gather(
            *[coordinator.disconnect() for coordinator in coordinators]
        )
        hass.data[DOMAIN].pop(config_entry.entry_id)

    return unloaded


async def async_reload_entry(hass: HomeAssistant, config_entry: ConfigEntry) -> None:
    await async_unload_entry(hass, config_entry)
    await async_setup_entry(hass, config_entry)
