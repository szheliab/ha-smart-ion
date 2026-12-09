"""Power-on behaviour registers of a Smart iON CS-8 board."""

from __future__ import annotations

from modbus_connection.model import Component, integer

POWER_ON_OFF = "off"
POWER_ON_ON = "on"
POWER_ON_PREVIOUS = "previous"
POWER_ON_OPTIONS = (POWER_ON_OFF, POWER_ON_ON, POWER_ON_PREVIOUS)


class PowerOnSave(Component):
    """Which outputs restore their previous state after power returns."""

    power_on_save_mask = integer(0x0401, signed=False, writable=True)
    """Bit N-1 = output N: 0 do not save, 1 restore the previous state.

    Only effective for outputs with their input unbound (0x0402) or bound to a
    momentary (trigger) input (0x0302).
    """


class PowerOnState(Component):
    """Initial state of outputs that do not restore their previous state."""

    power_on_state_mask = integer(0x0404, signed=False, writable=True)
    """Bit N-1 = output N: 0 off, 1 on. Firmware 1.60+ only."""
