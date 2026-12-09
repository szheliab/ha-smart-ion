"""Tests for the vendored device model and the connection factory."""

from __future__ import annotations

import pytest
from custom_components.smart_ion.connection import build_connection
from custom_components.smart_ion.const import CONF_TRANSPORT, TRANSPORT_SERIAL
from custom_components.smart_ion.device import SmartIonCS8
from modbus_connection.mock import MockModbusConnection

from .conftest import TCP_INPUT, UNIT_ID


async def test_index_validation_and_state_helpers() -> None:
    """Out-of-range indexes are rejected; state helpers read cached values."""
    connection = MockModbusConnection()
    connection.for_unit(UNIT_ID).load_raw({"coil": {0: True}, "discrete": {1: True}})
    device = SmartIonCS8(connection.for_unit(UNIT_ID))
    await device.async_update(refresh_diagnostics=False)
    assert device.relay_state(1) is True
    assert device.input_state(2) is True
    await device.async_set_relay(2, value=True)
    for bad in (0, 9):
        with pytest.raises(ValueError):
            await device.async_set_relay(bad, value=True)
        with pytest.raises(ValueError):
            await device.async_set_input_mode(bad, state=True)
        with pytest.raises(ValueError):
            device.relay_state(bad)
        with pytest.raises(ValueError):
            device.input_state(bad)


def test_build_connection_tcp_and_serial() -> None:
    """The factory builds a connection for each transport without I/O."""
    tcp = build_connection({**TCP_INPUT, CONF_TRANSPORT: "tcp"})
    serial = build_connection(
        {
            CONF_TRANSPORT: TRANSPORT_SERIAL,
            "device": "/dev/ttyUSB0",
            "baudrate": 9600,
            "bytesize": 8,
            "parity": "N",
            "stopbits": 2,
            "timeout": 1.0,
            "delay": 0.0,
        }
    )
    assert tcp is not serial


async def test_power_on_validation_and_unread_registers() -> None:
    """Bad arguments are refused; unread registers decode to None."""
    connection = MockModbusConnection()
    device = SmartIonCS8(connection.for_unit(UNIT_ID))
    assert device.power_on_behavior(1) is None
    with pytest.raises(ValueError):
        await device.async_set_power_on(0, "off")
    with pytest.raises(ValueError):
        await device.async_set_power_on(1, "sometimes")
    with pytest.raises(ValueError):
        device.power_on_behavior(9)
    await device.async_set_power_on(1, "on")
    assert connection.for_unit(UNIT_ID).holding[0x0404] == 1
