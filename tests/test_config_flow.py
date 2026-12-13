"""Tests for the Smart iON CS-8 config flow."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from unittest.mock import patch

import pytest
from custom_components.smart_ion.const import (
    CONF_TRANSPORT,
    DOMAIN,
    TRANSPORT_SERIAL,
    TRANSPORT_TCP,
)
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType
from modbus_connection import (
    IllegalFunctionError,
    ModbusError,
    ModbusProtocolError,
    ModbusTimeoutError,
)
from modbus_connection.mock import MockModbusConnection

from .conftest import TCP_INPUT, UNIT_ID, _seeded_connection

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from modbus_connection.mock import MockModbusUnit
    from pytest_homeassistant_custom_component.common import MockConfigEntry

SERIAL_INPUT = {
    "device": "/dev/ttyUSB0",
    "baudrate": 9600,
    "bytesize": 8,
    "parity": "N",
    "stopbits": 2,
    "unit_id": UNIT_ID,
    "timeout": 1.0,
    "delay": 0.0,
}


async def _start(hass: HomeAssistant, transport: str) -> dict[str, Any]:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.MENU
    return await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": transport}
    )


@pytest.mark.parametrize(
    ("transport", "user_input"),
    [(TRANSPORT_TCP, TCP_INPUT), (TRANSPORT_SERIAL, SERIAL_INPUT)],
)
async def test_user_flow_creates_entry(
    hass: HomeAssistant, transport: str, user_input: dict[str, Any]
) -> None:
    """Both transports create an entry after a successful probe."""
    result = await _start(hass, transport)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], user_input
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_TRANSPORT] == transport
    assert result["title"] == f"Smart iON CS-8 ({UNIT_ID})"


@pytest.mark.parametrize("error", [ModbusError("x"), OSError("x"), ValueError("x")])
async def test_user_flow_cannot_connect_then_recovers(
    hass: HomeAssistant, mock_unit: MockModbusUnit, error: Exception
) -> None:
    """Probe errors show cannot_connect and the flow can still finish."""
    mock_unit.fail_requests(error)
    result = await _start(hass, TRANSPORT_TCP)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], TCP_INPUT
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}

    mock_unit.fail_requests(None)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], TCP_INPUT
    )
    assert result.get("errors") is None, result
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_user_flow_aborts_if_already_configured(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    """The same endpoint and unit cannot be configured twice."""
    config_entry.add_to_hass(hass)
    result = await _start(hass, TRANSPORT_TCP)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], TCP_INPUT
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def _reconfigure(
    hass: HomeAssistant, entry: MockConfigEntry, step: str
) -> dict[str, Any]:
    result = await entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.MENU
    return await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": step}
    )


async def test_reconfigure_tcp_updates_entry(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    """Reconfigure stores new connection details and reloads."""
    config_entry.add_to_hass(hass)
    result = await _reconfigure(hass, config_entry, "reconfigure_tcp")
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**TCP_INPUT, "host": "192.0.2.20"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert config_entry.data["host"] == "192.0.2.20"
    assert config_entry.unique_id == f"tcp_192.0.2.20_{UNIT_ID}"


async def test_reconfigure_serial_switches_transport(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    """Reconfigure can move an entry from TCP to serial."""
    config_entry.add_to_hass(hass)
    result = await _reconfigure(hass, config_entry, "reconfigure_serial")
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], SERIAL_INPUT
    )
    assert result["reason"] == "reconfigure_successful"
    assert config_entry.data[CONF_TRANSPORT] == TRANSPORT_SERIAL


async def test_reconfigure_cannot_connect(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_unit: MockModbusUnit
) -> None:
    """A failing probe keeps the reconfigure form open with an error."""
    config_entry.add_to_hass(hass)
    mock_unit.fail_requests(ModbusError("x"))
    result = await _reconfigure(hass, config_entry, "reconfigure_tcp")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], TCP_INPUT
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


async def test_reconfigure_aborts_on_duplicate(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    """Reconfiguring onto another entry's endpoint aborts."""
    from pytest_homeassistant_custom_component.common import (
        MockConfigEntry,
    )

    other = MockConfigEntry(
        domain=DOMAIN,
        unique_id=f"tcp_192.0.2.99_{UNIT_ID}",
        data={**TCP_INPUT, "host": "192.0.2.99", CONF_TRANSPORT: TRANSPORT_TCP},
    )
    other.add_to_hass(hass)
    config_entry.add_to_hass(hass)
    result = await _reconfigure(hass, config_entry, "reconfigure_tcp")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**TCP_INPUT, "host": "192.0.2.99"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (ModbusTimeoutError("silence"), "no_response"),
        (ModbusProtocolError("bad crc"), "invalid_response"),
        (IllegalFunctionError("nope"), "invalid_response"),
    ],
)
async def test_probe_error_tells_where_to_look(
    hass: HomeAssistant,
    mock_unit: MockModbusUnit,
    caplog: pytest.LogCaptureFixture,
    error: Exception,
    expected: str,
) -> None:
    """A silent board and a garbled reply get their own error, and are logged."""
    mock_unit.fail_requests(error)
    result = await _start(hass, TRANSPORT_TCP)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], TCP_INPUT
    )
    assert result["errors"] == {"base": expected}
    assert f"Probe of unit {UNIT_ID} via 192.0.2.10:502 failed" in caplog.text
    assert type(error).__name__ in caplog.text


