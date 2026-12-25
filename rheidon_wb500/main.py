"""Local server for the charger. Entities go to Home Assistant over MQTT discovery.

Runs as a Home Assistant add-on, or as a plain container (Docker Compose)
configured with environment variables.
"""

import asyncio
import json
import logging
import os
import signal
import urllib.request

import paho.mqtt.client as mqtt
from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

from central import CHARGING, Central
from entities import (
    CHARGE_COMMAND, CURRENT_COMMAND, MODE_COMMAND, PLUG_COMMAND, SENSORS, SETTING_COMMANDS,
    STATE_TOPIC, STATUS_TOPIC, discovery,
)
from protocol import MIN_CURRENT, encode, parse_current

log = logging.getLogger("rheidon")

PORT = 9001
DATA_DIR = os.getenv("DATA_DIR", "/data")
SAVED_FILE = os.path.join(DATA_DIR, "saved.json")

if not os.getenv("SUPERVISOR_TOKEN") and not os.getenv("MQTT_HOST"):
    raise SystemExit("MQTT_HOST is required. Check your .env file.")

def addon_settings():
    """max_current from the add-on options, broker from the supervisor."""
    with open(os.path.join(DATA_DIR, "options.json"), encoding="utf-8") as file:
        max_current = json.load(file)["max_current"]
    request = urllib.request.Request(
        "http://supervisor/services/mqtt",
        headers={"Authorization": f"Bearer {os.environ['SUPERVISOR_TOKEN']}"},
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        return max_current, json.load(response)["data"]


def env_settings():
    """Same settings from the environment, for running outside Home Assistant."""
    env = os.environ
    if not env.get("MQTT_HOST"):
        raise SystemExit("MQTT_HOST is not set")
    max_current = int(env.get("MAX_CURRENT", "16"))
    if not MIN_CURRENT <= max_current <= 16:
        raise SystemExit(f"MAX_CURRENT must be {MIN_CURRENT}-16, not {max_current}")
    return max_current, {
        "host": env["MQTT_HOST"],
        "port": env.get("MQTT_PORT", "1883"),
        "username": env.get("MQTT_USERNAME"),
        "password": env.get("MQTT_PASSWORD"),
    }


def load_saved():
    try:
        with open(SAVED_FILE, encoding="utf-8") as file:
            return json.load(file)
    except (OSError, ValueError):
        return {}


def save(text):
    """Through a temp file, so a power cut does not leave half a file."""
    temp = SAVED_FILE + ".tmp"
    with open(temp, "w", encoding="utf-8") as file:
        file.write(text)
    os.replace(temp, SAVED_FILE)


def log_failure(future):
    if not future.cancelled() and future.exception():
        log.error("Command failed", exc_info=future.exception())


async def main():
    if "SUPERVISOR_TOKEN" in os.environ:
        max_current, broker = addon_settings()
    else:
        max_current, broker = env_settings()
    loop = asyncio.get_running_loop()
    central = Central(max_current, load_saved())
    charger = None
    written = encode(central.saved)

    def publish():
        nonlocal written
        saved = encode(central.saved)
        if saved != written:  # write only on change, SD cards wear out
            save(saved)
            written = saved
        state = {key: None for key, *_ in SENSORS}
        state.update(central.state)
        state["chosen"] = central.saved.get("current")
        state["mode"] = central.state.get("mode")
        for key in ("plug_now", *SETTING_COMMANDS.values()):
            state[key] = {True: "ON", False: "OFF"}.get(central.state.get(key))
        state["charge"] = "ON" if state["status"] in CHARGING else "OFF"
        client.publish(STATE_TOPIC, encode(state), retain=True)

    async def send(message):
        if message is None or charger is None:
            return
        try:
            if message.startswith("[2,"):
                log.info("Sending %s", message)
            await charger.send(message)
        except ConnectionClosed as error:
            log.warning("Send failed: %s", error)

    async def command(topic, value):
        if topic == CURRENT_COMMAND:
            try:
                central.saved["current"] = parse_current(value, max_current)
            except ValueError as error:
                log.warning("Ignoring current %s: %s", value, error)
                return
            if central.manual():
                await send(central.set_current())
            else:  # moving the slider means the user wants Manual mode
                for message in central.set_mode("Manual"):
                    await send(message)
        elif topic == MODE_COMMAND:
            try:
                messages = central.set_mode(value)
            except ValueError as error:
                log.warning("%s", error)
                return
            for message in messages:
                await send(message)
        elif topic == PLUG_COMMAND:
            try:
                await send(central.set_plug_now(value == "ON"))
            except ValueError as error:
                log.warning("%s", error)
        elif topic in SETTING_COMMANDS:
            await send(central.set_setting(SETTING_COMMANDS[topic], value == "ON"))
        elif topic == CHARGE_COMMAND and value == "ON":
            await send(central.start())
        elif topic == CHARGE_COMMAND and value == "OFF":
            message = central.stop()
            if message is None:
                log.warning("No known charging session to stop")
            await send(message)
        publish()

    # MQTT callbacks run in the paho thread, everything else in the asyncio loop.
    def on_connect(client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            log.error("MQTT broker refused the connection: %s", reason_code)
            return
        log.info("Connected to MQTT broker")
        topics = (CURRENT_COMMAND, CHARGE_COMMAND, MODE_COMMAND, PLUG_COMMAND, *SETTING_COMMANDS)
        client.subscribe([(topic, 0) for topic in topics])
        for topic, config in discovery(max_current):
            client.publish(topic, encode(config), retain=True)
        client.publish(STATUS_TOPIC, "online" if charger else "offline", retain=True)
        loop.call_soon_threadsafe(publish)

    def on_message(client, userdata, message):
        if message.retain:  # never replay an old command
            return
        future = asyncio.run_coroutine_threadsafe(
            command(message.topic, message.payload.decode()), loop
        )
        future.add_done_callback(log_failure)

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    if broker.get("username"):
        client.username_pw_set(broker["username"], broker.get("password"))
    client.will_set(STATUS_TOPIC, "offline", retain=True)
    client.on_connect = on_connect
    client.on_message = on_message
    client.connect_async(broker["host"], int(broker["port"]))
    client.loop_start()

    async def handle(connection):
        nonlocal charger
        previous, charger = charger, connection
        central.new_connection()
        if previous:
            await previous.close()
        log.info("Charger connected: %s", connection.request.path)
        client.publish(STATUS_TOPIC, "online", retain=True)
        try:
            async for raw in connection:
                for reply in central.handle(raw):
                    await send(reply)
                publish()
        except ConnectionClosed as error:
            log.warning("Connection ended: %s", error)
        finally:
            if charger is connection:
                charger = None
                client.publish(STATUS_TOPIC, "offline", retain=True)
            log.info("Charger disconnected")

    # As PID 1 in a container SIGTERM is ignored unless handled.
    stop = asyncio.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)

    async with serve(handle, "0.0.0.0", PORT):
        log.info("Listening on port %d", PORT)
        await stop.wait()
    log.info("Stopping")
    client.publish(STATUS_TOPIC, "offline", retain=True)  # a clean disconnect skips the will
    client.disconnect()
    client.loop_stop()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    asyncio.run(main())
