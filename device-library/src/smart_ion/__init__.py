"""Smart iON CS-8 device library.

An asynchronous, transport-independent Python library for the **Smart iON
CS-8** 8-channel Modbus relay/contactor board, built on top of
``modbus_connection``'s device-modelling framework.
"""

from .device import SmartIonCS8
from .diagnostics import Diagnostics
from .inputs import INPUT_COUNT, Inputs
from .power_on import (
    POWER_ON_OPTIONS,
    PowerOnSave,
    PowerOnState,
)
from .relays import RELAY_COUNT, Relays
from .settings import Settings
from .timers import AutoOffTimers, DelayTimers

__all__ = [
    "Diagnostics",
    "INPUT_COUNT",
    "Inputs",
    "RELAY_COUNT",
    "POWER_ON_OPTIONS",
    "PowerOnSave",
    "PowerOnState",
    "Relays",
    "Settings",
    "SmartIonCS8",
    "AutoOffTimers",
    "DelayTimers",
]
