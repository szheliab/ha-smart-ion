"""Shared fixtures for the Smart iON CS-8 integration tests."""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import patch

import pytest
from custom_components.smart_ion.const import (
    CONF_DELAY,
    CONF_TIMEOUT,
    CONF_TRANSPORT,
    CONF_UNIT_ID,
    DOMAIN,
    TRANSPORT_TCP,
)
from homeassistant.helpers import entity_registry as er
from modbus_connection.mock import MockModbusConnection
from pytest_homeassistant_custom_component.common import MockConfigEntry

if TYPE_CHECKING:
    from collections.abc import Generator

    from homeassistant.core import HomeAssistant
    from modbus_connection.mock import MockModbusUnit

pytest_plugins = ["pytest_homeassistant_custom_component"]

UNIT_ID = 7

TCP_INPUT = {
    "host": "192.0.2.10",
    "port": 502,
    "framer": "rtu",
    CONF_UNIT_ID: UNIT_ID,
    CONF_TIMEOUT: 1.0,
    CONF_DELAY: 0.0,
}


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Allow Home Assistant to load the integration under test."""


def _string_registers(address: int, text: str, count: int) -> dict[int, int]:
    """Encode ``text`` as NUL-padded big-endian ASCII input registers."""
    raw = text.encode("ascii").ljust(count * 2, b"\x00")
    return {
        address + i: int.from_bytes(raw[2 * i : 2 * i + 2], "big") for i in range(count)
    }


def _seeded_connection() -> MockModbusConnection:
    """An in-memory Modbus connection with a seeded CS-8 board on unit 7."""
    connection = MockModbusConnection()
    connection.for_unit(UNIT_ID).load_raw(
        {
            "coil": {0: True, 1: False},
            "discrete": {0: False, 1: True},
            "holding": {
                0x0100: UNIT_ID,
                0x0101: 3,
                0x0102: 2,
                0x0103: 25,
                0x0104: 1000,
                0x0302: 0b0000_0010,
                0x0401: 0b0000_0001,
                0x0404: 0b0000_0100,
            },
            "input": {
                **_string_registers(0x00C0, "CS-8", 10),
                **_string_registers(0x00BB, "SN12345", 5),
                **_string_registers(0x00CC, "1.74", 2),
            },
        }
    )
    return connection


@pytest.fixture
def mock_connection() -> MockModbusConnection:
    """The first connection the integration builds (tests may break it)."""
    return _seeded_connection()


@pytest.fixture
def mock_unit(mock_connection: MockModbusConnection) -> MockModbusUnit:
    """The seeded unit of ``mock_connection``."""
    return mock_connection.for_unit(UNIT_ID)


@pytest.fixture(autouse=True)
def patch_connection(
    mock_connection: MockModbusConnection,
) -> Generator[None]:
    """Make setup and the config flow use in-memory connections.

    The first build returns ``mock_connection``; later builds (a retried flow
    step, a reload) get a fresh healthy board, as a closed connection cannot
    be reopened.
    """
    pending = [mock_connection]

    def _build(*_args: object) -> MockModbusConnection:
        return pending.pop(0) if pending else _seeded_connection()

    with (
        patch(
            "custom_components.smart_ion.connection.build_connection",
            side_effect=_build,
        ),
        patch(
            "custom_components.smart_ion.config_flow.build_connection",
            side_effect=_build,
        ),
    ):
        yield


@pytest.fixture
def config_entry() -> MockConfigEntry:
    """A TCP config entry for the seeded board."""
    return MockConfigEntry(
        domain=DOMAIN,
        title=f"Smart iON CS-8 ({UNIT_ID})",
        unique_id=f"tcp_192.0.2.10_{UNIT_ID}",
        data={**TCP_INPUT, CONF_TRANSPORT: TRANSPORT_TCP},
    )


def find_entity_id(hass: HomeAssistant, domain: str, unique_suffix: str) -> str:
    """Return the single entity of ``domain`` whose unique ID ends so."""
    registry = er.async_get(hass)
    entries = [
        e
        for e in registry.entities.values()
        if e.domain == domain and e.unique_id.endswith(unique_suffix)
    ]
    assert len(entries) == 1, (domain, unique_suffix, entries)
    return entries[0].entity_id
