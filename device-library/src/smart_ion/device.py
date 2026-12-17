"""The Smart iON CS-8 relay board, reached through a ``ModbusUnit``."""

from __future__ import annotations

from asyncio import Lock

from modbus_connection import (
    IllegalDataAddressError,
    IllegalFunctionError,
    ModbusUnit,
)
from modbus_connection.model import ComponentGroup

from .diagnostics import Diagnostics
from .inputs import INPUT_COUNT, Inputs
from .power_on import (
    POWER_ON_ON,
    POWER_ON_OPTIONS,
    POWER_ON_PREVIOUS,
    PowerOnSave,
    PowerOnState,
)
from .relays import RELAY_COUNT, Relays
from .settings import Settings
from .timers import AutoOffTimers, DelayTimers


class SmartIonCS8:
    """An 8-channel Smart iON CS-8 Modbus relay/contactor board.

    One board answers on one Modbus unit (station) address. Several boards on
    the same RS-485 line or RTU-over-TCP gateway are modelled as one
    ``SmartIonCS8`` instance per unit address, each built from its own
    ``ModbusUnit`` (``connection.for_unit(unit_id)``).
    """

    def __init__(self, unit: ModbusUnit) -> None:
        """Build the device model over the given unit; performs no I/O."""
        self._unit = unit
        self._input_mode_lock = Lock()
        self._power_on_lock = Lock()
        self.power_on_save = PowerOnSave(unit)
        self.power_on_state = PowerOnState(unit)
        self.supports_power_on_state: bool | None = None
        self.relays = Relays(unit)
        self.inputs = Inputs(unit)
        self.diagnostics = Diagnostics(unit)
        self.settings = Settings(unit)
        self.autooff_timers = AutoOffTimers(unit)
        self.delay_timers = DelayTimers(unit)
        self._components = ComponentGroup(
            unit,
            (
                self.relays,
                self.inputs,
                self.diagnostics,
                self.settings,
                self.autooff_timers,
                self.delay_timers,
            ),
        )

    async def async_update(self) -> None:
        """Refresh every sub-system in as few Modbus requests as possible."""
        await self._components.async_update()
        await self.async_update_power_on()

    async def async_update_power_on(self) -> None:
        """Refresh the power-on registers.

        The initial-state register (0x0404) needs firmware 1.60+; a board that
        answers with an illegal-address error is remembered as not supporting
        it, so older boards keep working.
        """
        await self.power_on_save.async_update()
        if self.supports_power_on_state is False:
            return
        try:
            await self.power_on_state.async_update()
        except (IllegalDataAddressError, IllegalFunctionError):
            self.supports_power_on_state = False
        else:
            self.supports_power_on_state = True

    def power_on_behavior(self, index: int) -> str | None:
        """Power-on behaviour of one relay: ``off``, ``on`` or ``previous``."""
        if not 1 <= index <= RELAY_COUNT:
            raise ValueError(f"relay index must be 1-{RELAY_COUNT}, got {index}")
        save = self.power_on_save.power_on_save_mask
        if save is None:
            return None
        bit = 1 << (index - 1)
        if save & bit:
            return POWER_ON_PREVIOUS
        state = self.power_on_state.power_on_state_mask
        return POWER_ON_ON if state is not None and state & bit else "off"

    async def async_set_power_on(self, index: int, option: str) -> None:
        """Set one relay's power-on behaviour, preserving the other relays."""
        if not 1 <= index <= RELAY_COUNT:
            raise ValueError(f"relay index must be 1-{RELAY_COUNT}, got {index}")
        if option not in POWER_ON_OPTIONS:
            raise ValueError(f"unknown power-on behaviour {option!r}")
        async with self._power_on_lock:
            await self.async_update_power_on()
            if option == POWER_ON_ON and not self.supports_power_on_state:
                raise ValueError("power-on state 'on' needs firmware 1.60 or newer")
            save = self.power_on_save.power_on_save_mask
            if save is None:
                raise RuntimeError("power-on registers could not be read")
            bit = 1 << (index - 1)
            if self.supports_power_on_state:
                state = self.power_on_state.power_on_state_mask or 0
                new_state = state | bit if option == POWER_ON_ON else state & ~bit
                if new_state != state:
                    await self.power_on_state.write("power_on_state_mask", new_state)
            new_save = save | bit if option == POWER_ON_PREVIOUS else save & ~bit
            if new_save != save:
                await self.power_on_save.write("power_on_save_mask", new_save)

    async def async_set_relay(self, index: int, value: bool) -> None:
        """Turn one relay (1-8) on or off."""
        if not 1 <= index <= RELAY_COUNT:
            raise ValueError(f"relay index must be 1-{RELAY_COUNT}, got {index}")
        await self.relays.write(f"relay_{index}", value)

    async def async_set_input_mode(self, index: int, *, state: bool) -> None:
        """Set one input's mode while preserving the other input mode bits."""
        if not 1 <= index <= INPUT_COUNT:
            raise ValueError(f"input index must be 1-{INPUT_COUNT}, got {index}")
        async with self._input_mode_lock:
            await self.settings.async_update()
            mask = self.settings.input_mode_mask
            if mask is None:
                raise RuntimeError("input mode register could not be read")
            bit = 1 << (index - 1)
            mask = mask | bit if state else mask & ~bit
            await self.settings.write("input_mode_mask", mask)

    def relay_state(self, index: int) -> bool | None:
        """Current known state of one relay (1-8), or ``None`` if not yet read."""
        if not 1 <= index <= RELAY_COUNT:
            raise ValueError(f"relay index must be 1-{RELAY_COUNT}, got {index}")
        return getattr(self.relays, f"relay_{index}")

    def input_state(self, index: int) -> bool | None:
        """Current known state of one discrete input (1-8)."""
        if not 1 <= index <= INPUT_COUNT:
            raise ValueError(f"input index must be 1-{INPUT_COUNT}, got {index}")
        return getattr(self.inputs, f"di_{index}")
