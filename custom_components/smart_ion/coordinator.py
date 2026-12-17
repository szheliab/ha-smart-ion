"""Coordinator for Smart iON CS-8 live state."""

from __future__ import annotations

import logging
import time
from collections import deque
from typing import TYPE_CHECKING, Any

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from modbus_connection import ModbusError, ModbusTimeoutError

from .connection import connection_label
from .const import (
    COMMUNICATION_HISTORY_POLLS,
    CONF_UNIT_ID,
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
        self.unit_id = int(entry.data[CONF_UNIT_ID])
        self.endpoint = connection_label(entry.data)
        # Several boards usually share one gateway, so every log line names
        # the board; the base class uses ``name`` in its own messages too.
        self.label = f"unit {self.unit_id} @ {self.endpoint}"
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {self.label}",
            update_interval=SCAN_INTERVAL,
        )
        self.device = device
        self.connection = connection
        self._poll_count = 0
        self._force_diagnostics_refresh = True
        self._consecutive_failures = 0
        self._had_success = False
        self._recent_polls: deque[bool] = deque(maxlen=COMMUNICATION_HISTORY_POLLS)
        self._failed_polls = 0
        self._unreachable_since: float | None = None
        self._last_poll_ms: float | None = None
        self._max_poll_ms: float | None = None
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

    @property
    def communication_stats(self) -> dict[str, Any]:
        """Return polling statistics for the diagnostics download."""
        return {
            "polls": self._poll_count,
            "failed_polls": self._failed_polls,
            "consecutive_failures": self._consecutive_failures,
            "success_rate_percent": self.communication_success_rate,
            "last_poll_ms": self._last_poll_ms,
            "max_poll_ms": self._max_poll_ms,
            "last_error": self.last_error,
            "reachable": self._unreachable_since is None and self._had_success,
            "update_interval_s": (
                self.update_interval.total_seconds() if self.update_interval else None
            ),
        }

    async def async_write(
        self, write: Callable[[], Awaitable[None]], what: str
    ) -> None:
        """
        Run one device write, reconnecting and retrying once on failure.

        A single unanswered request on the RS-485 bus is expected to be
        transient noise: the polling loop below already shrugs one off on
        every refresh, so a manual action should get the same tolerance
        instead of surfacing it straight to the user as a failed action.
        A second failure is raised as ``HomeAssistantError``. ``what``
        describes the write ("relay_2 -> on") for the log and the error.
        """
        _LOGGER.debug("%s: writing %s", self.label, what)
        try:
            await write()
        except ModbusError as first:
            _LOGGER.debug(
                "%s: writing %s failed (%s); reconnecting and retrying once",
                self.label,
                what,
                first,
            )
            try:
                await self.connection.connect()
                await write()
            except (ModbusError, OSError) as err:
                msg = (
                    f"Smart iON CS-8 unit {self.unit_id} at {self.endpoint}: "
                    f"writing {what} failed twice: {err}"
                )
                raise HomeAssistantError(msg) from err
            _LOGGER.debug("%s: retry of %s succeeded", self.label, what)

    async def async_write_relay(self, field: str, *, value: bool) -> None:
        """Write one relay coil, reconnecting and retrying once on failure."""
        await self.async_write(
            lambda: self.device.relays.write(field, value=value),
            f"{field} -> {'on' if value else 'off'}",
        )

    async def _async_update_data(self) -> SmartIonCS8:
        refresh_diagnostics = (
            self._force_diagnostics_refresh
            or self._poll_count % DIAGNOSTIC_UPDATE_EVERY_POLLS == 0
        )
        self._poll_count += 1
        self._force_diagnostics_refresh = False
        started = time.monotonic()
        try:
            await self.device.async_update(refresh_diagnostics=refresh_diagnostics)
        except ModbusError as err:
            # Make sure the next poll finds the diagnostics it skipped.
            self._force_diagnostics_refresh = (
                self._force_diagnostics_refresh or refresh_diagnostics
            )
            # Slow polls are mostly the failed ones (a timeout), so they count
            # towards the poll timing as well.
            self._record_poll_duration(started)
            self._consecutive_failures += 1
            self._failed_polls += 1
            self._recent_polls.append(False)
            self.last_error = f"{type(err).__name__}: {err}"
            await self._async_reconnect_if_down()
            if self._had_success and (
                self._consecutive_failures < FAILURES_BEFORE_UNAVAILABLE
            ):
                # One lost frame on a noisy RS-485 bus is expected: keep the
                # last values rather than flapping every entity unavailable,
                # and do not retry now (a silent board costs a full timeout
                # and the whole shared bus waits for it).
                _LOGGER.debug(
                    "%s: poll failed after %.0f ms (%s); keeping the last values "
                    "(success rate %s%%)",
                    self.label,
                    self._last_poll_ms,
                    self.last_error,
                    self.communication_success_rate,
                )
                return self.device
            # A board that stopped answering is polled slowly so it does not
            # keep hogging the shared bus with timeouts.
            self.update_interval = UNREACHABLE_SCAN_INTERVAL
            if self._unreachable_since is None:
                self._unreachable_since = started
            hint = f" ({TIMEOUT_HINT})" if isinstance(err, ModbusTimeoutError) else ""
            # The base class logs this once when the board goes unavailable
            # (and "recovered" once it is back), not on every failed poll.
            msg = (
                f"Smart iON CS-8 unit {self.unit_id} at {self.endpoint} is not "
                f"answering ({self._consecutive_failures} failed poll(s) in a row, "
                f"retrying every {UNREACHABLE_SCAN_INTERVAL.total_seconds():.0f} s): "
                f"{self.last_error}{hint}"
            )
            if not self.last_update_success:
                # The base class only notifies listeners when availability
                # changes, so a board that stays down would freeze the
                # always-available communication sensor at its first failure.
                self.async_update_listeners()
            raise UpdateFailed(msg) from err
        self._record_poll_duration(started)
        if self._unreachable_since is not None:
            _LOGGER.info(
                "%s is answering again after %.0f s (%d failed polls in a row)",
                self.label,
                time.monotonic() - self._unreachable_since,
                self._consecutive_failures,
            )
            self._unreachable_since = None
        _LOGGER.debug(
            "%s: poll ok in %.0f ms%s",
            self.label,
            self._last_poll_ms,
            " (with diagnostics and settings)" if refresh_diagnostics else "",
        )
        self._recent_polls.append(True)
        self._had_success = True
        self._consecutive_failures = 0
        self.update_interval = SCAN_INTERVAL
        return self.device

    def _record_poll_duration(self, started: float) -> None:
        """Remember how long the poll that began at ``started`` took."""
        self._last_poll_ms = round((time.monotonic() - started) * 1000, 1)
        self._max_poll_ms = max(self._max_poll_ms or 0.0, self._last_poll_ms)

    async def _async_reconnect_if_down(self) -> None:
        """Re-open the shared link if it dropped; never raises."""
        if self.connection.connected:
            return
        _LOGGER.debug("%s: link to %s is down, reconnecting", self.label, self.endpoint)
        try:
            await self.connection.connect()
        except (ModbusError, OSError) as err:
            _LOGGER.debug(
                "%s: reconnect to %s failed: %s", self.label, self.endpoint, err
            )
        else:
            _LOGGER.info("Reconnected to %s", self.endpoint)
