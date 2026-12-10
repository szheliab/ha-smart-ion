"""
Vendorized Smart iON CS-8 device model.

This mirrors ``device-library/src/smart_ion`` so the custom integration is
self-contained and can be installed via the Marketplace without a separate PyPI release.
Keep this file in sync with the device library if the register map changes.
"""

from __future__ import annotations

from asyncio import Lock
from typing import TYPE_CHECKING

from modbus_connection import IllegalDataAddressError, IllegalFunctionError
from modbus_connection.model import (
    Component,
    ComponentGroup,
    coil,
    discrete_input,
    integer,
    string,
    uint32,
)

if TYPE_CHECKING:
    from modbus_connection import ModbusUnit

RELAY_COUNT = 8
INPUT_COUNT = 8

POWER_ON_OFF = "off"
POWER_ON_ON = "on"
POWER_ON_PREVIOUS = "previous"
POWER_ON_OPTIONS = (POWER_ON_OFF, POWER_ON_ON, POWER_ON_PREVIOUS)


class Relays(Component):
    """The eight switched relay outputs of one Smart iON CS-8 board."""

    relay_1 = coil(0x000, writable=True)
    relay_2 = coil(0x001, writable=True)
    relay_3 = coil(0x002, writable=True)
    relay_4 = coil(0x003, writable=True)
    relay_5 = coil(0x004, writable=True)
    relay_6 = coil(0x005, writable=True)
    relay_7 = coil(0x006, writable=True)
    relay_8 = coil(0x007, writable=True)


class Inputs(Component):
    """The eight read-only discrete inputs of one Smart iON CS-8 board."""

    di_1 = discrete_input(0x000)
    di_2 = discrete_input(0x001)
    di_3 = discrete_input(0x002)
    di_4 = discrete_input(0x003)
    di_5 = discrete_input(0x004)
    di_6 = discrete_input(0x005)
    di_7 = discrete_input(0x006)
    di_8 = discrete_input(0x007)


class Diagnostics(Component):
    """Read-only diagnostic values exposed in input registers."""

    register_space = "input"

    module_name = string(0x00C0, 10)
    serial_number = string(0x00BB, 5)
    firmware_version = string(0x00CC, 2)

    uptime = uint32(0x0205, unit="s")
    request_count = uint32(0x020A)
    no_response_count = uint32(0x020C)
    error_count = uint32(0x020E)
    crc_error_count = uint32(0x0210)


class Settings(Component):
    """Holding-register configuration values."""

    address = integer(0x0100, signed=False)
    baud_rate_code = integer(0x0101, signed=False)
    data_format_code = integer(0x0102, signed=False)
    debounce_duration_ms = integer(0x0103, signed=False, unit="ms", writable=True)
    long_press_threshold_ms = integer(0x0104, signed=False, unit="ms", writable=True)

    # 0x0302: bit N-1 selects the switch type of input N (0 momentary, 1 state)
    input_mode_mask = integer(0x0302, signed=False, writable=True)


class PowerOnSave(Component):
    """
    Which outputs restore their previous state after power returns.

    Bit N-1 = output N (register 0x0401): 0 do not save, 1 restore the previous
    state. Only effective for outputs whose input is unbound (0x0402) or bound
    to a momentary/trigger input (0x0302).
    """

    power_on_save_mask = integer(0x0401, signed=False, writable=True)


class PowerOnState(Component):
    """
    Initial state of outputs that do not restore their previous state.

    Bit N-1 = output N (register 0x0404, firmware 1.60+): 0 off, 1 on.
    """

    power_on_state_mask = integer(0x0404, signed=False, writable=True)


class AutoOffTimers(Component):
    """Raw packed AutoOff timers in holding registers 0x0421-0x0428."""

    autooff_relay_1_raw = integer(0x0421, signed=False)
    autooff_relay_2_raw = integer(0x0422, signed=False)
    autooff_relay_3_raw = integer(0x0423, signed=False)
    autooff_relay_4_raw = integer(0x0424, signed=False)
    autooff_relay_5_raw = integer(0x0425, signed=False)
    autooff_relay_6_raw = integer(0x0426, signed=False)
    autooff_relay_7_raw = integer(0x0427, signed=False)
    autooff_relay_8_raw = integer(0x0428, signed=False)


class DelayTimers(Component):
    """Raw packed delay timers in holding registers 0x0431-0x0438."""

    delay_relay_1_raw = integer(0x0431, signed=False)
    delay_relay_2_raw = integer(0x0432, signed=False)
    delay_relay_3_raw = integer(0x0433, signed=False)
    delay_relay_4_raw = integer(0x0434, signed=False)
    delay_relay_5_raw = integer(0x0435, signed=False)
    delay_relay_6_raw = integer(0x0436, signed=False)
    delay_relay_7_raw = integer(0x0437, signed=False)
    delay_relay_8_raw = integer(0x0438, signed=False)


