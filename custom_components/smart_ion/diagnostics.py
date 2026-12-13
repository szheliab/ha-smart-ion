"""Diagnostics download for a Smart iON CS-8 config entry."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .connection import async_boards_on_connection

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from modbus_connection.model import Component

    from .data import SmartIonConfigEntry

COMPONENTS = (
    "relays",
    "inputs",
    "diagnostics",
    "settings",
    "power_on_save",
    "power_on_state",
    "autooff_timers",
    "delay_timers",
)


def _values(component: Component) -> dict[str, Any]:
    """Return the last-read value of every field of one component."""
    return {name: getattr(component, name) for name in component.declared_fields}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: SmartIonConfigEntry
) -> dict[str, Any]:
    """
    Return what a bug report needs: settings, link state and register values.

    Nothing here is secret (the host is a local address), so no redaction.
    """
    coordinator = entry.runtime_data.coordinator
    device = coordinator.device
    return {
        "entry": {"title": entry.title, "data": dict(entry.data)},
        "connection": {
            "key": entry.runtime_data.connection_key,
            "connected": coordinator.connection.connected,
            "boards_sharing_it": len(
                async_boards_on_connection(hass, entry.runtime_data.connection_key)
            ),
        },
        "communication": coordinator.communication_stats,
        "device": {
            "supports_power_on_state": device.supports_power_on_state,
            **{name: _values(getattr(device, name)) for name in COMPONENTS},
        },
    }
