"""Tests for the entities of the integration."""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING
from unittest.mock import PropertyMock, patch

import pytest
from custom_components.smart_ion.const import DOMAIN, REMOVED_SENSOR_KEYS
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from modbus_connection import ModbusError, ModbusTimeoutError
from pytest_homeassistant_custom_component.common import async_fire_time_changed

if TYPE_CHECKING:
    from collections.abc import Generator

    from homeassistant.core import HomeAssistant
    from modbus_connection.mock import MockModbusUnit
    from pytest_homeassistant_custom_component.common import MockConfigEntry


@pytest.fixture
async def loaded(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    """Set up the integration with the seeded board."""
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()


@pytest.fixture
def entity_registry_enabled_by_default() -> Generator[None]:
    """Register every entity enabled, including the off-by-default ones."""
    with patch(
        "homeassistant.helpers.entity.Entity.entity_registry_enabled_default",
        new_callable=PropertyMock(return_value=True),
    ):
        yield


async def _poll(hass: HomeAssistant) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=60))
    await hass.async_block_till_done()


def _entity_id(hass: HomeAssistant, domain: str, unique_suffix: str) -> str:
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


@pytest.mark.usefixtures("loaded")
async def test_only_communication_sensor_is_enabled_by_default(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    """Troubleshooting sensors are registered but start disabled."""
    registry = er.async_get(hass)
    sensors = [
        e
        for e in er.async_entries_for_config_entry(registry, config_entry.entry_id)
        if e.domain == "sensor"
    ]
    enabled = {e.unique_id for e in sensors if e.disabled_by is None}
    assert enabled == {f"{config_entry.entry_id}_communication_success_rate"}
    disabled = [e for e in sensors if e.disabled_by is not None]
    # uptime, 4 counters, address, baud rate, data format, 8 + 8 raw timers
    assert len(disabled) == 24
    assert all(e.disabled_by is er.RegistryEntryDisabler.INTEGRATION for e in disabled)
    for key in REMOVED_SENSOR_KEYS:
        assert not registry.async_get_entity_id(
            "sensor", DOMAIN, f"{config_entry.entry_id}_{key}"
        )


@pytest.mark.usefixtures("entity_registry_enabled_by_default", "loaded")
async def test_troubleshooting_sensors_work_once_enabled(hass: HomeAssistant) -> None:
    """An enabled settings sensor decodes its register."""
    assert (
        hass.states.get(_entity_id(hass, "sensor", "_baud_rate_code")).state == "9600"
    )
    assert (
        hass.states.get(_entity_id(hass, "sensor", "_data_format_code")).state == "8N2"
    )
    assert hass.states.get(_entity_id(hass, "sensor", "_address")).state == "7"


@pytest.mark.usefixtures("loaded")
async def test_device_card_names_the_board_and_carries_its_identity(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    """The device is named after the entry and shows serial and firmware."""
    (device,) = dr.async_entries_for_config_entry(
        dr.async_get(hass), config_entry.entry_id
    )
    assert device.name == "Smart iON CS-8 (7)"
    assert device.model == "CS-8"
    assert device.serial_number == "SN12345"
    assert device.sw_version == "1.74"
    state = hass.states.get(_entity_id(hass, "switch", "_relay_1"))
    assert state.attributes["friendly_name"] == "Smart iON CS-8 (7) Relay 1"


async def test_retired_sensors_are_removed_from_the_registry(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    """Sensors of earlier versions are dropped; same-key numbers survive."""
    config_entry.add_to_hass(hass)
    registry = er.async_get(hass)
    for key in REMOVED_SENSOR_KEYS:
        registry.async_get_or_create(
            "sensor",
            DOMAIN,
            f"{config_entry.entry_id}_{key}",
            config_entry=config_entry,
        )
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    for key in REMOVED_SENSOR_KEYS:
        assert not registry.async_get_entity_id(
            "sensor", DOMAIN, f"{config_entry.entry_id}_{key}"
        )
    assert hass.states.get(_entity_id(hass, "number", "_debounce_duration_ms"))


@pytest.mark.usefixtures("loaded")
async def test_communication_sensor_keeps_updating_while_board_is_down(
    hass: HomeAssistant, mock_unit: MockModbusUnit
) -> None:
    """Failures after the board went unavailable still reach the sensor."""
    entity_id = _entity_id(hass, "sensor", "_communication_success_rate")
    mock_unit.fail_requests(ModbusTimeoutError("first"))
    await _poll(hass)
    await _poll(hass)
    down = hass.states.get(entity_id)
    mock_unit.fail_requests(ModbusTimeoutError("later"))
    await _poll(hass)
    still_down = hass.states.get(entity_id)
    assert int(still_down.state) < int(down.state)
    assert "later" in still_down.attributes["last_error"]
