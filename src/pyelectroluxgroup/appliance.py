import json
import logging
from typing import Any

from aiohttp.client_exceptions import ClientResponseError

from pyelectroluxgroup.auth import Auth
from pyelectroluxgroup.map import InteractiveMap, MemoryMap

_LOGGER = logging.getLogger(__name__)


class Appliance:
    """Class representing an appliance."""

    def __init__(self, initial_data: dict[str, Any], auth: Auth) -> None:
        """Initialize the appliance."""
        self.auth = auth
        self.initial_data = initial_data
        self.info_data: dict[str, Any] = {}
        self.capabilities_data: dict[str, Any] = {}
        self.state_data: dict[str, Any] = {}

    @property
    def id(self) -> str:
        """Return the appliance ID."""
        return self.initial_data["applianceId"]

    @property
    def name(self) -> str:
        """Return the appliance name."""
        return self.initial_data["applianceName"]

    @property
    def type(self) -> str:
        """Return the appliance type."""
        return self.initial_data["applianceType"]

    @property
    def serial_number(self) -> str:
        """Return the appliance serial number."""
        return self.info_data["serialNumber"]

    @property
    def brand(self) -> str:
        """Return the appliance brand."""
        return self.info_data["brand"]

    @property
    def model(self) -> str:
        """Return the appliance model."""
        return self.info_data["model"]

    @property
    def pnc(self) -> str:
        """Return the appliance pnc."""
        return self.info_data["pnc"]

    @property
    def device_type(self) -> str:
        """Return the appliance device type."""
        return self.info_data["deviceType"]

    @property
    def status(self) -> str:
        """Return the appliance status."""
        return self.state_data["status"]

    @property
    def connection_state(self) -> str:
        """Return the appliance connection_state."""
        return self.state_data["connectionState"]

    @property
    def state(self) -> dict[str, Any]:
        """Return the appliance reported state."""
        return self.state_data["properties"]["reported"]

    @property
    def capabilities(self) -> dict[str, Any]:
        """Return the appliance capabilities."""
        return self.capabilities_data

    async def send_command(self, command: dict[str, Any]) -> Any:
        """Send a command to the appliance."""
        _LOGGER.debug("Sending command '%s' to appliance %s", command, self.id)
        resp = await self.auth.request(
            "put", f"appliances/{self.id}/command", json=command
        )
        try:
            try:
                resp.raise_for_status()
            except ClientResponseError:
                _LOGGER.error(
                    "Error sending command '%s' to appliance %s", command, self.id
                )
                raise

            text = await resp.text()
            if not text.strip():
                return None

            try:
                data = json.loads(text)
            except json.JSONDecodeError:
                return text

            _LOGGER.debug("Response from appliance %s: %s", self.id, data)
            return data
        finally:
            resp.release()

    async def async_update(self) -> None:
        """Update the appliance data."""
        if not self.info_data:
            resp = await self.auth.request("get", f"appliances/{self.id}/info")
            try:
                resp.raise_for_status()
                data = await resp.json()
            finally:
                resp.release()
            self.info_data = data["applianceInfo"]
            self.capabilities_data = data["capabilities"]

        resp = await self.auth.request("get", f"appliances/{self.id}/state")
        try:
            resp.raise_for_status()
            self.state_data = await resp.json()
        finally:
            resp.release()
        _LOGGER.debug(f"Appliance info {self.info_data}")
        _LOGGER.debug(f"Appliance state {self.state_data}")
        _LOGGER.debug(f"Appliance capabilities {self.capabilities_data}")

    async def async_get_interactive_maps(self) -> list[InteractiveMap]:
        """Return the interactive maps for the Pure i8 and Pure i9 RVC appliances."""
        resp = await self.auth.request("get", f"appliances/{self.id}/interactiveMap")
        try:
            resp.raise_for_status()
            maps_data = await resp.json()
        finally:
            resp.release()
        return [InteractiveMap(map_data) for map_data in maps_data]

    async def async_get_memory_maps(self) -> list[MemoryMap]:
        """Return the memory maps for the 700 series RVC appliances."""
        resp = await self.auth.request("get", f"appliances/{self.id}/memoryMap")
        try:
            resp.raise_for_status()
            maps_data = await resp.json()
        finally:
            resp.release()
        return [MemoryMap(map_data) for map_data in maps_data]
