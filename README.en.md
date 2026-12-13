# ha-smart-ion

[Українською](README.md) | English

![release](https://img.shields.io/github/v/release/szheliab/ha-smart-ion)
![issues](https://img.shields.io/github/issues/szheliab/ha-smart-ion)
![code size](https://img.shields.io/github/languages/code-size/szheliab/ha-smart-ion)
![last commit](https://img.shields.io/github/last-commit/szheliab/ha-smart-ion)
[![Home Assistant Marketplace](https://img.shields.io/badge/Home_Assistant-Marketplace-41BDF5.svg)](https://contributors.home-assistant.io/marketplace/)
[![Validate with hassfest and Marketplace (HACS action)](https://github.com/szheliab/ha-smart-ion/actions/workflows/validate.yml/badge.svg)](https://github.com/szheliab/ha-smart-ion/actions/workflows/validate.yml)

Home Assistant Modbus support for [**Smart iON CS-8**](https://smart-ion.com/product/cs-8/) 8-channel relay/contactor
boards, built on the [new Modbus Connection framework](https://developers.home-assistant.io/docs/modbus/introduction).

![Smart iON CS-8 module](./media/product_cs-8.png)

Each Smart iON CS-8 board exposes:

- 8 switched relay coils (`0x000`-`0x007`),
- 8 discrete inputs (`0x000`-`0x007` via function `0x02`),
- input-register diagnostics (module name, serial, firmware, uptime, request/error counters),
- holding-register settings (`0x0100`-`0x0104`, `0x0302`, `0x0401`, `0x0404`).

This repository has two independent deliverables:

## Project structure

```
ha-smart-ion/
├── custom_components/smart_ion/  # Marketplace-installable custom integration
├── device-library/               # standalone smart-ion-modbus Python package
│   ├── src/smart_ion/            # device/component model (relays, inputs, diagnostics, settings, timers)
│   ├── tests/                    # pytest suite
│   └── script/                   # format/check/query helper scripts
├── config/                       # devcontainer HA config for local testing of custom_components/
├── scripts/                      # setup/develop/lint scripts (integration_blueprint-style)
├── hacs.json                     # Marketplace/HACS manifest
└── README.md                     # this file
```

## [`custom_components/smart_ion/`](custom_components/smart_ion) — Home Assistant Marketplace custom integration

A custom integration installable from the Home Assistant Marketplace (formerly HACS), based on the
[`ludeeus/integration_blueprint`](https://github.com/ludeeus/integration_blueprint)
template. 

### About

The [Smart iON CS-8](https://smart-ion.com/product/cs-8/) is an 8-channel
relay/contactor board with 8 discrete inputs, controlled over Modbus (RS-485).
This integration lets Home Assistant switch the relays, read the inputs and
view or change the board's settings. Communication is **local only**; no cloud
account is needed.

### Install via the Home Assistant Marketplace

1. Click **Open Marketplace repository** (Home Assistant 2026.11+: **Settings → Marketplace**).
   The Marketplace offers to add `https://github.com/szheliab/ha-smart-ion` as a
   custom repository (category: Integration); then install "Smart iON CS-8" and
   restart Home Assistant. On Home Assistant before 2026.11 use the [HACS link](https://my.home-assistant.io/redirect/hacs_repository/?owner=szheliab&repository=ha-smart-ion&category=integration) instead.
   
   [![Open your Home Assistant instance and open this repository in the Home Assistant Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=szheliab&repository=ha-smart-ion&category=integration)
2. Click **Add integration**, or go to **Settings → Devices & Services
   → Add Integration** and search for "Smart iON CS-8", to start the config
   flow.
   
   [![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=smart_ion)

### Manual install

Copy `custom_components/smart_ion` into your Home Assistant
`config/custom_components` directory and restart Home Assistant.

### Features

- Config flow supporting both TCP / RTU-over-TCP gateways (e.g. Waveshare
  RS485-to-Ethernet adapters) and direct serial (RS-485/USB) connections, plus
  a reconfigure flow to change connection/timeout settings after setup.
- 8 `switch` entities per board — one per relay coil.
- 8 `binary_sensor` entities per board — one per discrete input.
- 1 diagnostic **Communication success rate** `sensor` per board, plus 24
  troubleshooting sensors (uptime, request/error counters, address, baud rate,
  data format, raw timer values) that are **disabled by default** — see
  [Entities](#entities).
- Module name, serial number and firmware version are shown on the device card.
- 2 writable `number` entities for debounce duration and long-press threshold.
- 8 writable `select` entities to set each input's switch type (momentary or state).
- 8 writable `select` entities to set each relay's power-on behavior: `off`,
  `on` or `previous state` (registers `0x0401` and `0x0404`). `on` needs
  firmware 1.60+; older boards only offer `off` and `previous state`. Per the
  CS-8 manual these registers only take effect for outputs whose input is
  unbound (`0x0402`) or bound to a momentary input (`0x0302`); a relay bound
  to a state (synchronous) input follows that input instead.
- One config entry per physical CS-8 board, so multiple boards behind the
  same gateway (different Modbus unit addresses) are each configured
  independently.

### Configuration

All configuration is done through the UI. Pick a transport:

- **TCP gateway** — host, port (default `502`), gateway protocol (framer),
  unit address (default `7`), timeout, and connect delay.
- **Serial** — device path, baud rate, data bits, parity, stop bits, unit
  address, timeout, and connect delay.

### Recommended setup

#### Gateway mode: Modbus TCP to RTU

RS485-to-Ethernet gateways (e.g. Waveshare) have two modes. The recommended
one is **Modbus TCP to RTU**; the exact menu names in the gateway's web UI
depend on the model.

| Gateway mode | Gateway protocol in the integration | When to use |
|---|---|---|
| **Modbus TCP to RTU** (protocol conversion) | **Modbus TCP** (`socket`) — the default | Recommended whenever the gateway supports it |
| Transparent (None / Transparent, RTU-over-TCP) | **RTU-over-TCP** (`rtu`) | Only if the gateway cannot convert |

Why Modbus TCP to RTU is better:

- the gateway checks the CRC and drops corrupted frames, so Home Assistant
  gets either a valid reply or a timeout;
- each reply goes back only to the client that asked. In transparent mode the
  gateway copies every reply to **every** connected TCP client, so a second
  client (another integration, a script, the configuration tool) causes
  errors such as `request ask for id=102 but got id=104`;
- the gateway keeps the inter-frame gaps on the RS-485 bus itself;
- `modbus-connection` treats RTU over TCP as deprecated and logs a warning
  about it.

To move an existing board: change the mode in the gateway, then in Home
Assistant open the board's entry → **⋮ → Reconfigure** and choose **Modbus
TCP**. Do this for every board behind that gateway: they must all use the same
protocol.

#### Gateway and bus

- The gateway's serial settings must match the boards: by default **9600,
  8 data bits, no parity, 2 stop bits (8N2)**.
- Every board on the bus needs a **unique** Modbus address. Two boards with the
  same address answer at once and both become unreadable.
- In transparent mode, Home Assistant must be the only client connected to the
  gateway.
- Add each board as its own entry with the same host, port and protocol — they
  then all share one connection.

#### Timeout and delay

- **Timeout** (default 5 s) — how long to wait for the reply to one request. A
  healthy board answers within tens of milliseconds, and the bus is shared:
  while a silent board is being waited for, the other boards wait too. With
  several boards behind one gateway, 1–2 s is a sensible starting point; raise
  it only if **Communication success rate** shows losses.
- **Delay before first request** (default 2 s) — a pause after the connection
  opens that some gateways and USB adapters need. If yours works without it,
  it can be lowered to 0.

These values are a starting point; verify them on your own hardware.

### Entities

| Entities | Per board | Default |
|---|---|---|
| Relays (`switch`) | 8 | enabled |
| Inputs (`binary_sensor`) | 8 | enabled |
| Input switch type, relay power-on behavior (`select`) | 16 | enabled (configuration) |
| Debounce duration, long press threshold (`number`) | 2 | enabled (configuration) |
| Communication success rate (`sensor`) | 1 | enabled (diagnostic) |
| Uptime, request / no-response / error / CRC error counts | 5 | **disabled** |
| Module address, baud rate, data format | 3 | **disabled** |
| Raw auto-off and delay timer values | 16 | **disabled** |

To enable a disabled entity: **Settings → Devices & Services → Smart iON CS-8
→** the device **→ +N disabled entities**, open the entity and enable it.

After updating from 0.4.0 or older:

- the **Module name**, **Serial number** and **Firmware version** sensors are
  removed automatically (that data is now on the device card), and so are the
  **Debounce duration** and **Long press threshold** sensors (they duplicated
  the `number` entities);
- sensors that are now disabled by default stay enabled on existing
  installations — disable the ones you do not need by hand;
- the device takes the entry's name, e.g. `Smart iON CS-8 (104)`; the
  `entity_id`s of existing entities do not change.

### Data updates

The integration polls the board locally every 5 seconds for relay and input
states. Diagnostics and settings registers are refreshed every fifth poll
(about every 25 seconds), and immediately after you change a setting. If the
board stops answering, its entities become unavailable and recover on their
own once it responds again (a single missed poll is tolerated, and a board that
stays silent is polled every 30 seconds instead of every 5). All boards behind
the same gateway or serial port share **one** Modbus connection, so their
requests are queued on the bus instead of colliding. If the link drops, the
next poll reconnects it.

### Removing the integration

1. Go to **Settings → Devices & Services** and open **Smart iON CS-8**.
2. Open the menu (⋮) of the board's entry and choose **Delete**. Repeat for
   every configured board.
3. The Modbus connection is closed and the board's device and entities are
   removed from Home Assistant.
4. Optionally, remove the integration from the Marketplace (**Settings →
   Marketplace → Smart iON CS-8 → Remove**, or **HACS → Smart iON CS-8 →
   Remove** on older versions), or delete `config/custom_components/smart_ion` if you installed
   it manually, and restart Home Assistant.

Removing the integration does not change any setting stored on the board.

### Development

Run the integration tests with `pip install -r requirements_test.txt && pytest`.
See [CONTRIBUTING.md](CONTRIBUTING.md) for the devcontainer-based development
workflow (based on [`ludeeus/integration_blueprint`](https://github.com/ludeeus/integration_blueprint)).

### Troubleshooting a module that does not answer

Each board has a **Communication success rate** diagnostic sensor (share of
the last 50 polls that got a valid reply; it stays available while the board
is down, and its `last_error` attribute holds the last error). A rate between
0 % and 100 % means the line is noisy; 0 % means silence. For a board that
replies with corrupted data or not at all, check:

- the board address, baud rate and data format (defaults 9600, 8N2) match the
  other boards and the gateway;
- RS-485 A/B are not swapped, the common ground is connected, and only the two
  bus ends are terminated;
- the gateway protocol in the integration matches the gateway mode (see
  [Recommended setup](#recommended-setup));
- the board's own **No-response count** / **CRC error count** counters
  (disabled by default; useful when the board answers at all).

The config flow tells three failures apart: the connection could not be opened
(gateway or port), the board did not answer (address, baud rate, wiring), and
an invalid reply (gateway protocol, another client, baud rate).

#### Logs

Every message names the board and the gateway, e.g.
`unit 104 @ 192.168.88.15:502`. At `info` level the integration logs what the
board reported about itself at startup, when it stopped answering (once, not
on every poll) and when it came back. At `debug` level it logs every poll with
its duration, every write and its retry, and the shared connection being
created and closed.

Turn `debug` on with **Settings → Devices & Services → Smart iON CS-8 → ⋮ →
Enable debug logging** (this includes `pymodbus` frames) or in
`configuration.yaml`:

```yaml
logger:
  default: info
  logs:
    custom_components.smart_ion: debug
    # raw Modbus frames; very verbose, enable only when needed
    # pymodbus: debug
    # modbus_connection: debug
```

Attach the file from **⋮ → Download diagnostics** on the board's entry to a
bug report: it holds the connection settings, link state, polling statistics
and the values of all registers.

#### Finding boards on the bus

[`scripts/scan_bus.py`](scripts/scan_bus.py) walks the addresses behind a
gateway and shows which ones answer. It needs only `python3`. A full 1–247 scan takes 13 minutes or more, so narrow the range with `--start` / `--end`. Disable the
integration or stop Home Assistant while scanning.

```bash
python3 scripts/scan_bus.py 192.168.88.15 --start 100 --end 110 --tries 5
```

- `OK` — every reply was valid;
- `GARBLED` — replies arrived but some were corrupted: typically two boards
  sharing one address, or noise / wiring;
- `FLAKY` — some requests got no reply (a gateway in Modbus TCP mode drops
  corrupted frames, so they show up as gaps).

## [`device-library/`](device-library)

A standalone Python device-modeling library (`smart-ion-modbus`), built on
[`modbus-connection`](https://pypi.org/project/modbus-connection/) and modeled
after [`Tom-Bom-badil/trovis-modbus`](https://github.com/Tom-Bom-badil/trovis-modbus).
It has no Home Assistant dependency and can be used standalone (including a
`smart-ion-query` CLI) or as a dependency of the custom integration above.

## Supported device map

- 8 relay coils at `0x000`-`0x007`
- 8 discrete inputs at `0x000`-`0x007`
- input-register diagnostics: `0x00BB`, `0x00C0`, `0x00CC`, `0x0205`, `0x020A`,
  `0x020C`, `0x020E`, `0x0210`
- holding-register settings: `0x0100`-`0x0104`, `0x0302`, `0x0421`-`0x0428`, `0x0431`-`0x0438`
