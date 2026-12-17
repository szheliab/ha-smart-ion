"""Diagnostic sensors for Smart iON CS-8."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTime

from .const import BAUD_RATES, DATA_FORMATS
from .entity import SmartIonEntity

if TYPE_CHECKING:
    from collections.abc import Mapping

    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

    from .coordinator import SmartIonCoordinator
    from .data import SmartIonConfigEntry


@dataclass(frozen=True, kw_only=True)
class SmartIonSensorDescription(SensorEntityDescription):
    """Describe one Smart iON sensor value."""

    field: str
    source: str
    value_map: Mapping[int, int | str] | None = None
    entity_category: EntityCategory | None = EntityCategory.DIAGNOSTIC
    entity_registry_enabled_default: bool = False


# Everything below is bus/board troubleshooting data: useful when something is
# wrong, noise on a normal day. With several boards per gateway it adds up
# fast, so these start disabled and are enabled per entity when needed.
# Module name, serial number and firmware live on the device card instead
# (see ``entity.py``); debounce / long-press are the ``number`` entities.
_COUNTERS = ("request_count", "no_response_count", "error_count", "crc_error_count")

DESCRIPTIONS: tuple[SmartIonSensorDescription, ...] = (
    SmartIonSensorDescription(
        key="uptime",
        translation_key="uptime",
        field="uptime",
        source="diagnostics",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        suggested_unit_of_measurement=UnitOfTime.HOURS,
        suggested_display_precision=1,
    ),
    *(
        SmartIonSensorDescription(
            key=key,
            translation_key=key,
            field=key,
            source="diagnostics",
            state_class=SensorStateClass.TOTAL_INCREASING,
        )
        for key in _COUNTERS
    ),
    SmartIonSensorDescription(
        key="address",
        translation_key="address",
        field="address",
        source="settings",
    ),
    SmartIonSensorDescription(
        key="baud_rate_code",
        translation_key="baud_rate",
        field="baud_rate_code",
        source="settings",
        native_unit_of_measurement="baud",
        value_map=BAUD_RATES,
    ),
    SmartIonSensorDescription(
        key="data_format_code",
        translation_key="data_format",
        field="data_format_code",
        source="settings",
        value_map=DATA_FORMATS,
    ),
    *(
        SmartIonSensorDescription(
            key=f"autooff_relay_{index}_raw",
            translation_key="autooff_raw",
            translation_placeholders={"relay": str(index)},
            field=f"autooff_relay_{index}_raw",
            source="autooff_timers",
        )
        for index in range(1, 9)
    ),
    *(
        SmartIonSensorDescription(
            key=f"delay_relay_{index}_raw",
            translation_key="delay_raw",
            translation_placeholders={"relay": str(index)},
            field=f"delay_relay_{index}_raw",
            source="delay_timers",
        )
        for index in range(1, 9)
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,  # noqa: ARG001
    entry: SmartIonConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up diagnostic sensor entities."""
    coordinator = entry.runtime_data.coordinator
    async_add_entities(
        [
            *(SmartIonSensor(coordinator, description) for description in DESCRIPTIONS),
            SmartIonCommunicationSensor(coordinator),
        ]
    )


class SmartIonSensor(SmartIonEntity, SensorEntity):
    """A read-only Smart iON CS-8 configuration register."""

    entity_description: SmartIonSensorDescription

    def __init__(
        self, coordinator: SmartIonCoordinator, description: SmartIonSensorDescription
    ) -> None:
        """Initialize the diagnostic sensor entity."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> str | int | float | None:
        """Return the current register value."""
        source = getattr(self.coordinator.device, self.entity_description.source)
        value = getattr(source, self.entity_description.field)
        value_map = self.entity_description.value_map
        if value_map is not None and isinstance(value, int):
            return value_map.get(value, value)
        return value


class SmartIonCommunicationSensor(SmartIonEntity, SensorEntity):
    """Share of recent polls that got a valid reply from this board."""

    _attr_translation_key = "communication_success_rate"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 0

    def __init__(self, coordinator: SmartIonCoordinator) -> None:
        """Initialize the communication quality sensor."""
        super().__init__(coordinator, "communication_success_rate")

    @property
    def available(self) -> bool:
        """Stay available while the board is down: that is when it matters."""
        return True

    @property
    def native_value(self) -> int | None:
        """Return the success rate over the most recent polls."""
        return self.coordinator.communication_success_rate

    @property
    def extra_state_attributes(self) -> dict[str, str | None]:
        """Return the last communication error, if any."""
        return {"last_error": self.coordinator.last_error}
