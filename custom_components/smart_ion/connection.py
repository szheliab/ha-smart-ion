"""Modbus connection factory shared by setup and the config flow."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from homeassistant.const import CONF_HOST, CONF_PORT
from modbus_connection import ModbusSerialParams, ModbusTcpParams
from modbus_connection.pymodbus import PymodbusConnection

from .const import (
    CONF_BAUDRATE,
    CONF_BYTESIZE,
    CONF_DELAY,
    CONF_DEVICE,
    CONF_FRAMER,
    CONF_PARITY,
    CONF_STOPBITS,
    CONF_TIMEOUT,
    CONF_TRANSPORT,
    CONF_UNIT_ID,
    DOMAIN,
    MESSAGE_SPACING,
    TRANSPORT_SERIAL,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)


def build_connection(data: Mapping[str, Any]) -> PymodbusConnection:
    """Build the Modbus connection described by config data (no I/O yet)."""
    params: ModbusSerialParams | ModbusTcpParams
    if data[CONF_TRANSPORT] == TRANSPORT_SERIAL:
        params = ModbusSerialParams(
            device=data[CONF_DEVICE],
            baudrate=data[CONF_BAUDRATE],
            bytesize=data[CONF_BYTESIZE],
            parity=data[CONF_PARITY],
            stopbits=data[CONF_STOPBITS],
        )
    else:
        params = ModbusTcpParams(
            host=data[CONF_HOST], port=data[CONF_PORT], framer=data[CONF_FRAMER]
        )
    # No timeout / connect delay here: the library takes the maximum of the
    # constructor value and every unit's requirement, so a constructor value
    # would be a floor that outlives the board it came from. Each claim sets
    # them per unit instead (see ``_apply_unit_requirements``).
    return PymodbusConnection(params, message_spacing=MESSAGE_SPACING)


def connection_key(data: Mapping[str, Any]) -> str:
    """
    Return the key identifying the physical bus a config entry talks to.

    Boards that share a gateway (or serial port) must share one connection: an
    RS-485 bus is half-duplex, and a transparent RTU-over-TCP gateway copies
    every response to every connected client, so one connection per board makes
    the boards trip over each other's traffic.
    """
    if data[CONF_TRANSPORT] == TRANSPORT_SERIAL:
        return f"serial:{data[CONF_DEVICE]}"
    return f"tcp:{data[CONF_HOST]}:{data[CONF_PORT]}:{data[CONF_FRAMER]}"


def connection_label(data: Mapping[str, Any]) -> str:
    """Return a human-readable endpoint ("192.168.88.15:502" or the serial port)."""
    if data[CONF_TRANSPORT] == TRANSPORT_SERIAL:
        return str(data[CONF_DEVICE])
    return f"{data[CONF_HOST]}:{data[CONF_PORT]}"


def line_settings(data: Mapping[str, Any]) -> tuple[Any, ...]:
    """
    Return the settings every user of ``data``'s bus must agree on.

    A serial port is opened once with one baud rate and data format, so they
    are a property of the bus, not of a board. A TCP bus has none beyond its
    key.
    """
    if data[CONF_TRANSPORT] != TRANSPORT_SERIAL:
        return ()
    return (
        data[CONF_BAUDRATE],
        data[CONF_BYTESIZE],
        data[CONF_PARITY],
        data[CONF_STOPBITS],
    )


@dataclass(frozen=True)
class _Claim:
    """One user of a shared connection: a loaded board or a config-flow probe."""

    unit_id: int
    timeout: float
    delay: float
    probe: bool = False


@dataclass
class _SharedConnection:
    """One physical-bus connection and the claims keeping it open."""

    connection: PymodbusConnection
    settings: tuple[Any, ...]
    claims: dict[str, _Claim] = field(default_factory=dict)

    @property
    def board_ids(self) -> set[str]:
        """Return the config entries (not probes) using this connection."""
        return {cid for cid, claim in self.claims.items() if not claim.probe}

    def apply_unit_requirements(self, unit_id: int) -> None:
        """
        Set one unit's link requirements from the claims that remain on it.

        A board and a probe of the same address can overlap (reconfigure), so
        the unit gets the largest value asked for, and the requirement is
        withdrawn once nobody claims the unit any more.
        """
        claims = [c for c in self.claims.values() if c.unit_id == unit_id]
        unit = self.connection.for_unit(unit_id)
        unit.require_timeout(max((c.timeout for c in claims), default=None))
        unit.require_connect_delay(max((c.delay for c in claims), default=None))
        unit.set_message_spacing(MESSAGE_SPACING if claims else 0)


def _registry(hass: HomeAssistant) -> dict[str, _SharedConnection]:
    return hass.data.setdefault(DOMAIN, {})


def async_acquire_connection(
    hass: HomeAssistant,
    claim_id: str,
    data: Mapping[str, Any],
    *,
    probe: bool = False,
) -> tuple[PymodbusConnection, str]:
    """
    Claim the shared connection for ``data``'s bus, creating it if needed.

    Returns the connection and its bus key. Keep the key and pass it to
    ``async_release_connection``: the entry data may have changed by then
    (reconfigure), and the claim must be dropped where it was made.
    """
    registry = _registry(hass)
    key = connection_key(data)
    shared = registry.get(key)
    if shared is None:
        shared = registry[key] = _SharedConnection(
            build_connection(data), line_settings(data)
        )
        _LOGGER.debug("Created Modbus connection %s", key)
    elif shared.settings != line_settings(data):
        _LOGGER.warning(
            "%s is already open with serial settings %s; the settings %s asked "
            "for here are ignored. All boards on one bus must use the same "
            "baud rate and data format",
            key,
            shared.settings,
            line_settings(data),
        )
    unit_id = int(data[CONF_UNIT_ID])
    shared.claims[claim_id] = _Claim(
        unit_id, float(data[CONF_TIMEOUT]), float(data[CONF_DELAY]), probe
    )
    shared.apply_unit_requirements(unit_id)
    _LOGGER.debug(
        "Connection %s now serves %d board(s)%s",
        key,
        len(shared.board_ids),
        " and a setup probe" if probe else "",
    )
    return shared.connection, key


async def async_release_connection(
    hass: HomeAssistant, claim_id: str, key: str
) -> None:
    """Drop a claim made on bus ``key``; close the connection when unused."""
    registry = _registry(hass)
    shared = registry.get(key)
    if shared is None:
        return
    claim = shared.claims.pop(claim_id, None)
    if claim is not None:
        shared.apply_unit_requirements(claim.unit_id)
    if shared.claims:
        _LOGGER.debug(
            "Connection %s still serves %d board(s)", key, len(shared.board_ids)
        )
        return
    del registry[key]
    await shared.connection.close()
    _LOGGER.debug("Closed Modbus connection %s: nobody uses it any more", key)


def async_boards_on_connection(hass: HomeAssistant, key: str) -> set[str]:
    """Return the IDs of the config entries sharing bus ``key``."""
    shared = _registry(hass).get(key)
    return shared.board_ids if shared else set()


def async_live_line_settings(
    hass: HomeAssistant, data: Mapping[str, Any]
) -> tuple[Any, ...] | None:
    """Return the settings ``data``'s bus is open with, or None if it is not."""
    shared = _registry(hass).get(connection_key(data))
    return shared.settings if shared else None