async def test_unreachable_gateway_is_cannot_connect(
    hass: HomeAssistant, mock_connection: MockModbusConnection
) -> None:
    """A connection that cannot be opened is reported as such."""

    async def _refused() -> None:
        raise OSError("refused")

    mock_connection.connect = _refused  # type: ignore[method-assign]
    result = await _start(hass, TRANSPORT_TCP)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], TCP_INPUT
    )
    assert result["errors"] == {"base": "cannot_connect"}


async def test_tcp_form_defaults_to_modbus_tcp(hass: HomeAssistant) -> None:
    """The recommended gateway mode (framer "socket") is preselected."""
    result = await _start(hass, TRANSPORT_TCP)
    defaults = result["data_schema"]({"host": "192.0.2.10"})
    assert defaults["framer"] == "socket"


async def test_reconfigure_to_another_gateway_closes_the_old_connection(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_connection: MockModbusConnection,
) -> None:
    """The reload releases the bus the entry was set up on, not the new one."""
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert mock_connection.connected

    result = await _reconfigure(hass, config_entry, "reconfigure_tcp")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**TCP_INPUT, "host": "192.0.2.20"}
    )
    await hass.async_block_till_done()
    assert result["reason"] == "reconfigure_successful"
    assert not mock_connection.connected
    assert list(hass.data[DOMAIN]) == ["tcp:192.0.2.20:502:rtu"]
    assert config_entry.runtime_data.connection is not mock_connection


@pytest.fixture
def serial_entry() -> MockConfigEntry:
    """A serial config entry for the seeded board."""
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    return MockConfigEntry(
        domain=DOMAIN,
        title=f"Smart iON CS-8 ({UNIT_ID})",
        unique_id=f"serial_/dev/ttyUSB0_{UNIT_ID}",
        data={**SERIAL_INPUT, CONF_TRANSPORT: TRANSPORT_SERIAL},
    )


async def test_new_board_cannot_use_other_serial_settings_on_a_live_port(
    hass: HomeAssistant,
    serial_entry: MockConfigEntry,
    mock_connection: MockModbusConnection,
) -> None:
    """A port is opened once: a second board must match its settings."""
    serial_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(serial_entry.entry_id)
    await hass.async_block_till_done()
    mock_connection.for_unit(8).load_raw({"coil": {0: True}})

    result = await _start(hass, TRANSPORT_SERIAL)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**SERIAL_INPUT, "unit_id": 8, "baudrate": 19200}
    )
    assert result["errors"] == {"base": "serial_settings_mismatch"}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**SERIAL_INPUT, "unit_id": 8}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_reconfigure_cannot_change_serial_settings_under_other_boards(
    hass: HomeAssistant,
    serial_entry: MockConfigEntry,
    mock_connection: MockModbusConnection,
) -> None:
    """One board cannot move a port other boards are still using."""
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    mock_connection.for_unit(8).load_raw({"coil": {0: True}})
    other = MockConfigEntry(
        domain=DOMAIN,
        unique_id="serial_/dev/ttyUSB0_8",
        data={**serial_entry.data, "unit_id": 8},
    )
    for entry in (serial_entry, other):
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    result = await _reconfigure(hass, serial_entry, "reconfigure_serial")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**SERIAL_INPUT, "baudrate": 19200}
    )
    assert result["errors"] == {"base": "serial_settings_mismatch"}
    assert serial_entry.data["baudrate"] == 9600
    assert serial_entry.state is config_entries.ConfigEntryState.LOADED


async def test_reconfigure_serial_settings_probes_a_fresh_connection(
    hass: HomeAssistant,
    serial_entry: MockConfigEntry,
    mock_connection: MockModbusConnection,
) -> None:
    """A lone board is unloaded so the new baud rate is really tested."""
    serial_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(serial_entry.entry_id)
    await hass.async_block_till_done()

    result = await _reconfigure(hass, serial_entry, "reconfigure_serial")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**SERIAL_INPUT, "baudrate": 19200}
    )
    await hass.async_block_till_done()
    assert result["reason"] == "reconfigure_successful"
    assert not mock_connection.connected  # the old port handle was closed
    assert serial_entry.data["baudrate"] == 19200
    assert serial_entry.state is config_entries.ConfigEntryState.LOADED
    assert serial_entry.runtime_data.connection is not mock_connection


async def test_failed_serial_reconfigure_restores_the_board(
    hass: HomeAssistant, serial_entry: MockConfigEntry
) -> None:
    """If the new serial settings do not work, the board runs on as before."""
    serial_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(serial_entry.entry_id)
    await hass.async_block_till_done()

    # Only the probe's fresh connection is dead (wrong baud rate); the port
    # works again once the board is set up with its old settings.
    dead = MockModbusConnection()
    dead.for_unit(UNIT_ID).fail_requests(ModbusTimeoutError("silence"))
    builds = [dead]

    def _build(*_args: object) -> MockModbusConnection:
        return builds.pop(0) if builds else _seeded_connection()

    result = await _reconfigure(hass, serial_entry, "reconfigure_serial")
    with patch(
        "custom_components.smart_ion.connection.build_connection", side_effect=_build
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {**SERIAL_INPUT, "baudrate": 19200}
        )
    await hass.async_block_till_done()
    assert result["errors"] == {"base": "no_response"}
    assert serial_entry.data["baudrate"] == 9600
    assert serial_entry.state is config_entries.ConfigEntryState.LOADED
