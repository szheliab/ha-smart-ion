"""Diagnostic sensors for Smart iON CS-8."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from homeassistant.components.sensor import (
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, EntityCategory

from .entity import SmartIonEntity

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

    from .coordinator import SmartIonCoordinator
    from .data import SmartIonConfigEntry


@dataclass(frozen=True, kw_only=True)
class SmartIonSensorDescription(SensorEntityDescription):
    """Describe one Smart iON sensor value."""

    field: str
    source: str
    value_map: dict[int, int | str] | None = None


DESCRIPTIONS: tuple[SmartIonSensorDescription, ...] = (
    SmartIonSensorDescription(
        key="module_name",
        name="Module name",
        field="module_name",
        source="diagnostics",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SmartIonSensorDescription(
        key="serial_number",
        name="Serial number",
        field="serial_number",
        source="diagnostics",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SmartIonSensorDescription(
        key="firmware_version",
        name="Firmware version",
        field="firmware_version",
        source="diagnostics",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SmartIonSensorDescription(
        key="uptime",
        name="Uptime",
        field="uptime",
        source="diagnostics",
        native_unit_of_measurement="s",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SmartIonSensorDescription(
        key="request_count",
        name="Request count",
        field="request_count",
        source="diagnostics",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SmartIonSensorDescription(
        key="no_response_count",
        name="No-response count",
        field="no_response_count",
        source="diagnostics",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SmartIonSensorDescription(
        key="error_count",
        name="Error count",
        field="error_count",
        source="diagnostics",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SmartIonSensorDescription(
        key="crc_error_count",
        name="CRC error count",
        field="crc_error_count",
        source="diagnostics",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SmartIonSensorDescription(
        key="address",
        name="Module address",
        field="address",
        source="settings",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SmartIonSensorDescription(
        key="baud_rate_code",
        name="Baud rate",
        field="baud_rate_code",
        source="settings",
        native_unit_of_measurement="baud",
        value_map={
            1: 2400,
            2: 4800,
            3: 9600,
            4: 14400,
            5: 19200,
            6: 28800,
            7: 38400,
            8: 57600,
            9: 115200,
        },
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SmartIonSensorDescription(
        key="data_format_code",
        name="Data format",
        field="data_format_code",
        source="settings",
        value_map={
            1: "8N1",
            2: "8N2",
            3: "8E1",
            4: "8O1",
        },
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SmartIonSensorDescription(
        key="debounce_duration_ms",
        name="Debounce duration",
        field="debounce_duration_ms",
        source="settings",
        native_unit_of_measurement="ms",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SmartIonSensorDescription(
        key="long_press_threshold_ms",
        name="Long press threshold",
        field="long_press_threshold_ms",
        source="settings",
        native_unit_of_measurement="ms",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    *(
        SmartIonSensorDescription(
            key=f"autooff_relay_{index}_raw",
            name=f"AutoOff Relay {index} Raw",
            field=f"autooff_relay_{index}_raw",
            source="autooff_timers",
            entity_category=EntityCategory.DIAGNOSTIC,
        )
        for index in range(1, 9)
    ),
    *(
        SmartIonSensorDescription(
            key=f"delay_relay_{index}_raw",
            name=f"Delay Relay {index} Raw",
            field=f"delay_relay_{index}_raw",
            source="delay_timers",
            entity_category=EntityCategory.DIAGNOSTIC,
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
