"""Select entities for Smart iON CS-8 input switch types."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.exceptions import ServiceValidationError

from .device import (
    INPUT_COUNT,
    POWER_ON_OFF,
    POWER_ON_ON,
    POWER_ON_OPTIONS,
    POWER_ON_PREVIOUS,
    RELAY_COUNT,
)
from .entity import SmartIonEntity

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

    from .coordinator import SmartIonCoordinator
    from .data import SmartIonConfigEntry

OPTION_MOMENTARY = "momentary"
OPTION_STATE = "state"
OPTIONS = [OPTION_MOMENTARY, OPTION_STATE]


async def async_setup_entry(
    hass: HomeAssistant,  # noqa: ARG001
    entry: SmartIonConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up input switch-type select entities."""
    coordinator = entry.runtime_data.coordinator
    async_add_entities(
        SmartIonInputModeSelect(coordinator, index)
        for index in range(1, INPUT_COUNT + 1)
    )
    async_add_entities(
        SmartIonPowerOnSelect(coordinator, index) for index in range(1, RELAY_COUNT + 1)
    )


class SmartIonInputModeSelect(SmartIonEntity, SelectEntity):
    """Switch type (momentary or state) of one input."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_options = OPTIONS

    def __init__(self, coordinator: SmartIonCoordinator, index: int) -> None:
        """Initialize the select entity for input ``index`` (1-8)."""
        super().__init__(coordinator, f"input_{index}_switch_type")
        self._index = index
        self._attr_translation_key = "input_switch_type"
        self._attr_translation_placeholders = {"input": str(index)}

    @property
    def current_option(self) -> str | None:
        """Return the configured switch type of this input."""
        mask = self.coordinator.device.settings.input_mode_mask
        if mask is None:
            return None
        return OPTION_STATE if mask >> (self._index - 1) & 1 else OPTION_MOMENTARY

    async def async_select_option(self, option: str) -> None:
        """Write the switch type, preserving the other inputs' bits."""
        await self.coordinator.async_write(
            lambda: self.coordinator.device.async_set_input_mode(
                self._index, state=option == OPTION_STATE
            ),
            f"input {self._index} switch type = {option}",
        )
        self.coordinator.request_diagnostics_refresh()
        await self.coordinator.async_request_refresh()


class SmartIonPowerOnSelect(SmartIonEntity, SelectEntity):
    """What one relay does when the board regains power."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: SmartIonCoordinator, index: int) -> None:
        """Initialize the power-on select entity for relay ``index`` (1-8)."""
        super().__init__(coordinator, f"relay_{index}_power_on")
        self._index = index
        self._attr_translation_key = "power_on_behavior"
        self._attr_translation_placeholders = {"relay": str(index)}
        # "on" needs register 0x0404 (firmware 1.60+); the first refresh has
        # already probed it, so older boards only offer off / previous.
        if coordinator.device.supports_power_on_state:
            self._attr_options = list(POWER_ON_OPTIONS)
        else:
            self._attr_options = [POWER_ON_OFF, POWER_ON_PREVIOUS]

    @property
    def current_option(self) -> str | None:
        """Return the configured power-on behavior of this relay."""
        option = self.coordinator.device.power_on_behavior(self._index)
        return option if option in self.options else None

    async def async_select_option(self, option: str) -> None:
        """Write the power-on behavior, preserving the other relays' bits."""
        if (
            option == POWER_ON_ON
            and not self.coordinator.device.supports_power_on_state
        ):
            msg = "This board's firmware does not support power-on state 'on'."
            raise ServiceValidationError(msg)
        await self.coordinator.async_write(
            lambda: self.coordinator.device.async_set_power_on(self._index, option),
            f"relay {self._index} power-on behavior = {option}",
        )
        self.coordinator.request_diagnostics_refresh()
        await self.coordinator.async_request_refresh()
