"""Small helpers for the charger messages."""

import json
from collections import namedtuple
from datetime import datetime

MIN_CURRENT = 6

# command, report from the charger, field in ReportInitSnapshot, name in Home Assistant
Setting = namedtuple("Setting", "command report field name")
SETTINGS = {
    "light": Setting(
        "SetLightSensorStatus", "ReportLightSensorStatus", "lightSensor", "Light module"
    ),
    "screen": Setting(
        "SetScreenSensorStatus", "ReportScreenSensorStatus", "screenSensor",
        "Display auto wake-up",
    ),
}


def encode(message):
    return json.dumps(message, separators=(",", ":"))


def now():
    """Local time marked with "Z", like the Rheidon cloud sends it.

    The charger shows the value as is, so real UTC would give a wrong clock.
    The time zone comes from the TZ environment variable.
    """
    return datetime.now().isoformat(timespec="milliseconds") + "Z"


def modes(max_current):
    """MAX charges at 16 A and the current in Plug Now is not verified,
    so both are offered only when the installation takes 16 A."""
    return ["Manual", "Plug Now", "MAX"] if max_current >= 16 else ["Manual"]


def parse_current(value, max_current):
    """Whole amps, or ValueError for an unsafe value."""
    amps = round(float(value))
    if not MIN_CURRENT <= amps <= max_current:
        raise ValueError(f"{amps} A is outside {MIN_CURRENT}-{max_current} A")
    return amps


def measurements(payload):
    """MeterValues payload to flat values. Power and energy are summed over phases."""
    values = {}
    for sample in payload["meterValue"][-1]["sampledValue"]:
        name, phase = sample.get("measurand"), sample.get("phase")
        if phase not in ("L1", "L2", "L3"):
            continue
        number = float(sample["value"])
        if name in ("Voltage", "Current"):
            values[f"{name.lower()}_{phase.lower()}"] = number
        elif name == "Power":
            values["power"] = values.get("power", 0) + number
        elif name == "Energy":
            values["energy"] = round(values.get("energy", 0) + number / 1000, 3)
    return values
