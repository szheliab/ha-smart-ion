"""Tests for the per-relay power-on behavior select."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from modbus_connection import IllegalDataAddressError, ModbusError

from .conftest import find_entity_id

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from modbus_connection.mock import MockModbusUnit
    from pytest_homeassistant_custom_component.common import MockConfigEntry

SAVE = 0x0401
STATE = 0x0404


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _select(hass: HomeAssistant, relay: int, option: str) -> None:
    await hass.services.async_call(
        "select",
        "select_option",
        {
            "entity_id": find_entity_id(hass, "select", f"_relay_{relay}_power_on"),
            "option": option,
        },
        blocking=True,
    )


def _state(hass: HomeAssistant, relay: int) -> str:
    entity_id = find_entity_id(hass, "select", f"_relay_{relay}_power_on")
    return hass.states.get(entity_id).state


async def test_entities_reflect_registers(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    """0x0401 bit set = previous; else 0x0404 bit decides on / off."""
    await _setup(hass, config_entry)
    assert _state(hass, 1) == "previous"  # save bit 0 set
    assert _state(hass, 2) == "off"
    assert _state(hass, 3) == "on"  # state bit 2 set, save bit clear
    assert _state(hass, 8) == "off"
    entity_id = find_entity_id(hass, "select", "_relay_1_power_on")
    assert hass.states.get(entity_id).attributes["options"] == [
        "off",
        "on",
        "previous",
    ]


async def test_previous_bit_wins_over_initial_state(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_unit: MockModbusUnit
) -> None:
    """A relay that restores its state ignores 0x0404, as the manual says."""
    mock_unit.load_raw({"holding": {SAVE: 0b100, STATE: 0b100}})
    await _setup(hass, config_entry)
    assert _state(hass, 3) == "previous"


@pytest.mark.parametrize(
    ("relay", "option", "save", "state"),
    [
        (2, "previous", 0b0000_0011, 0b0000_0100),
        (2, "on", 0b0000_0001, 0b0000_0110),
        (1, "off", 0b0000_0000, 0b0000_0100),
        (1, "on", 0b0000_0000, 0b0000_0101),
        (3, "off", 0b0000_0001, 0b0000_0000),
        (3, "previous", 0b0000_0101, 0b0000_0000),
    ],
)
async def test_select_writes_only_its_bits(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_unit: MockModbusUnit,
    relay: int,
    option: str,
    save: int,
    state: int,
) -> None:
    """Changing one relay keeps every other relay's power-on bits."""
    await _setup(hass, config_entry)
    await _select(hass, relay, option)
    assert mock_unit.holding[SAVE] == save
    assert mock_unit.holding[STATE] == state
    assert _state(hass, relay) == option


async def test_unchanged_registers_are_not_rewritten(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_unit: MockModbusUnit
) -> None:
    """Re-selecting the current behavior performs no register write."""
    await _setup(hass, config_entry)
    writes: list[int] = []
    mock_unit.on_write(lambda event: writes.append(event.address))
    await _select(hass, 3, "on")
    assert writes == []


async def test_old_firmware_offers_only_off_and_previous(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_unit: MockModbusUnit
) -> None:
    """A board without register 0x0404 (firmware < 1.60) still works."""
    mock_unit.fail_read(STATE, IllegalDataAddressError(), register_type="holding")
    await _setup(hass, config_entry)
    entity_id = find_entity_id(hass, "select", "_relay_1_power_on")
    assert hass.states.get(entity_id).attributes["options"] == ["off", "previous"]
    assert _state(hass, 1) == "previous"
    assert _state(hass, 3) == "off"

    with pytest.raises(ServiceValidationError):
        await _select(hass, 2, "on")

    await _select(hass, 2, "previous")
    assert mock_unit.holding[SAVE] == 0b0000_0011
    assert mock_unit.holding[STATE] == 0b0000_0100  # never written


async def test_write_failure_raises_ha_error(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_unit: MockModbusUnit
) -> None:
    """A write that keeps failing surfaces a HomeAssistantError."""
    await _setup(hass, config_entry)
    mock_unit.fail_write(SAVE, ModbusError("dead"))
    with pytest.raises(HomeAssistantError):
        await _select(hass, 2, "previous")