class SmartIonCS8:
    """An 8-channel Smart iON CS-8 Modbus relay/contactor board."""

    def __init__(self, unit: ModbusUnit) -> None:
        """Build the device model over the given unit; performs no I/O."""
        self.unit = unit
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
        self._fast_components = ComponentGroup(
            unit,
            (
                self.relays,
                self.inputs,
            ),
        )
        self._diagnostic_components = ComponentGroup(
            unit,
            (
                self.diagnostics,
                self.settings,
                self.autooff_timers,
                self.delay_timers,
            ),
        )

    async def async_update(self, *, refresh_diagnostics: bool = True) -> None:
        """Refresh fast-changing entities and diagnostics on demand."""
        await self._fast_components.async_update()
        if refresh_diagnostics:
            await self._diagnostic_components.async_update()
            await self.async_update_power_on()

    async def async_update_power_on(self) -> None:
        """
        Refresh the power-on registers.

        The initial-state register (0x0404) needs firmware 1.60+; a board that
        answers with an illegal-address error is remembered as not supporting
        it, so older boards keep working.
        """
        await self.power_on_save.async_update()
        if self.supports_power_on_state is False:
            return
        try:
            await self.power_on_state.async_update()
        except IllegalDataAddressError, IllegalFunctionError:
            self.supports_power_on_state = False
        else:
            self.supports_power_on_state = True

    def power_on_behavior(self, index: int) -> str | None:
        """Return one relay's power-on behaviour: off, on or previous."""
        if not 1 <= index <= RELAY_COUNT:
            msg = f"relay index must be 1-{RELAY_COUNT}, got {index}"
            raise ValueError(msg)
        save = self.power_on_save.power_on_save_mask
        if save is None:
            return None
        bit = 1 << (index - 1)
        if save & bit:
            return POWER_ON_PREVIOUS
        state = self.power_on_state.power_on_state_mask
        return POWER_ON_ON if state is not None and state & bit else POWER_ON_OFF

    async def async_set_power_on(self, index: int, option: str) -> None:
        """Set one relay's power-on behaviour, preserving the other relays."""
        if not 1 <= index <= RELAY_COUNT:
            msg = f"relay index must be 1-{RELAY_COUNT}, got {index}"
            raise ValueError(msg)
        if option not in POWER_ON_OPTIONS:
            msg = f"unknown power-on behavior {option!r}"
            raise ValueError(msg)
        async with self._power_on_lock:
            await self.async_update_power_on()
            if option == POWER_ON_ON and not self.supports_power_on_state:
                msg = "power-on state 'on' needs firmware 1.60 or newer"
                raise ValueError(msg)
            save = self.power_on_save.power_on_save_mask
            if save is None:
                msg = "power-on registers could not be read"
                raise RuntimeError(msg)
            bit = 1 << (index - 1)
            if self.supports_power_on_state:
                state = self.power_on_state.power_on_state_mask or 0
                new_state = state | bit if option == POWER_ON_ON else state & ~bit
                if new_state != state:
                    await self.power_on_state.write("power_on_state_mask", new_state)
            new_save = save | bit if option == POWER_ON_PREVIOUS else save & ~bit
            if new_save != save:
                await self.power_on_save.write("power_on_save_mask", new_save)

    async def async_set_relay(self, index: int, *, value: bool) -> None:
        """Turn one relay (1-8) on or off."""
        if not 1 <= index <= RELAY_COUNT:
            msg = f"relay index must be 1-{RELAY_COUNT}, got {index}"
            raise ValueError(msg)
        await self.relays.write(f"relay_{index}", value=value)

    async def async_set_input_mode(self, index: int, *, state: bool) -> None:
        """Set one input's mode while preserving the other input mode bits."""
        if not 1 <= index <= INPUT_COUNT:
            msg = f"input index must be 1-{INPUT_COUNT}, got {index}"
            raise ValueError(msg)
        async with self._input_mode_lock:
            await self.settings.async_update()
            mask = self.settings.input_mode_mask
            if mask is None:
                msg = "input mode register could not be read"
                raise RuntimeError(msg)
            bit = 1 << (index - 1)
            mask = mask | bit if state else mask & ~bit
            await self.settings.write("input_mode_mask", mask)

    def relay_state(self, index: int) -> bool | None:
        """Return the last-known state of one relay (1-8)."""
        if not 1 <= index <= RELAY_COUNT:
            msg = f"relay index must be 1-{RELAY_COUNT}, got {index}"
            raise ValueError(msg)
        return getattr(self.relays, f"relay_{index}")

    def input_state(self, index: int) -> bool | None:
        """Return the last-known state of one discrete input (1-8)."""
        if not 1 <= index <= INPUT_COUNT:
            msg = f"input index must be 1-{INPUT_COUNT}, got {index}"
            raise ValueError(msg)
        return getattr(self.inputs, f"di_{index}")
