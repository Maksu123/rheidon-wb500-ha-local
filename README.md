# Rheidon WB500 local control for Home Assistant

A Home Assistant add-on that takes the place of the Rheidon cloud for the WB500
wall charger. The charger keeps its original firmware. Your router redirects its
cloud connection to the add-on.

**Unofficial project.** Not affiliated with or supported by Rheidon. A firmware
update can break it at any time. Use at your own risk.

## Safety

- The charger can start at 16 A before the add-on corrects it, for example with
  Plug to Start or a start from the charger itself.
- Port 9001 has no authentication or encryption, and the charger's own protocol
  is unencrypted. Use it only in a trusted network, preferably with the charger
  in a separate IoT network. Never expose the port to the internet.

## Tested with

| Item | Value |
|---|---|
| Charger | WB500-11K-C-EU (3 phase, 11 kW) |
| Charger firmware | 2.2.0.2.2.3 |

Other models and firmware versions are untested.

## Features

- Start and stop charging
- Charging current 6-16 A, remembered and used for the next start
- Charging mode: Manual, Plug Now, MAX
- Plug to Start, light module, display auto wake-up
- Status, power, energy, current and voltage per phase
- Sets the date and time on the charger

## Requirements

- MQTT broker and the MQTT integration in Home Assistant
- A router that can do destination NAT (DNAT)
  (Might also work with adguard-home/pihole)
- Charger connected to your Wi-Fi

## Installation

Two ways, same code. Pick one.

### Home Assistant add-on

Needs Home Assistant OS or another install with add-on support, and the
Mosquitto broker add-on.

1. Add-on store > **Repositories**, add the URL of this repository.
2. Install **Rheidon WB500**.
3. In **Configuration** set `max_current` to what your installation allows.
4. Start it, enable **Start on boot** and **Watchdog**.

### Docker Compose

For Home Assistant Container, or to run it on another machine. Any MQTT
broker that Home Assistant also uses will do.

```sh
cp .env.example .env    # set MQTT_HOST, credentials, MAX_CURRENT, TZ
docker compose up -d --build
```

The chosen current and the running session are kept in the `data` volume.
In the router rule below, use the Docker host IP instead of the Home Assistant IP.

| Variable | Default | |
|---|---|---|
| `MQTT_HOST` | - | required |
| `MQTT_PORT` | `1883` | |
| `MQTT_USERNAME`, `MQTT_PASSWORD` | empty | |
| `MAX_CURRENT` | `16` | 6-16 A |
| `TZ` | UTC | charger clock is set from this |

## Router rule

Give the charger and Home Assistant (or the Docker host) a fixed IP address.
Then add a destination NAT rule:

| Field | Value |
|---|---|
| Interface | the network the charger is in |
| Protocol | TCP |
| Source | charger IP |
| Destination | `8.211.24.170`, port `7073` | 
| Translated to | Home Assistant or Docker host IP, port `9001` |

In UniFi: **Settings > Policy Table > Create New Policy > NAT > Dest. NAT**.

The cloud address is what the tested charger used. Check yours in the router's
connection list, it may differ by region or firmware.

Keep the charger in a different subnet than the add-on. In the same subnet
a DNAT rule alone is usually not enough.

Restart the charger (switch its fuse off and on) so that it reconnects. The
**Rheidon WB500** device then appears under the MQTT integration.

Also good idea to block the Internet from the charger.

## Using the Rheidon app again

The app cannot see the charger while the rule is active.

1. Pause the router rule.
2. Restart the add-on (or `docker compose restart`). The charger reconnects
   to the Rheidon cloud.

To return, enable the rule and restart the charger.

When the charger comes back, the add-on restores the current last chosen in
Home Assistant and switches a mode not chosen there back to Manual.

## Limitations

- Charger control actions: (start/stop/change amps) take effect immediately but
  sensor values update from 15 seconds to 2 minutes. 
  **Do not use sensors for load balancing.**
- The AC500 load balancer, ECO mode, schedules, delayed charging, RFID card
  management and firmware updates are not supported.

## Troubleshooting

- **Entities are unavailable:** the charger is not connected. Check that the
  router rule is enabled and restart the charger.
- **Nothing in the log after "Listening on port 9001":** the rule does not
  match. Check the cloud address, port and charger IP.
