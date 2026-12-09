"""Tests for the configuration/settings registers."""

from __future__ import annotations

import asyncio

import pytest
from modbus_connection import IllegalDataAddressError

from smart_ion import Settings, SmartIonCS8

pytestmark = pytest.mark.asyncio


async def test_settings_reads_configured_address(mock_modbus_unit) -> None:
    """The board settings are read from holding registers 0x0100-0x0104."""
    mock_modbus_unit.load_raw(
        {
            "holding": {
                0x0100: 7,
                0x0101: 3,
                0x0102: 2,
                0x0103: 25,
                0x0104: 1000,
            }
        }
    )
    settings = Settings(mock_modbus_unit)
    await settings.async_update()
    assert settings.address == 7
    assert settings.baud_rate_code == 3
    assert settings.data_format_code == 2
    assert settings.debounce_duration_ms == 25
    assert settings.long_press_threshold_ms == 1000


async def test_settings_unread_is_none(mock_modbus_unit) -> None:
    """Before the first update, the address is unknown."""
    settings = Settings(mock_modbus_unit)
    assert settings.address is None


async def test_writable_settings_can_be_updated(mock_modbus_unit) -> None:
    """Debounce and long-press values can be written and read back."""
    settings = Settings(mock_modbus_unit)
    await settings.write("debounce_duration_ms", 50)
    await settings.write("long_press_threshold_ms", 1500)
    await settings.async_update()
    assert settings.debounce_duration_ms == 50
    assert settings.long_press_threshold_ms == 1500


async def test_input_mode_mask_read_and_write(mock_modbus_unit) -> None:
    """The input switch-type bitmask lives in holding register 0x0302."""
    mock_modbus_unit.load_raw({"holding": {0x0302: 0b101}})
    settings = Settings(mock_modbus_unit)
    await settings.async_update()
    assert settings.input_mode_mask == 0b101
    await settings.write("input_mode_mask", 0b110)
    await settings.async_update()
    assert settings.input_mode_mask == 0b110


async def test_set_input_modes_preserves_bits_during_concurrent_writes(
    mock_modbus_unit,
) -> None:
    """Concurrent input mode changes do not overwrite each other's bits."""
    mock_modbus_unit.load_raw({"holding": {0x0302: 0b1000}})
    device = SmartIonCS8(mock_modbus_unit)
    await asyncio.gather(
        device.async_set_input_mode(1, state=True),
        device.async_set_input_mode(2, state=True),
    )
    await device.settings.async_update()
    assert device.settings.input_mode_mask == 0b1011


async def test_power_on_behavior_decoding(mock_modbus_unit) -> None:
    """0x0401 (restore) takes precedence over 0x0404 (initial state)."""
    mock_modbus_unit.load_raw({"holding": {0x0401: 0b001, 0x0404: 0b101}})
    device = SmartIonCS8(mock_modbus_unit)
    await device.async_update()
    assert device.supports_power_on_state is True
    assert device.power_on_behavior(1) == "previous"
    assert device.power_on_behavior(2) == "off"
    assert device.power_on_behavior(3) == "on"


async def test_set_power_on_preserves_other_relays(mock_modbus_unit) -> None:
    """Each choice flips only its own bit in both registers."""
    mock_modbus_unit.load_raw({"holding": {0x0401: 0b0010, 0x0404: 0b0100}})
    device = SmartIonCS8(mock_modbus_unit)
    await device.async_set_power_on(1, "on")
    await device.async_set_power_on(2, "off")
    await device.async_set_power_on(3, "previous")
    assert mock_modbus_unit.holding[0x0401] == 0b0100
    assert mock_modbus_unit.holding[0x0404] == 0b0001


async def test_power_on_without_initial_state_register(mock_modbus_unit) -> None:
    """Firmware < 1.60 has no 0x0404: 'on' is rejected, others still work."""
    mock_modbus_unit.fail_read(0x0404, IllegalDataAddressError())
    device = SmartIonCS8(mock_modbus_unit)
    await device.async_update_power_on()
    assert device.supports_power_on_state is False
    with pytest.raises(ValueError):
        await device.async_set_power_on(1, "on")
    await device.async_set_power_on(1, "previous")
    assert mock_modbus_unit.holding[0x0401] == 0b1


async def test_power_on_rejects_bad_arguments(mock_modbus_unit) -> None:
    """Out-of-range relays and unknown options are refused."""
    device = SmartIonCS8(mock_modbus_unit)
    with pytest.raises(ValueError):
        await device.async_set_power_on(0, "off")
    with pytest.raises(ValueError):
        await device.async_set_power_on(1, "sometimes")
    with pytest.raises(ValueError):
        device.power_on_behavior(9)
