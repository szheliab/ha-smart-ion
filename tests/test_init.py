"""Tests for setup, unload and error handling of the integration."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING
from unittest.mock import patch

from custom_components.smart_ion.const import (
    CONF_UNIT_ID,
    DOMAIN,
    SCAN_INTERVAL,
    UNREACHABLE_SCAN_INTERVAL,
)
from custom_components.smart_ion.diagnostics import (
    async_get_config_entry_diagnostics,
)
from homeassistant.config_entries import ConfigEntryState
from modbus_connection import ModbusError, ModbusTimeoutError
from pytest_homeassistant_custom_component.common import MockConfigEntry

if TYPE_CHECKING:
    import pytest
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


async def test_setup_logs_what_the_board_reported(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Setup logs the board's identity and serial settings once."""
    caplog.set_level(logging.INFO)
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert "'Smart iON CS-8 (7)' is ready" in caplog.text
    assert "firmware 1.74" in caplog.text
    assert "9600 baud, 8N2" in caplog.text
    assert "(register 0x0404) is supported" in caplog.text


async def test_logs_name_the_board_when_it_drops_and_recovers(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_unit: MockModbusUnit,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Going unavailable and coming back are each logged once, with the unit."""
    caplog.set_level(logging.DEBUG)
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    coordinator = config_entry.runtime_data.coordinator
    caplog.clear()

    mock_unit.fail_requests(ModbusTimeoutError("no reply"))
    await coordinator.async_refresh()
    assert "unit 7 @ 192.0.2.10:502: poll failed" in caplog.text
    assert "keeping the last values" in caplog.text
    assert "is not answering" not in caplog.text

    for _ in range(3):
        await coordinator.async_refresh()
    errors = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert len(errors) == 1  # not once per failed poll
    assert "unit 7 at 192.0.2.10:502 is not answering" in errors[0].getMessage()
    assert "RS-485 A/B wiring" in errors[0].getMessage()

    mock_unit.fail_requests(None)
    await coordinator.async_refresh()
    assert "unit 7 @ 192.0.2.10:502 is answering again after" in caplog.text
    assert "(4 failed polls in a row)" in caplog.text
    assert "unit 7 @ 192.0.2.10:502: poll ok in" in caplog.text


async def test_write_retry_is_logged(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_unit: MockModbusUnit,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A retried write says what was written and that it was retried."""
    caplog.set_level(logging.DEBUG)
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    real = mock_unit.write_coil
    calls = 0

    async def flaky(address: int, value: bool) -> None:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise ModbusError("noise")
        await real(address, value)

    mock_unit.write_coil = flaky  # type: ignore[method-assign]
    await config_entry.runtime_data.coordinator.async_write_relay("relay_2", value=True)
    assert "unit 7 @ 192.0.2.10:502: writing relay_2 -> on" in caplog.text
    assert "reconnecting and retrying once" in caplog.text
    assert "retry of relay_2 -> on succeeded" in caplog.text


async def test_diagnostics_download(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_unit: MockModbusUnit
) -> None:
    """The diagnostics carry settings, link state, stats and register values."""
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    coordinator = config_entry.runtime_data.coordinator
    mock_unit.fail_requests(ModbusTimeoutError("no reply"))
    await coordinator.async_refresh()

    data = await async_get_config_entry_diagnostics(hass, config_entry)
    assert data["entry"]["data"][CONF_UNIT_ID] == 7
    assert data["connection"] == {
        "key": "tcp:192.0.2.10:502:rtu",
        "connected": True,
        "boards_sharing_it": 1,
    }
    assert data["communication"]["polls"] == 2
    assert data["communication"]["failed_polls"] == 1
    assert data["communication"]["success_rate_percent"] == 50
    assert "no reply" in data["communication"]["last_error"]
    assert data["communication"]["last_poll_ms"] is not None
    assert data["device"]["supports_power_on_state"] is True
    assert data["device"]["relays"]["relay_1"] is True
    assert data["device"]["diagnostics"]["firmware_version"] == "1.74"
    assert data["device"]["settings"]["baud_rate_code"] == 3
    assert data["device"]["power_on_save"]["power_on_save_mask"] == 1
    assert len(data["device"]["autooff_timers"]) == 8


async def test_failed_polls_count_towards_poll_timing(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_unit: MockModbusUnit
) -> None:
    """A slow failed poll (a timeout) shows up in the poll timing."""
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    coordinator = config_entry.runtime_data.coordinator
    mock_unit.fail_requests(ModbusTimeoutError("no reply"))
    clock = iter([100.0, 105.0])
    with patch(
        "custom_components.smart_ion.coordinator.time.monotonic",
        side_effect=lambda: next(clock, 105.0),
    ):
        await coordinator.async_refresh()
    stats = coordinator.communication_stats
    assert stats["last_poll_ms"] == 5000.0
    assert stats["max_poll_ms"] == 5000.0
