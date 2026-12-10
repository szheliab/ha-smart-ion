"""Coordinator for Smart iON CS-8 live state."""

from __future__ import annotations

import logging
from collections import deque
from typing import TYPE_CHECKING

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from modbus_connection import ModbusError, ModbusTimeoutError

from .connection import connection_label
from .const import (
    COMMUNICATION_HISTORY_POLLS,
    DIAGNOSTIC_UPDATE_EVERY_POLLS,
    DOMAIN,
    FAILURES_BEFORE_UNAVAILABLE,
    SCAN_INTERVAL,
    UNREACHABLE_SCAN_INTERVAL,
)
from .device import SmartIonCS8

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from homeassistant.core import HomeAssistant
    from modbus_connection.pymodbus import PymodbusConnection

    from .data import SmartIonConfigEntry

_LOGGER = logging.getLogger(__name__)

TIMEOUT_HINT = (
    "no valid reply: the board is silent or its replies are corrupted. "
    "Check its address, baud rate / data format (9600 8N2 by default, "
    "all boards on the bus must match the gateway) and the RS-485 A/B wiring"
)


class SmartIonCoordinator(DataUpdateCoordinator[SmartIonCS8]):
    """Poll relay and settings state for one Smart iON CS-8 board."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: SmartIonConfigEntry,
        device: SmartIonCS8,
        connection: PymodbusConnection,
    ) -> None:
        """Initialize the coordinator for one Smart iON CS-8 board."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=SCAN_INTERVAL,
        )
        self.device = device
        self.connection = connection
        self._poll_count = 0
        self._force_diagnostics_refresh = True
        self._consecutive_failures = 0
        self._had_success = False
        self._recent_polls: deque[bool] = deque(maxlen=COMMUNICATION_HISTORY_POLLS)
        self.last_error: str | None = None

    @property
    def communication_success_rate(self) -> int | None:
        """Return the share of recent polls that got a valid reply, in percent."""
        if not self._recent_polls:
            return None
        return round(100 * sum(self._recent_polls) / len(self._recent_polls))

    def request_diagnostics_refresh(self) -> None:
        """Force diagnostics to refresh in the next poll cycle."""
        self._force_diagnostics_refresh = True

    async def async_write(self, write: Callable[[], Awaitable[None]]) -> None:
        """
        Run one device write, reconnecting and retrying once on failure.

        A single unanswered request on the RS-485 bus is expected to be
        transient noise: the polling loop below already shrugs one off on
        every refresh, so a manual action should get the same tolerance
        instead of surfacing it straight to the user as a failed action.
        A second failure is raised as ``HomeAssistantError``.
        """
        try:
            await write()
        except ModbusError:
            try:
                await self.connection.connect()
                await write()
            except (ModbusError, OSError) as err:
                msg = f"Error communicating with Smart iON CS-8: {err}"
                raise HomeAssistantError(msg) from err

    async def async_write_relay(self, field: str, *, value: bool) -> None:
        """Write one relay coil, reconnecting and retrying once on failure."""
        await self.async_write(lambda: self.device.relays.write(field, value=value))

    async def _async_update_data(self) -> SmartIonCS8:
        refresh_diagnostics = (
            self._force_diagnostics_refresh
            or self._poll_count % DIAGNOSTIC_UPDATE_EVERY_POLLS == 0
        )
        self._poll_count += 1
        self._force_diagnostics_refresh = False
        try:
            await self.device.async_update(refresh_diagnostics=refresh_diagnostics)
        except ModbusError as err:
            # Make sure the next poll finds the diagnostics it skipped.
            self._force_diagnostics_refresh = (
                self._force_diagnostics_refresh or refresh_diagnostics
            )
            self._consecutive_failures += 1
            self._recent_polls.append(False)
            self.last_error = str(err)
            await self._async_reconnect_if_down()
            if self._had_success and (
                self._consecutive_failures < FAILURES_BEFORE_UNAVAILABLE
            ):
                # One lost frame on a noisy RS-485 bus is expected: keep the
                # last values rather than flapping every entity unavailable,
                # and do not retry now (a silent board costs a full timeout
                # and the whole shared bus waits for it).
                _LOGGER.debug("Tolerating one failed poll: %s", err)
                return self.device
            # A board that stopped answering is polled slowly so it does not
            # keep hogging the shared bus with timeouts.
            self.update_interval = UNREACHABLE_SCAN_INTERVAL
            hint = f" ({TIMEOUT_HINT})" if isinstance(err, ModbusTimeoutError) else ""
            endpoint = connection_label(self.config_entry.data)
            msg = f"Error communicating with Smart iON CS-8 at {endpoint}: {err}{hint}"
            raise UpdateFailed(msg) from err
        self._recent_polls.append(True)
        self._had_success = True
        self._consecutive_failures = 0
        self.update_interval = SCAN_INTERVAL
        return self.device

    async def _async_reconnect_if_down(self) -> None:
        """Re-open the shared link if it dropped; never raises."""
        if self.connection.connected:
            return
        try:
            await self.connection.connect()
        except (ModbusError, OSError) as err:
            _LOGGER.debug("Reconnect failed: %s", err)
