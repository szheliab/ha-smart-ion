"""
The Smart iON CS-8 custom integration.

Vendorizes the ``smart_ion`` device model (see ``device.py``) so this
integration is self-contained and testable via the Marketplace today, without depending
on Home Assistant's not-yet-released shared ``modbus_connection`` integration.
It owns its Modbus connection directly and closes it on unload.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from homeassistant.const import Platform
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import entity_registry as er
from modbus_connection import ModbusError

from .connection import (
    async_get_connection,
    async_release_connection,
    connection_label,
)
from .const import (
    BAUD_RATES,
    CONF_DELAY,
    CONF_TIMEOUT,
    CONF_UNIT_ID,
    DATA_FORMATS,
    DOMAIN,
    MESSAGE_SPACING,
    REMOVED_SENSOR_KEYS,
)
from .coordinator import SmartIonCoordinator
from .data import SmartIonConfigEntry, SmartIonRuntimeData
from .device import SmartIonCS8

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from modbus_connection import ModbusUnit

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]


async def _async_release(
    hass: HomeAssistant, entry: SmartIonConfigEntry, unit: ModbusUnit
) -> None:
    """Withdraw this board's link requirements and release the shared link."""
    unit.require_timeout(None)
    unit.require_connect_delay(None)
    unit.set_message_spacing(0)
    await async_release_connection(hass, entry.entry_id, entry.data)


def _log_board_summary(entry: SmartIonConfigEntry, device: SmartIonCS8) -> None:
    """Log once what the board reported about itself at setup."""
    diagnostics = device.diagnostics
    settings = device.settings
    _LOGGER.info(
        "'%s' is ready: module %s, serial %s, firmware %s; the board reports "
        "address %s, %s baud, %s; power-on state 'on' (register 0x0404) is %s",
        entry.title,
        diagnostics.module_name,
        diagnostics.serial_number,
        diagnostics.firmware_version,
        settings.address,
        BAUD_RATES.get(settings.baud_rate_code, settings.baud_rate_code),
        DATA_FORMATS.get(settings.data_format_code, settings.data_format_code),
        "supported" if device.supports_power_on_state else "not supported",
    )


def _async_remove_retired_sensors(
    hass: HomeAssistant, entry: SmartIonConfigEntry
) -> None:
    """Drop registry entries of sensors this version no longer creates."""
    registry = er.async_get(hass)
    for key in REMOVED_SENSOR_KEYS:
        entity_id = registry.async_get_entity_id(
            Platform.SENSOR, DOMAIN, f"{entry.entry_id}_{key}"
        )
        if entity_id is not None:
            _LOGGER.debug("Removing retired sensor %s", entity_id)
            registry.async_remove(entity_id)


async def async_setup_entry(hass: HomeAssistant, entry: SmartIonConfigEntry) -> bool:
    """
    Set up a Smart iON CS-8 board from a config entry.

    All boards behind one gateway or serial port share a single connection:
    requests are then serialized on the half-duplex RS-485 bus instead of
    colliding.
    """
    endpoint = connection_label(entry.data)
    _LOGGER.info(
        "Setting up '%s': unit %s via %s (timeout %s s, connect delay %s s)",
        entry.title,
        entry.data[CONF_UNIT_ID],
        endpoint,
        entry.data[CONF_TIMEOUT],
        entry.data[CONF_DELAY],
    )
    connection = async_get_connection(hass, entry.entry_id, entry.data)
    unit = connection.for_unit(int(entry.data[CONF_UNIT_ID]))
    unit.require_timeout(float(entry.data[CONF_TIMEOUT]))
    unit.require_connect_delay(float(entry.data[CONF_DELAY]))
    unit.set_message_spacing(MESSAGE_SPACING)
    try:
        await connection.connect()
    except (ModbusError, OSError) as err:
        await _async_release(hass, entry, unit)
        msg = f"Unable to connect to Smart iON CS-8 at {endpoint}: {err}"
        raise ConfigEntryNotReady(msg) from err
    device = SmartIonCS8(unit)
    coordinator = SmartIonCoordinator(hass, entry, device, connection)

    try:
        await coordinator.async_config_entry_first_refresh()
    except BaseException:
        # Setup is aborting: do not leak this board's claim on the connection.
        await _async_release(hass, entry, unit)
        raise

    _log_board_summary(entry, device)
    entry.runtime_data = SmartIonRuntimeData(
        connection=connection, coordinator=coordinator
    )
    _async_remove_retired_sensors(hass, entry)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: SmartIonConfigEntry) -> bool:
    """Unload a config entry; the last board on a bus closes the connection."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await _async_release(hass, entry, entry.runtime_data.coordinator.device.unit)
    return unloaded
