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
    return PymodbusConnection(
        params,
        timeout=data[CONF_TIMEOUT],
        message_spacing=MESSAGE_SPACING,
        connect_delay=data[CONF_DELAY],
    )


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


@dataclass
class _SharedConnection:
    """One physical-bus connection and the config entries using it."""

    connection: PymodbusConnection
    entry_ids: set[str] = field(default_factory=set)


def _registry(hass: HomeAssistant) -> dict[str, _SharedConnection]:
    return hass.data.setdefault(DOMAIN, {})


def async_get_connection(
    hass: HomeAssistant, entry_id: str, data: Mapping[str, Any]
) -> PymodbusConnection:
    """Return the shared connection for ``data``'s bus, creating it if needed."""
    registry = _registry(hass)
    key = connection_key(data)
    shared = registry.get(key)
    if shared is None:
        shared = registry[key] = _SharedConnection(build_connection(data))
        _LOGGER.debug("Created Modbus connection %s", key)
    shared.entry_ids.add(entry_id)
    _LOGGER.debug("Connection %s now serves %d board(s)", key, len(shared.entry_ids))
    return shared.connection


def async_peek_connection(
    hass: HomeAssistant, data: Mapping[str, Any]
) -> PymodbusConnection | None:
    """Return the already-shared connection for ``data``'s bus, if any."""
    shared = _registry(hass).get(connection_key(data))
    return shared.connection if shared else None


async def async_release_connection(
    hass: HomeAssistant, entry_id: str, data: Mapping[str, Any]
) -> None:
    """Drop an entry's claim; close the connection when nobody uses it."""
    registry = _registry(hass)
    key = connection_key(data)
    shared = registry.get(key)
    if shared is None:
        return
    shared.entry_ids.discard(entry_id)
    if shared.entry_ids:
        _LOGGER.debug(
            "Connection %s still serves %d board(s)", key, len(shared.entry_ids)
        )
        return
    del registry[key]
    await shared.connection.close()
    _LOGGER.debug("Closed Modbus connection %s: no boards left on it", key)


def async_boards_on_connection(hass: HomeAssistant, data: Mapping[str, Any]) -> int:
    """Return how many config entries share ``data``'s bus connection."""
    shared = _registry(hass).get(connection_key(data))
    return len(shared.entry_ids) if shared else 0
