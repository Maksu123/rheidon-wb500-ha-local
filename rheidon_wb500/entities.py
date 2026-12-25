"""MQTT topics and Home Assistant discovery."""

from protocol import MIN_CURRENT, SETTINGS, modes

BASE = "rheidon_wb500"
STATUS_TOPIC = f"{BASE}/status"
STATE_TOPIC = f"{BASE}/state"
CURRENT_COMMAND = f"{BASE}/current/set"
CHARGE_COMMAND = f"{BASE}/charge/set"
MODE_COMMAND = f"{BASE}/mode/set"
PLUG_COMMAND = f"{BASE}/plug_now/set"
SETTING_COMMANDS = {f"{BASE}/{key}/set": key for key in SETTINGS}

# key, name, unit, device class, state class
SENSORS = [
    ("status", "Status", None, None, None),
    ("power", "Power", "W", "power", "measurement"),
    ("energy", "Energy", "kWh", "energy", "total_increasing"),
] + [
    (f"{kind}_l{phase}", f"{name} L{phase}", unit, kind, "measurement")
    for kind, name, unit in (("current", "Current", "A"), ("voltage", "Voltage", "V"))
    for phase in (1, 2, 3)
]


def discovery(max_current):
    """Yield (topic, config) for every entity."""
    common = {
        "availability_topic": STATUS_TOPIC,
        "device": {
            "identifiers": [BASE], "name": "Rheidon WB500",
            "manufacturer": "Rheidon", "model": "WB500",
        },
    }
    yield f"homeassistant/number/{BASE}/current/config", dict(
        common, name="Charging current", unique_id=f"{BASE}_current",
        command_topic=CURRENT_COMMAND, state_topic=STATE_TOPIC,
        value_template="{{ value_json.chosen }}", min=MIN_CURRENT, max=max_current,
        step=1, unit_of_measurement="A",
    )
    yield f"homeassistant/switch/{BASE}/charge/config", dict(
        common, name="Charging", unique_id=f"{BASE}_charge",
        command_topic=CHARGE_COMMAND, state_topic=STATE_TOPIC,
        value_template="{{ value_json.charge }}",
    )
    yield f"homeassistant/select/{BASE}/mode/config", dict(
        common, name="Charging mode", unique_id=f"{BASE}_mode",
        command_topic=MODE_COMMAND, state_topic=STATE_TOPIC,
        value_template="{{ value_json.mode }}", options=modes(max_current),
    )
    yield f"homeassistant/switch/{BASE}/plug_now/config", dict(
        common, name="Plug to Start", unique_id=f"{BASE}_plug_now",
        command_topic=PLUG_COMMAND, state_topic=STATE_TOPIC,
        value_template="{{ value_json.plug_now }}",
    )
    for topic, key in SETTING_COMMANDS.items():
        yield f"homeassistant/switch/{BASE}/{key}/config", dict(
            common, name=SETTINGS[key].name, unique_id=f"{BASE}_{key}",
            command_topic=topic, state_topic=STATE_TOPIC,
            value_template="{{ value_json.%s }}" % key, entity_category="config",
        )
    for key, name, unit, device_class, state_class in SENSORS:
        config = dict(
            common, name=name, unique_id=f"{BASE}_{key}", state_topic=STATE_TOPIC,
            value_template="{{ value_json.%s }}" % key,
        )
        if unit:
            config.update(
                unit_of_measurement=unit, device_class=device_class, state_class=state_class
            )
        yield f"homeassistant/sensor/{BASE}/{key}/config", config
