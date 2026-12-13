"""Tests for the Smart iON CS-8 config flow."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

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

from .conftest import TCP_INPUT, UNIT_ID

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from modbus_connection.mock import MockModbusConnection, MockModbusUnit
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
