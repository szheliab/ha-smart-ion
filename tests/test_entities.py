"""Tests for the entities of the integration."""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING

import pytest
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util
from modbus_connection import ModbusError, ModbusTimeoutError
from pytest_homeassistant_custom_component.common import async_fire_time_changed

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from modbus_connection.mock import MockModbusUnit
    from pytest_homeassistant_custom_component.common import MockConfigEntry


@pytest.fixture
async def loaded(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    """Set up the integration with the seeded board."""
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()


async def _poll(hass: HomeAssistant) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=60))
    await hass.async_block_till_done()


def _entity_id(hass: HomeAssistant, domain: str, unique_suffix: str) -> str:
    from homeassistant.helpers import entity_registry as er

    registry = er.async_get(hass)
    entries = [
        e
        for e in registry.entities.values()
        if e.domain == domain and e.unique_id.endswith(unique_suffix)
    ]
    assert len(entries) == 1
    return entries[0].entity_id


@pytest.mark.usefixtures("loaded")
async def test_entities_reflect_device_state(hass: HomeAssistant) -> None:
    """Relays, inputs, settings and the input mode map from the registers."""
    assert hass.states.get(_entity_id(hass, "switch", "_relay_1")).state == "on"
    assert hass.states.get(_entity_id(hass, "switch", "_relay_2")).state == "off"
    assert hass.states.get(_entity_id(hass, "binary_sensor", "_di_1")).state == "off"
    assert hass.states.get(_entity_id(hass, "binary_sensor", "_di_2")).state == "on"
    assert (
        hass.states.get(_entity_id(hass, "number", "_debounce_duration_ms")).state
        == "25.0"
    )
    assert (
        hass.states.get(_entity_id(hass, "select", "_input_1_switch_type")).state
        == "momentary"
    )
    assert (
        hass.states.get(_entity_id(hass, "select", "_input_2_switch_type")).state
        == "state"
    )
    assert (
        hass.states.get(_entity_id(hass, "sensor", "_baud_rate_code")).state == "9600"
    )
    assert (
        hass.states.get(_entity_id(hass, "sensor", "_data_format_code")).state == "8N2"
    )


@pytest.mark.usefixtures("loaded")
async def test_switch_turn_on_and_off(
    hass: HomeAssistant, mock_unit: MockModbusUnit
) -> None:
    """Switching a relay writes its coil."""
    entity_id = _entity_id(hass, "switch", "_relay_2")
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": entity_id}, blocking=True
    )
    assert mock_unit.coil[1] is True
    assert hass.states.get(entity_id).state == "on"
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": entity_id}, blocking=True
    )
    assert mock_unit.coil[1] is False
    assert hass.states.get(entity_id).state == "off"


@pytest.mark.usefixtures("loaded")
async def test_switch_retries_once_after_transient_error(
    hass: HomeAssistant, mock_unit: MockModbusUnit
) -> None:
    """One failed write is retried after reconnecting."""
    calls = {"n": 0}
    real = mock_unit.write_coil

    async def flaky(address: int, value: bool) -> None:
        calls["n"] += 1
        if calls["n"] == 1:
            raise ModbusError("noise")
        await real(address, value)

    mock_unit.write_coil = flaky  # type: ignore[method-assign]
    await hass.services.async_call(
        "switch",
        "turn_on",
        {"entity_id": _entity_id(hass, "switch", "_relay_2")},
        blocking=True,
    )
    assert calls["n"] == 2
    assert mock_unit.coil[1] is True


@pytest.mark.usefixtures("loaded")
async def test_switch_raises_ha_error_when_write_keeps_failing(
    hass: HomeAssistant, mock_unit: MockModbusUnit
) -> None:
    """A write that fails twice surfaces a HomeAssistantError."""
    mock_unit.fail_write(1, ModbusError("dead"), register_type="coil")
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            "switch",
            "turn_on",
            {"entity_id": _entity_id(hass, "switch", "_relay_2")},
            blocking=True,
        )


@pytest.mark.usefixtures("loaded")
async def test_number_writes_register(
    hass: HomeAssistant, mock_unit: MockModbusUnit
) -> None:
    """Setting a number writes the holding register."""
    await hass.services.async_call(
        "number",
        "set_value",
        {"entity_id": _entity_id(hass, "number", "_debounce_duration_ms"), "value": 50},
        blocking=True,
    )
    assert mock_unit.holding[0x0103] == 50


@pytest.mark.usefixtures("loaded")
async def test_select_changes_only_its_bit(
    hass: HomeAssistant, mock_unit: MockModbusUnit
) -> None:
    """Changing one input's mode preserves the other inputs' bits."""
    await hass.services.async_call(
        "select",
        "select_option",
        {
            "entity_id": _entity_id(hass, "select", "_input_1_switch_type"),
            "option": "state",
        },
        blocking=True,
    )
    assert mock_unit.holding[0x0302] == 0b0000_0011


@pytest.mark.usefixtures("loaded")
async def test_entities_unavailable_when_board_stops_answering(
    hass: HomeAssistant, mock_unit: MockModbusUnit
) -> None:
    """Entities turn unavailable after failed updates and recover."""
    entity_id = _entity_id(hass, "switch", "_relay_1")
    mock_unit.fail_requests(ModbusError("no answer"))
    await _poll(hass)
    assert hass.states.get(entity_id).state == "on"  # one lost poll is tolerated
    await _poll(hass)
    assert hass.states.get(entity_id).state == "unavailable"
    mock_unit.fail_requests(None)
    await _poll(hass)
    assert hass.states.get(entity_id).state == "on"


@pytest.mark.usefixtures("loaded")
async def test_communication_success_rate_tracks_failed_polls(
    hass: HomeAssistant, mock_unit: MockModbusUnit
) -> None:
    """The success-rate sensor stays available and shows the last error."""
    entity_id = _entity_id(hass, "sensor", "_communication_success_rate")
    assert hass.states.get(entity_id).state == "100"
    mock_unit.fail_requests(ModbusTimeoutError("no reply"))
    await _poll(hass)
    await _poll(hass)
    state = hass.states.get(entity_id)
    assert state.state != "unavailable"
    assert int(state.state) < 100
    assert "no reply" in state.attributes["last_error"]
    mock_unit.fail_requests(None)
    await _poll(hass)
    assert int(hass.states.get(entity_id).state) > int(state.state)
