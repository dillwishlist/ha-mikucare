"""Shared test data for Miku Care tests."""
import copy

from homeassistant.const import CONF_PASSWORD
from homeassistant.const import CONF_USERNAME

from custom_components.mikucare.const import CONF_COGNITO_USERNAME
from custom_components.mikucare.const import CONF_DEVICE_PASSWORD
from custom_components.mikucare.const import CONF_REFRESH_TOKEN

DEVICE_ID = "device-1"

DEVICE_ACTIVE = {
    "deviceId": DEVICE_ID,
    "subjectName": "Baby",
    "partNumber": "MIKU-2",
    "mikuVersion": "1.0.0",
    "connectionStatus": "connected",
    "state": {"standbyMode": "inactive"},
}
DEVICE_STANDBY = copy.deepcopy(DEVICE_ACTIVE)
DEVICE_STANDBY["state"]["standbyMode"] = "active"
DEVICE_OFFLINE = copy.deepcopy(DEVICE_ACTIVE)
DEVICE_OFFLINE["connectionStatus"] = "disconnected"

ENTRY_DATA = {
    CONF_USERNAME: "user@example.com",
    CONF_PASSWORD: "password",
    CONF_DEVICE_PASSWORD: "device-password",
    CONF_REFRESH_TOKEN: "refresh-token",
    CONF_COGNITO_USERNAME: "cognito-user",
}
