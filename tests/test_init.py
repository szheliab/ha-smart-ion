"""Tests for setup, unload and error handling of the integration."""

from __future__ import annotations

from typing import TYPE_CHECKING

from custom_components.smart_ion.const import (
    CONF_UNIT_ID,
    DOMAIN,
    SCAN_INTERVAL,
    UNREACHABLE_SCAN_INTERVAL,
)
from homeassistant.config_entries import ConfigEntryState
from modbus_connection import ModbusError
from pytest_homeassistant_custom_component.common import MockConfigEntry

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from modbus_connection.mock import MockModbusConnection, MockModbusUnit


async def test_setup_and_unload(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_connection: MockModbusConnection,
) -> None:
    """Setup loads the entry and unload closes the owned connection."""
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.LOADED
    assert config_entry.runtime_data.connection is mock_connection

    assert await hass.config_entries.async_unload(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.NOT_LOADED
    assert not mock_connection.connected


async def test_setup_retries_when_board_is_unreachable(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_unit: MockModbusUnit,
    mock_connection: MockModbusConnection,
) -> None:
    """A board that does not answer is retried and the link is not leaked."""
    mock_unit.fail_requests(ModbusError("no answer"))
    config_entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(config_entry.entry_id)
    assert config_entry.state is ConfigEntryState.SETUP_RETRY
    assert not mock_connection.connected


async def test_setup_retries_when_connect_fails(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_connection: MockModbusConnection,
) -> None:
    """A connection error at setup raises ConfigEntryNotReady."""

    async def _boom() -> None:
        raise OSError("refused")

    mock_connection.connect = _boom  # type: ignore[method-assign]
    config_entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(config_entry.entry_id)
    assert config_entry.state is ConfigEntryState.SETUP_RETRY


async def test_connection_loss_recovers_without_reload(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_connection: MockModbusConnection,
) -> None:
    """A dropped link is re-opened by the next poll; the entry stays loaded."""
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    mock_connection.simulate_connection_lost()
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.LOADED
    assert config_entry.runtime_data.connection is mock_connection


async def test_boards_on_one_gateway_share_one_connection(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_connection: MockModbusConnection,
) -> None:
    """Two boards behind the same gateway use one connection, closed last."""
    mock_connection.for_unit(8).load_raw({"coil": {0: True}})
    second = MockConfigEntry(
        domain=DOMAIN,
        unique_id="tcp_192.0.2.10_8",
        data={**config_entry.data, CONF_UNIT_ID: 8},
    )
    for entry in (config_entry, second):
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.runtime_data.connection is second.runtime_data.connection

    assert await hass.config_entries.async_unload(config_entry.entry_id)
    assert mock_connection.connected  # the other board still needs it
    assert await hass.config_entries.async_unload(second.entry_id)
    assert not mock_connection.connected


async def test_boards_on_different_gateways_do_not_share(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    """A different host gets its own connection."""
    other = MockConfigEntry(
        domain=DOMAIN,
        unique_id="tcp_192.0.2.11_7",
        data={**config_entry.data, "host": "192.0.2.11"},
    )
    for entry in (config_entry, other):
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.runtime_data.connection is not other.runtime_data.connection


async def test_one_failed_poll_is_tolerated_then_backs_off(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_unit: MockModbusUnit,
) -> None:
    """One lost poll keeps values; two go unavailable and slow polling down."""
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    coordinator = config_entry.runtime_data.coordinator
    mock_unit.fail_requests(ModbusError("no answer"))

    await coordinator.async_refresh()
    assert coordinator.last_update_success
    assert coordinator.update_interval == SCAN_INTERVAL

    await coordinator.async_refresh()
    assert not coordinator.last_update_success
    assert coordinator.update_interval == UNREACHABLE_SCAN_INTERVAL

    mock_unit.fail_requests(None)
    await coordinator.async_refresh()
    assert coordinator.last_update_success
    assert coordinator.update_interval == SCAN_INTERVAL


async def test_failure_with_closed_connection_is_not_unexpected(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_connection: MockModbusConnection,
) -> None:
    """A poll racing a close fails cleanly instead of raising ClientClosedError."""
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    coordinator = config_entry.runtime_data.coordinator
    await mock_connection.close()
    for _ in range(2):
        await coordinator.async_refresh()
    assert not coordinator.last_update_success
    assert type(coordinator.last_exception).__name__ == "UpdateFailed"
