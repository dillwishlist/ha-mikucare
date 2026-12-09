"""Tests for the Miku Care sensor and binary sensor entities."""
import pytest
from homeassistant.components.sensor import ATTR_STATE_CLASS
from homeassistant.const import ATTR_DEVICE_CLASS
from homeassistant.const import ATTR_UNIT_OF_MEASUREMENT
from homeassistant.const import STATE_OFF
from homeassistant.const import STATE_ON
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.const import STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .common import entity_id
from .common import ws_message
from .const import DEVICE_ACTIVE
from .const import DEVICE_ID
from .const import DEVICE_OFFLINE
from .const import DEVICE_STANDBY
from custom_components.mikucare.const import DATA_COORDINATORS
from custom_components.mikucare.const import DOMAIN
from custom_components.mikucare.sensor import SENSORS

FULL_ANALYTICS = {
    "time": 1_700_000_000,
    "bpm": 32,
    "humid": 45,
    "state": "breathing",
    "temp": 21.5,
    "lux": 3,
    "maxLux": 5,
    "minLux": 1,
    "avgSound": 30,
    "maxSound": 40,
    "minSound": 20,
    "soundState": 1,
}


async def setup_integration(hass: HomeAssistant, config_entry) -> None:
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()


def state(hass: HomeAssistant, platform: str, key: str):
    return hass.states.get(entity_id(hass, platform, key))


async def test_entities_belong_to_one_device(
    hass: HomeAssistant, config_entry, mock_api, mock_client_cls
):
    await setup_integration(hass, config_entry)

    (device,) = dr.async_entries_for_config_entry(
        dr.async_get(hass), config_entry.entry_id
    )
    assert (DOMAIN, DEVICE_ID) in device.identifiers
    assert device.name == "Baby Miku"
    assert device.manufacturer == "Miku"
    assert device.model == "MIKU-2"
    assert device.sw_version == "1.0.0"

    entities = er.async_entries_for_device(er.async_get(hass), device.id)
    assert sorted(e.unique_id for e in entities) == sorted(
        [f"{DEVICE_ID}_power"] + [f"{DEVICE_ID}_{s['key']}" for s in SENSORS]
    )


@pytest.mark.parametrize(
    ("key", "unit", "device_class", "state_class"),
    [
        ("breaths", "bpm", None, "measurement"),
        ("humidity", "%", "humidity", "measurement"),
        ("temperature", "°C", "temperature", "measurement"),
        ("illuminance_avg", "lx", "illuminance", "measurement"),
        ("sound_avg", None, None, "measurement"),
        ("state", None, None, None),
    ],
)
async def test_sensor_units_and_classes(
    hass: HomeAssistant,
    config_entry,
    mock_api,
    mock_client_cls,
    key,
    unit,
    device_class,
    state_class,
):
    await setup_integration(hass, config_entry)

    attributes = state(hass, "sensor", key).attributes
    assert attributes.get(ATTR_UNIT_OF_MEASUREMENT) == unit
    assert attributes.get(ATTR_DEVICE_CLASS) == device_class
    assert attributes.get(ATTR_STATE_CLASS) == state_class


async def test_sensors_show_live_readings(
    hass: HomeAssistant, config_entry, mock_api, mock_client_cls
):
    await setup_integration(hass, config_entry)
    send = mock_client_cls.call_args.kwargs["message_callback"]

    await send(ws_message(f"{DEVICE_ID}/analytics", FULL_ANALYTICS))
    await hass.async_block_till_done()

    expected = {
        "breaths": "32",
        "humidity": "45",
        "state": "sleeping",
        "temperature": "21.5",
        "illuminance_avg": "3",
        "illuminance_max": "5",
        "illuminance_min": "1",
        "sound_avg": "30",
        "sound_max": "40",
        "sound_min": "20",
        "speaker_state": "music",
    }
    assert {key: state(hass, "sensor", key).state for key in expected} == expected


async def test_sensors_without_readings_are_unknown(
    hass: HomeAssistant, config_entry, mock_api, mock_client_cls
):
    await setup_integration(hass, config_entry)

    for sensor in SENSORS:
        assert state(hass, "sensor", sensor["key"]).state == STATE_UNKNOWN


@pytest.mark.parametrize(
    ("device_state", "expected"),
    [(None, STATE_ON), (DEVICE_STANDBY, STATE_OFF)],
)
async def test_power_sensor(
    hass: HomeAssistant,
    config_entry,
    mock_api,
    mock_client_cls,
    device,
    device_state,
    expected,
):
    if device_state is not None:
        device.update(device_state)

    await setup_integration(hass, config_entry)

    power = state(hass, "binary_sensor", "power")
    assert power.state == expected
    assert power.attributes[ATTR_DEVICE_CLASS] == "power"


async def test_standby_sensors_are_unknown(
    hass: HomeAssistant, config_entry, mock_api, mock_client_cls, device
):
    device.update(DEVICE_STANDBY)

    await setup_integration(hass, config_entry)

    assert state(hass, "binary_sensor", "power").state == STATE_OFF
    assert state(hass, "sensor", "breaths").state == STATE_UNKNOWN


async def test_offline_monitor_is_unavailable(
    hass: HomeAssistant, config_entry, mock_api, mock_client_cls, device
):
    device.update(DEVICE_OFFLINE)

    await setup_integration(hass, config_entry)

    assert state(hass, "binary_sensor", "power").state == STATE_UNAVAILABLE
    for sensor in SENSORS:
        assert state(hass, "sensor", sensor["key"]).state == STATE_UNAVAILABLE


async def test_monitor_coming_online_becomes_available(
    hass: HomeAssistant, config_entry, mock_api, mock_client_cls, device
):
    device.update(DEVICE_OFFLINE)
    await setup_integration(hass, config_entry)
    coordinator = hass.data[DOMAIN][config_entry.entry_id][DATA_COORDINATORS][0]

    device.update(DEVICE_ACTIVE)
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    assert state(hass, "binary_sensor", "power").state == STATE_ON
    assert state(hass, "sensor", "breaths").state == STATE_UNKNOWN
