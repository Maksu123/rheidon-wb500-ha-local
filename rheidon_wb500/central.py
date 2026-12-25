"""OCPP 1.6 style protocol of the Rheidon WB500 charger. No network I/O here."""

import itertools
import json
import logging
import time

from protocol import MIN_CURRENT, SETTINGS, encode, measurements, modes, now, parse_current

log = logging.getLogger("rheidon")

CHARGING = ("Charging", "SuspendedEV", "SuspendedEVSE")
VENDOR_ACTIONS = (
    "ReportCurrent",
    "ReportInitSnapshot",
    "ReportChargeDelay",
    "ReportAC500PairStatus",
    "ReportAC500Status",
    "ReportChargingModeRequest",
    "ReportAC500PVEnableRequest",
    "ReportPlugNowRequest",
    "UploadCardInfo",
) + tuple(setting.report for setting in SETTINGS.values())
ACCEPTED = {"idTagInfo": {"status": "Accepted"}}


class Central:
    """Answers the charger and builds commands.

    `saved` survives restarts: "current" and "mode" chosen by the user,
    "transaction" id of the running session.
    """

    def __init__(self, max_current, saved):
        self.max_current = max_current
        self.saved = saved
        if "current" in saved:
            # max_current may have been lowered after the value was saved.
            saved["current"] = min(saved["current"], max_current)
        self.state = {}
        self._ids = itertools.count(int(time.time()) * 100)
        self._pending = {}  # message id -> (action, payload)

    def new_connection(self):
        """Commands sent on an old connection will never be answered."""
        self._pending.clear()

    def _call(self, action, payload):
        message_id = str(next(self._ids))
        self._pending[message_id] = (action, payload)
        return encode([2, message_id, action, payload])

    def manual(self):
        """The chosen current only applies in Manual mode."""
        return self.state.get("mode", "Manual") == "Manual"

    def set_current(self):
        """SetCurrent with the chosen value, or None if it must not be sent."""
        if "current" not in self.saved or not self.manual():
            return None
        amps = parse_current(self.saved["current"], self.max_current)
        return self._call("SetCurrent", {"connectorId": 1, "current": amps})

    def set_mode(self, mode):
        """Messages that change the mode, same as the Rheidon cloud sends."""
        if mode not in modes(self.max_current):
            raise ValueError(f"Mode {mode} is not available")
        self.saved["mode"] = mode
        messages = [self._call("SetChargingModeRequest", {"chargingMode": mode, "connectorId": 1})]
        if mode == "MAX":
            messages.append(self._call("SetCurrent", {"connectorId": 1, "current": self.max_current}))
        return messages

    def set_plug_now(self, enabled):
        """Plug to Start: charging begins when the car is plugged in, first at 16 A."""
        if enabled and self.max_current < 16:
            raise ValueError("Plug to Start needs max_current 16")
        return self._call("SetPlugNowRequest", {"connectorId": 1, "plugNow": enabled})

    def set_setting(self, key, enabled):
        return self._call(SETTINGS[key].command, {"connectorId": 1, "sensorEnabled": enabled})

    def start(self):
        wanted = self.saved.get("current", MIN_CURRENT)
        if self.state.get("mode") == "MAX":
            wanted = self.max_current
        amps = parse_current(wanted, self.max_current)
        # Without chargingRate the charger starts at 16 A.
        return self._call(
            "RemoteStartTransaction",
            {"connectorId": 1, "chargingRate": amps, "idTag": "HomeAssistant"},
        )

    def stop(self):
        if "transaction" not in self.saved:
            return None
        return self._call("RemoteStopTransaction", {"transactionId": self.saved["transaction"]})

    def handle(self, raw):
        """Process one message from the charger, return the messages to send."""
        try:
            # Firmware appends a stray "}" to some messages, so read only the first value.
            message = json.JSONDecoder().raw_decode(raw.strip())[0]
            kind, message_id = message[0], message[1]
            if kind == 2:
                payload = message[3] if len(message) > 3 else {}  # Heartbeat has none
                return self._request(message_id, message[2], payload)
            return self._response(message_id, kind, message)
        except (ValueError, IndexError, KeyError, TypeError, AttributeError) as error:
            log.warning("Could not handle message (%s): %s", error, raw)
        return []

    def _response(self, message_id, kind, message):
        action, payload = self._pending.pop(message_id, (None, None))
        if action is None:
            return []
        if kind != 3 or message[2].get("status") != "Accepted":
            log.warning("Charger refused %s %s: %s", action, payload, message[2:])
            return []
        log.info("Charger accepted %s", action)
        for key, setting in SETTINGS.items():
            if action == setting.command:
                self.state[key] = payload["sensorEnabled"]
        if action == "SetCurrent":
            self.state["current"] = payload["current"]
        elif action == "SetPlugNowRequest":
            self.state["plug_now"] = payload["plugNow"]
        elif action == "SetChargingModeRequest":
            self.state["mode"] = payload["chargingMode"]
            command = self.set_current()  # back in Manual: restore the chosen current
            return [command] if command else []
        return []

    def _request(self, message_id, action, payload):
        result = {}
        extra = []
        if action == "BootNotification":
            result = {"currentTime": now(), "interval": 30, "status": "Accepted"}
        elif action == "Heartbeat":
            result = {"currentTime": now()}
        elif action == "Authorize":
            result = ACCEPTED
        elif action == "StatusNotification":
            extra = self._status(payload["status"])
        elif action == "MeterValues":
            values = measurements(payload)
            log.info("MeterValues %s", values)
            self.state.update(values)
            if "transactionId" in payload:
                self.saved["transaction"] = payload["transactionId"]
        elif action == "StartTransaction":
            self.saved["transaction"] = int(time.time())
            result = dict(ACCEPTED, transactionId=self.saved["transaction"])
        elif action == "StopTransaction":
            self.saved.pop("transaction", None)
            result = ACCEPTED
        elif action in VENDOR_ACTIONS:
            result = {"status": "Accepted"}
            extra = self._vendor(action, payload)
        else:
            log.warning("Unknown action from charger: %s", action)
            return [encode([4, message_id, "NotImplemented", "", {}])]
        return [encode([3, message_id, result])] + extra

    def _vendor(self, action, payload):
        for key, setting in SETTINGS.items():
            if action == setting.report:
                self.state[key] = payload["sensorEnabled"]
        if action == "ReportInitSnapshot":
            return self._snapshot(payload)
        if action == "ReportPlugNowRequest":
            self.state["plug_now"] = payload["plugNow"]
        elif action == "ReportChargingModeRequest":
            self.state["mode"] = payload["chargingMode"]
        elif action == "ReportCurrent":
            return self._reported_current(payload.get("current"))
        return []

    def _snapshot(self, payload):
        """Sent after every connect. Puts back what was chosen in Home Assistant."""
        for key, setting in SETTINGS.items():
            self.state[key] = payload.get(setting.field)
        mode = payload.get("chargingMode", "Manual")
        self.state["mode"] = mode
        self.state["plug_now"] = payload.get("plugNow")
        messages = self._status(payload["status"])
        messages += self._reported_current(payload.get("setCurrent"))
        if mode != "Manual" and mode != self.saved.get("mode"):
            messages += self.set_mode("Manual")
        if payload.get("plugNow") and self.max_current < 16:
            messages.append(self.set_plug_now(False))  # not safe below 16 A
        return messages

    def _status(self, status):
        started = status == "Charging" and self.state.get("status") != "Charging"
        self.state["status"] = status
        command = self.set_current() if started else None
        return [command] if command else []

    def _reported_current(self, amps):
        """Restore the chosen current if the charger picked another one."""
        if amps is None:
            return []
        self.state["current"] = amps
        wanted = self.saved.get("current")
        already_sent = any(action == "SetCurrent" for action, _ in self._pending.values())
        if wanted is None or wanted == amps or already_sent or not self.manual():
            return []
        return [self.set_current()]
