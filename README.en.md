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
- diagnostic/runtime/settings `sensor` entities for module identity, firmware,
  uptime, request/error counters, and settings registers (`0x0100`-`0x0104`, `0x0302`, `0x0401`, `0x0404`).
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

- **TCP / RTU-over-TCP** — host, port (default `502`), framer (`rtu` for
  RTU-over-TCP gateways, `socket` for native Modbus TCP), unit address
  (default `7`), timeout, and connect delay.
- **Serial** — device path, baud rate, data bits, parity, stop bits, unit
  address, timeout, and connect delay.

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

Each board has a **Communication success rate** diagnostic sensor (share of the last 50 polls that got a valid reply; it stays available while the board is down, and its `last_error` attribute holds the last error). A rate between 0 % and 100 % means the line is noisy; 0 % means silence. For a board that replies with corrupted data or not at all, check:

- the board address, baud rate and data format (defaults 9600, 8N2) match the other boards and the gateway;
- RS-485 A/B are not swapped, the common ground is connected, and only the two bus ends are terminated;
- the board's own **No-response count** / **CRC error count** diagnostics (when it answers at all).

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
