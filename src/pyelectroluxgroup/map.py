from typing import Any


class Area:
    """Class representing a zone in an interactive map."""

    def __init__(self, data: dict[str, Any]) -> None:
        """Initialize the zone with data."""
        self.data = data

    @property
    def id(self) -> str:
        """Return the area ID."""
        return self.data["id"]

    @property
    def name(self) -> str:
        """Return the area name."""
        return self.data["name"]


class Zone(Area):
    """Class representing a zone in an interactive map."""

    def __init__(self, data: dict[str, Any]) -> None:
        """Initialize the zone with data."""
        super().__init__(data)

    @property
    def type(self) -> str:
        """Return the zone type."""
        return self.data["zoneType"]

    @property
    def power_mode(self) -> str | int | None:
        """Return the power mode of the zone."""
        return self.data.get("powerMode")


class Room(Area):
    """Class representing a room in a memory map."""

    def __init__(self, data: dict[str, Any]) -> None:
        """Initialize the room with data."""
        super().__init__(data)


class Map:
    """Base class for maps for RVCs."""

    def __init__(self, data: dict[str, Any]) -> None:
        """Initialize the map with data."""
        self.data = data

    @property
    def id(self) -> str:
        """Return the map ID."""
        return self.data["id"]

    @property
    def name(self) -> str | None:
        """Return the map name."""
        return self.data.get("name")

    @property
    def areas(self) -> list[Area]:
        return []


class InteractiveMap(Map):
    """Class for interactive maps, used in Pure i8 and i9 RVCs."""

    def __init__(self, data: dict[str, Any]) -> None:
        """Initialize the interactive map with data."""
        super().__init__(data)
        self.zones: list[Zone] = [Zone(zone) for zone in data.get("zones") or []]

    @property
    def areas(self) -> list[Area]:
        return list(self.zones)


class MemoryMap(Map):
    """Class for memory maps, used in 700 series RVCs."""

    def __init__(self, data: dict[str, Any]) -> None:
        """Initialize the memory map with data."""
        super().__init__(data)
        self.rooms: list[Room] = [Room(room) for room in data.get("rooms") or []]

    @property
    def areas(self) -> list[Area]:
        return list(self.rooms)
