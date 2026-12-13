"""Config flow for the Smart iON CS-8 custom integration."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
)
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
)
from modbus_connection import (
    ModbusError,
    ModbusExceptionError,
    ModbusProtocolError,
    ModbusTimeoutError,
)

from .connection import async_peek_connection, build_connection, connection_label
from .const import (
    CONF_BAUDRATE,
    CONF_BYTESIZE,
    CONF_DELAY,
    CONF_DEVICE,
    CONF_FRAMER,
    CONF_PARITY,
    CONF_STOPBITS,
    CONF_TIMEOUT,
    CONF_TRANSPORT,
    CONF_UNIT_ID,
    DEFAULT_BAUDRATE,
    DEFAULT_BYTESIZE,
    DEFAULT_DELAY,
    DEFAULT_FRAMER,
    DEFAULT_PARITY,
    DEFAULT_STOPBITS,
    DEFAULT_TCP_PORT,
    DEFAULT_TIMEOUT,
    DEFAULT_UNIT_ID,
    DOMAIN,
    TRANSPORT_SERIAL,
    TRANSPORT_TCP,
)

_LOGGER = logging.getLogger(__name__)

# "socket" first: a gateway in "Modbus TCP to RTU" mode is the recommended
# setup; "rtu" is for a transparent (RTU-over-TCP) gateway.
FRAMER_SELECTOR = SelectSelector(
    SelectSelectorConfig(options=["socket", "rtu"], translation_key="framer")
)


def _probe_error(err: Exception) -> str:
    """
    Map a failed probe to the form error that tells the user where to look.

    Order matters: ``ModbusTimeoutError`` is also an ``OSError``.
    """
    if isinstance(err, ModbusTimeoutError):
        return "no_response"
    if isinstance(err, (ModbusProtocolError, ModbusExceptionError)):
        return "invalid_response"
    return "cannot_connect"


UNIT_ID_SELECTOR = vol.All(
    NumberSelector(
        NumberSelectorConfig(min=1, max=247, step=1, mode=NumberSelectorMode.BOX)
    ),
    vol.Coerce(int),
)

STEP_TCP = vol.Schema(
    {
        vol.Required(CONF_HOST): str,
        vol.Required(CONF_PORT, default=DEFAULT_TCP_PORT): int,
        vol.Required(CONF_FRAMER, default=DEFAULT_FRAMER): FRAMER_SELECTOR,
        vol.Required(CONF_UNIT_ID, default=DEFAULT_UNIT_ID): UNIT_ID_SELECTOR,
        vol.Optional(CONF_TIMEOUT, default=DEFAULT_TIMEOUT): vol.All(
            vol.Coerce(float), vol.Range(min=0)
        ),
        vol.Optional(CONF_DELAY, default=DEFAULT_DELAY): vol.All(
            vol.Coerce(float), vol.Range(min=0)
        ),
    }
)

STEP_SERIAL = vol.Schema(
    {
        vol.Required(CONF_DEVICE): str,
        vol.Required(CONF_BAUDRATE, default=DEFAULT_BAUDRATE): int,
        vol.Required(CONF_BYTESIZE, default=DEFAULT_BYTESIZE): vol.In([7, 8]),
        vol.Required(CONF_PARITY, default=DEFAULT_PARITY): vol.In(["N", "E", "O"]),
        vol.Required(CONF_STOPBITS, default=DEFAULT_STOPBITS): vol.In([1, 2]),
        vol.Required(CONF_UNIT_ID, default=DEFAULT_UNIT_ID): UNIT_ID_SELECTOR,
        vol.Optional(CONF_TIMEOUT, default=DEFAULT_TIMEOUT): vol.All(
            vol.Coerce(float), vol.Range(min=0)
        ),
        vol.Optional(CONF_DELAY, default=DEFAULT_DELAY): vol.All(
            vol.Coerce(float), vol.Range(min=0)
        ),
    }
)


def _tcp_schema(data: dict[str, Any]) -> vol.Schema:
    """Build TCP schema with defaults taken from existing entry data."""
    return vol.Schema(
        {
            vol.Required(CONF_HOST, default=data.get(CONF_HOST, "")): str,
            vol.Required(CONF_PORT, default=data.get(CONF_PORT, DEFAULT_TCP_PORT)): int,
            vol.Required(
                CONF_FRAMER, default=data.get(CONF_FRAMER, DEFAULT_FRAMER)
            ): FRAMER_SELECTOR,
            vol.Required(
                CONF_UNIT_ID, default=data.get(CONF_UNIT_ID, DEFAULT_UNIT_ID)
            ): UNIT_ID_SELECTOR,
            vol.Optional(
                CONF_TIMEOUT, default=data.get(CONF_TIMEOUT, DEFAULT_TIMEOUT)
            ): vol.All(vol.Coerce(float), vol.Range(min=0)),
            vol.Optional(
                CONF_DELAY, default=data.get(CONF_DELAY, DEFAULT_DELAY)
            ): vol.All(vol.Coerce(float), vol.Range(min=0)),
        }
    )


def _serial_schema(data: dict[str, Any]) -> vol.Schema:
    """Build serial schema with defaults taken from existing entry data."""
    return vol.Schema(
        {
            vol.Required(CONF_DEVICE, default=data.get(CONF_DEVICE, "")): str,
            vol.Required(
                CONF_BAUDRATE, default=data.get(CONF_BAUDRATE, DEFAULT_BAUDRATE)
            ): int,
            vol.Required(
                CONF_BYTESIZE, default=data.get(CONF_BYTESIZE, DEFAULT_BYTESIZE)
            ): vol.In([7, 8]),
            vol.Required(
                CONF_PARITY, default=data.get(CONF_PARITY, DEFAULT_PARITY)
            ): vol.In(["N", "E", "O"]),
            vol.Required(
                CONF_STOPBITS, default=data.get(CONF_STOPBITS, DEFAULT_STOPBITS)
            ): vol.In([1, 2]),
            vol.Required(
                CONF_UNIT_ID, default=data.get(CONF_UNIT_ID, DEFAULT_UNIT_ID)
            ): UNIT_ID_SELECTOR,
            vol.Optional(
                CONF_TIMEOUT, default=data.get(CONF_TIMEOUT, DEFAULT_TIMEOUT)
            ): vol.All(vol.Coerce(float), vol.Range(min=0)),
            vol.Optional(
                CONF_DELAY, default=data.get(CONF_DELAY, DEFAULT_DELAY)
            ): vol.All(vol.Coerce(float), vol.Range(min=0)),
        }
    )


class SmartIonConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for a Smart iON CS-8 board."""

    VERSION = 1
    _reconfigure_entry: ConfigEntry | None = None

    async def async_step_user(
        self,
        user_input: dict[str, Any] | None = None,  # noqa: ARG002
    ) -> ConfigFlowResult:
        """Let the user choose how the board is reached."""
        return self.async_show_menu(step_id="user", menu_options=["tcp", "serial"])

    async def _async_probe(self, data: dict[str, Any]) -> None:
        """
        Check that a board answers on ``data``'s bus.

        Reuses the connection of boards already set up on the same gateway, so
        probing never opens a second link that would see their traffic.
        """
        shared = async_peek_connection(self.hass, data)
        connection = shared or build_connection(data)
        try:
            await connection.connect()
            await connection.for_unit(int(data[CONF_UNIT_ID])).read_coils(0, 1)
        finally:
            if shared is None:
                await connection.close()

    @staticmethod
    def _probe_failed(data: dict[str, Any], err: Exception) -> str:
        """Log why the probe failed and return the matching form error."""
        error = _probe_error(err)
        _LOGGER.warning(
            "Probe of unit %s via %s failed (%s): %s: %s",
            data[CONF_UNIT_ID],
            connection_label(data),
            error,
            type(err).__name__,
            err,
        )
        return error

    async def _async_step_transport(
        self,
        transport: str,
        schema: vol.Schema,
        user_input: dict[str, Any] | None,
    ) -> ConfigFlowResult:
        """Validate and create an entry for a given transport."""
        errors: dict[str, str] = {}
        if user_input is not None:
            unit_id = int(user_input[CONF_UNIT_ID])
            endpoint = user_input.get(CONF_HOST) or user_input.get(CONF_DEVICE)
            await self.async_set_unique_id(f"{transport}_{endpoint}_{unit_id}")
            self._abort_if_unique_id_configured()

            data = {**user_input, CONF_TRANSPORT: transport}
            try:
                await self._async_probe(data)
            except (ModbusError, OSError, ValueError) as err:
                errors["base"] = self._probe_failed(data, err)
            else:
                return self.async_create_entry(
                    title=f"Smart iON CS-8 ({unit_id})",
                    data={**user_input, CONF_TRANSPORT: transport},
                )
        return self.async_show_form(
            step_id=transport, data_schema=schema, errors=errors
        )

    async def async_step_tcp(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Configure a board reached over TCP / RTU-over-TCP."""
        return await self._async_step_transport(TRANSPORT_TCP, STEP_TCP, user_input)

    async def async_step_serial(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Configure a board reached over a serial/USB port."""
        return await self._async_step_transport(
            TRANSPORT_SERIAL, STEP_SERIAL, user_input
        )

    async def async_step_reconfigure(
        self,
        user_input: dict[str, Any] | None = None,  # noqa: ARG002
    ) -> ConfigFlowResult:
        """Handle the built-in Reconfigure action from an existing entry."""
        self._reconfigure_entry = self._get_reconfigure_entry()
        return self.async_show_menu(
            step_id="reconfigure",
            menu_options=["reconfigure_tcp", "reconfigure_serial"],
        )

    async def _async_step_reconfigure_transport(
        self,
        transport: str,
        schema: vol.Schema,
        user_input: dict[str, Any] | None,
    ) -> ConfigFlowResult:
        """Validate and persist updated connection details via Reconfigure."""
        errors: dict[str, str] = {}
        entry = self._reconfigure_entry or self._get_reconfigure_entry()
        current = dict(entry.data)
        if user_input is not None:
            merged = {**current, **user_input, CONF_TRANSPORT: transport}
            unit_id = int(merged[CONF_UNIT_ID])
            endpoint = merged.get(CONF_HOST) or merged.get(CONF_DEVICE)
            new_unique_id = f"{transport}_{endpoint}_{unit_id}"
            duplicate = self.hass.config_entries.async_entry_for_domain_unique_id(
                self.handler, new_unique_id
            )
            if duplicate is not None and duplicate.entry_id != entry.entry_id:
                return self.async_abort(reason="already_configured")

            try:
                await self._async_probe(merged)
            except (ModbusError, OSError, ValueError) as err:
                errors["base"] = self._probe_failed(merged, err)
            else:
                return self.async_update_reload_and_abort(
                    entry,
                    unique_id=new_unique_id,
                    data_updates=merged,
                )
        return self.async_show_form(
            step_id=f"reconfigure_{transport}",
            data_schema=schema,
            errors=errors,
        )

    async def async_step_reconfigure_tcp(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Reconfigure a board reached over TCP / RTU-over-TCP."""
        entry = self._reconfigure_entry or self._get_reconfigure_entry()
        return await self._async_step_reconfigure_transport(
            TRANSPORT_TCP,
            _tcp_schema(dict(entry.data)),
            user_input,
        )

    async def async_step_reconfigure_serial(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Reconfigure a board reached over a serial/USB port."""
        entry = self._reconfigure_entry or self._get_reconfigure_entry()
        return await self._async_step_reconfigure_transport(
            TRANSPORT_SERIAL,
            _serial_schema(dict(entry.data)),
            user_input,
        )
