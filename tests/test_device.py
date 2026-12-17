"""Tests for the vendored device model and the connection factory."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import MagicMock

import pytest
from custom_components.smart_ion.connection import (
    async_acquire_connection,
    async_boards_on_connection,
    async_release_connection,
    build_connection,
)
from custom_components.smart_ion.const import CONF_TRANSPORT, TRANSPORT_SERIAL
from custom_components.smart_ion.device import SmartIonCS8
from modbus_connection.mock import MockModbusConnection

from .conftest import TCP_INPUT, UNIT_ID

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant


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


async def test_probe_claim_keeps_the_connection_open(hass: HomeAssistant) -> None:
    """A probe holds the link while the last board unloads under it."""
    data = {**TCP_INPUT, CONF_TRANSPORT: "tcp"}
    connection, key = async_acquire_connection(hass, "board", data)
    probed, probe_key = async_acquire_connection(hass, "probe:1", data, probe=True)
    assert probed is connection
    assert probe_key == key
    assert async_boards_on_connection(hass, key) == {"board"}  # probes do not count
    await connection.connect()

    await async_release_connection(hass, "board", key)
    assert connection.connected
    await async_release_connection(hass, "probe:1", key)
    assert not connection.connected


async def test_two_probes_without_boards_share_one_connection(
    hass: HomeAssistant,
) -> None:
    """Simultaneous probes of an idle gateway do not open two links."""
    data = {**TCP_INPUT, CONF_TRANSPORT: "tcp"}
    first, key = async_acquire_connection(hass, "probe:1", data, probe=True)
    second, _ = async_acquire_connection(
        hass, "probe:2", {**data, "unit_id": 8}, probe=True
    )
    assert first is second
    await async_release_connection(hass, "probe:1", key)
    await async_release_connection(hass, "probe:2", key)


async def test_timing_requirements_follow_the_claims(hass: HomeAssistant) -> None:
    """Each unit gets its own timeout, and loses it with its last claim."""
    data = {**TCP_INPUT, CONF_TRANSPORT: "tcp"}
    connection, key = async_acquire_connection(hass, "a", {**data, "timeout": 1.0})
    async_acquire_connection(
        hass, "b", {**data, "unit_id": 8, "timeout": 5.0, "delay": 2.0}
    )
    unit_7, unit_8 = connection.for_unit(UNIT_ID), connection.for_unit(8)
    assert (unit_7.required_timeout, unit_8.required_timeout) == (1.0, 5.0)
    assert (unit_7.required_connect_delay, unit_8.required_connect_delay) == (0.0, 2.0)

    # A probe of a loaded unit raises its timeout only while it runs.
    async_acquire_connection(hass, "probe:1", {**data, "timeout": 9.0}, probe=True)
    assert unit_7.required_timeout == 9.0
    await async_release_connection(hass, "probe:1", key)
    assert unit_7.required_timeout == 1.0

    # The slow board leaving takes its requirements with it.
    await async_release_connection(hass, "b", key)
    assert unit_8.required_timeout is None
    assert unit_8.required_connect_delay is None
    assert unit_8.message_spacing == 0
    assert unit_7.required_timeout == 1.0
    await async_release_connection(hass, "a", key)


def test_scan_bus_retries_a_missing_reply(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A board that misses its first request is still found, as FLAKY."""
    spec = importlib.util.spec_from_file_location(
        "scan_bus", Path(__file__).parents[1] / "scripts" / "scan_bus.py"
    )
    scan_bus = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(scan_bus)
    replies = iter([("none", None), ("ok", b"\x01\x02"), ("ok", b"\x01\x02")])
    monkeypatch.setattr(scan_bus, "query", lambda *_: b"")
    monkeypatch.setattr(scan_bus, "parse_any", lambda *_: next(replies))
    monkeypatch.setattr(scan_bus.time, "sleep", lambda _: None)
    monkeypatch.setattr(
        scan_bus.socket, "create_connection", lambda *_, **__: MagicMock()
    )
    monkeypatch.setattr(
        "sys.argv",
        [
            "scan_bus.py",
            "192.0.2.10",
            "--framer",
            "socket",
            "--start",
            "5",
            "--end",
            "5",
        ],
    )
    scan_bus.main()
    out = capsys.readouterr().out
    assert "FLAKY" in out
    assert "2/3 clean replies" in out
