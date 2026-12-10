"""Tests for MikuCareDeviceData: parsing device and WebSocket payloads."""
from datetime import timedelta
from unittest.mock import MagicMock
from unittest.mock import patch

import pytest

from .const import DEVICE_ACTIVE
from .const import DEVICE_OFFLINE
from .const import DEVICE_STANDBY
from custom_components.mikucare.coordinator import ANALYTICS_MAX_AGE
from custom_components.mikucare.coordinator import MikuCareDeviceData

ANALYTICS = {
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

ANALYTICS_FIELDS = [
    "breaths",
    "humidity",
    "state",
    "temperature",
    "illuminance_avg",
    "illuminance_max",
    "illuminance_min",
    "sound_avg",
    "sound_max",
    "sound_min",
    "speaker_state",
]
LIVE_FIELDS = [*ANALYTICS_FIELDS, "algorithm_state", "crib_state"]


@pytest.fixture
def clock():
    """Replace the coordinator's monotonic clock with one tests can set."""
    fake_time = MagicMock()
    fake_time.monotonic.return_value = 1000.0
    with patch("custom_components.mikucare.coordinator.time", fake_time):
        yield fake_time


def test_new_data_is_empty():
    data = MikuCareDeviceData()

    assert data.power is None
    assert data.analytics_received is None
    for field in LIVE_FIELDS:
        assert getattr(data, field) is None


def test_analytics_fields_are_mapped(clock):
    data = MikuCareDeviceData()

    data.update_from_analytics_data(ANALYTICS)

    assert data.breaths == 32
    assert data.humidity == 45
    assert data.state == "sleeping"
    assert data.temperature == 21.5
    assert data.illuminance_avg == 3
    assert data.illuminance_max == 5
    assert data.illuminance_min == 1
    assert data.sound_avg == 30
    assert data.sound_max == 40
    assert data.sound_min == 20
    assert data.speaker_state == "music"
    assert data.analytics_update_time.timestamp() == ANALYTICS["time"]
    assert data.analytics_received == 1000.0


@pytest.mark.parametrize(
    ("sound_state", "expected"),
    [(0, "none"), (1, "music"), (2, "streaming"), (7, 7), (None, None)],
)
def test_speaker_state_mapping(clock, sound_state, expected):
    data = MikuCareDeviceData()

    data.update_from_analytics_data({**ANALYTICS, "soundState": sound_state})

    assert data.speaker_state == expected


def test_unknown_state_passes_through(clock):
    data = MikuCareDeviceData()

    data.update_from_analytics_data({**ANALYTICS, "state": "awake"})

    assert data.state == "awake"


@pytest.mark.parametrize("payload", [None, {}])
def test_empty_analytics_clears_fields(clock, payload):
    data = MikuCareDeviceData()
    data.update_from_analytics_data(ANALYTICS)

    data.update_from_analytics_data(payload)

    assert data.analytics_received is None
    assert data.analytics_update_time.timestamp() == 0
    for field in ANALYTICS_FIELDS:
        assert getattr(data, field) is None


def test_analytics_with_null_time_uses_epoch(clock):
    data = MikuCareDeviceData()

    data.update_from_analytics_data({"time": None})

    assert data.analytics_update_time.timestamp() == 0


def test_rnd_data_fields_are_mapped():
    data = MikuCareDeviceData()

    data.update_from_rnd_data({"algo_state": 3, "crib_state": "in_crib"})

    assert data.algorithm_state == 3
    assert data.crib_state == "in_crib"


@pytest.mark.parametrize("payload", [None, {}])
def test_empty_rnd_data_clears_fields(payload):
    data = MikuCareDeviceData()
    data.update_from_rnd_data({"algo_state": 3, "crib_state": "in_crib"})

    data.update_from_rnd_data(payload)

    assert data.algorithm_state is None
    assert data.crib_state is None


def test_active_device_is_powered_and_keeps_live_data(clock):
    data = MikuCareDeviceData()
    data.update_from_analytics_data(ANALYTICS)

    data.update_from_device(DEVICE_ACTIVE)

    assert data.power is True
    assert data.breaths == 32


@pytest.mark.parametrize(
    ("device", "power"),
    [
        (DEVICE_STANDBY, False),
        (DEVICE_OFFLINE, None),
        ({**DEVICE_ACTIVE, "state": {}}, False),
        ({**DEVICE_ACTIVE, "state": None}, False),
        ({}, None),
        (None, None),
    ],
)
def test_unpowered_device_clears_live_data(clock, device, power):
    data = MikuCareDeviceData()
    data.update_from_analytics_data(ANALYTICS)
    data.update_from_rnd_data({"algo_state": 3, "crib_state": "in_crib"})

    data.update_from_device(device)

    assert data.power is power
    assert data.analytics_received is None
    for field in LIVE_FIELDS:
        assert getattr(data, field) is None


def test_no_analytics_is_stale():
    data = MikuCareDeviceData()

    assert data.analytics_age() == timedelta.max
    assert data.analytics_stale()


def test_analytics_go_stale_after_max_age(clock):
    data = MikuCareDeviceData()
    data.update_from_analytics_data(ANALYTICS)
    max_age = ANALYTICS_MAX_AGE.total_seconds()

    clock.monotonic.return_value = 1000.0 + max_age
    assert data.analytics_age() == ANALYTICS_MAX_AGE
    assert not data.analytics_stale()

    clock.monotonic.return_value = 1000.0 + max_age + 1
    assert data.analytics_stale()
