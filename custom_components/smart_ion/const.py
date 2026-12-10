"""Constants for the Smart iON CS-8 custom integration."""

from datetime import timedelta
from typing import Final

DOMAIN: Final = "smart_ion"

CONF_TRANSPORT: Final = "transport"
CONF_FRAMER: Final = "framer"
CONF_UNIT_ID: Final = "unit_id"
CONF_TIMEOUT: Final = "timeout"
CONF_DELAY: Final = "delay"
CONF_DEVICE: Final = "device"
CONF_BAUDRATE: Final = "baudrate"
CONF_BYTESIZE: Final = "bytesize"
CONF_PARITY: Final = "parity"
CONF_STOPBITS: Final = "stopbits"

TRANSPORT_TCP: Final = "tcp"
TRANSPORT_SERIAL: Final = "serial"

DEFAULT_UNIT_ID: Final = 7
DEFAULT_TCP_PORT: Final = 502
DEFAULT_FRAMER: Final = "rtu"
DEFAULT_TIMEOUT: Final = 5
DEFAULT_DELAY: Final = 2
DEFAULT_BAUDRATE: Final = 9600
DEFAULT_BYTESIZE: Final = 8
DEFAULT_PARITY: Final = "N"
DEFAULT_STOPBITS: Final = 2

# Relays and inputs share a half-duplex RS-485 bus; polling faster than this
# adds load without a noticeable gain for a relay/contactor board.
# Pause around each request on the shared bus (seconds).
MESSAGE_SPACING: Final = 0.02
# A board that stops answering is polled this slowly until it recovers, so a
# dead board does not keep the shared bus busy waiting for timeouts.
UNREACHABLE_SCAN_INTERVAL: Final = timedelta(seconds=30)
# Consecutive failed polls tolerated (stale data kept) before going unavailable.
FAILURES_BEFORE_UNAVAILABLE: Final = 2
SCAN_INTERVAL: Final = timedelta(seconds=5)
DIAGNOSTIC_UPDATE_EVERY_POLLS: Final = 5

# Number of recent polls used for the "Communication success rate" sensor.
COMMUNICATION_HISTORY_POLLS = 50
