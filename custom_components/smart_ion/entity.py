"""Shared Smart iON entity behavior."""

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import SmartIonCoordinator

DEFAULT_MODEL = "CS-8"


def _text(value: object) -> str | None:
    """Return a register string without padding, or None if it is empty."""
    if not isinstance(value, str):
        return None
    return value.strip(" \x00") or None


def device_info(coordinator: SmartIonCoordinator) -> DeviceInfo:
    """
    Describe one board for the device registry.

    The name is the config entry title ("Smart iON CS-8 (104)"), so several
    boards behind one gateway can be told apart. Module name, serial number
    and firmware come from the diagnostics the first refresh already read.
    """
    entry = coordinator.config_entry
    diagnostics = coordinator.device.diagnostics
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        manufacturer="Smart iON",
        model=_text(diagnostics.module_name) or DEFAULT_MODEL,
        name=entry.title,
        serial_number=_text(diagnostics.serial_number),
        sw_version=_text(diagnostics.firmware_version),
    )


class SmartIonEntity(CoordinatorEntity[SmartIonCoordinator]):
    """Entity attached to one Smart iON CS-8."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: SmartIonCoordinator, key: str) -> None:
        """Initialize the shared entity attributes for one Smart iON CS-8."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_{key}"
        self._attr_device_info = device_info(coordinator)
