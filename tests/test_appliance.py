from unittest.mock import AsyncMock

import pytest
from aiohttp import ClientResponseError

from pyelectroluxgroup.appliance import Appliance
from pyelectroluxgroup.auth import Auth
from pyelectroluxgroup.map import InteractiveMap, MemoryMap, Room, Zone
from tests.conftest import FakeClientSession


def _make_auth(session: FakeClientSession) -> Auth:
    return Auth(
        session=session,  # type: ignore[arg-type]
        host="https://api.developer.electrolux.one/api/v1",
        api_key="mock_api_key",
        async_get_access_token=AsyncMock(return_value="mock_access_token"),
    )


def _make_appliance(session: FakeClientSession) -> Appliance:
    return Appliance(
        {
            "applianceId": "app-123",
            "applianceName": "Living Room Purifier",
            "applianceType": "PUREA9",
        },
        _make_auth(session),
    )


@pytest.mark.asyncio
async def test_send_command_200_json():
    """send_command returns parsed JSON on 200 JSON response."""
    session = FakeClientSession()
    appliance = _make_appliance(session)
    url = "https://api.developer.electrolux.one/api/v1/appliances/app-123/command"
    resp = session.put_stub(url, status=200, payload={"result": "accepted"})

    result = await appliance.send_command({"Fanspeed": 3})
    assert result == {"result": "accepted"}
    assert resp is not None and resp.released is True


@pytest.mark.asyncio
async def test_send_command_204_empty_body():
    """send_command returns None on 204 empty response."""
    session = FakeClientSession()
    appliance = _make_appliance(session)
    url = "https://api.developer.electrolux.one/api/v1/appliances/app-123/command"
    resp = session.put_stub(url, status=204, body="")

    result = await appliance.send_command({"Workmode": "Auto"})
    assert result is None
    assert resp is not None and resp.released is True


@pytest.mark.asyncio
async def test_send_command_200_plain_text():
    """send_command returns raw text when 200 response is non-JSON."""
    session = FakeClientSession()
    appliance = _make_appliance(session)
    url = "https://api.developer.electrolux.one/api/v1/appliances/app-123/command"
    resp = session.put_stub(url, status=200, body="OK", content_type="text/plain")

    result = await appliance.send_command({"Workmode": "Auto"})
    assert result == "OK"
    assert resp is not None and resp.released is True


@pytest.mark.asyncio
async def test_send_command_502_html_raises_client_response_error():
    """send_command raises ClientResponseError (not ContentTypeError) and releases resp."""
    session = FakeClientSession()
    appliance = _make_appliance(session)
    url = "https://api.developer.electrolux.one/api/v1/appliances/app-123/command"
    resp = session.put_stub(
        url,
        status=502,
        body="<html><body>Bad Gateway</body></html>",
        content_type="text/html",
    )

    with pytest.raises(ClientResponseError) as exc_info:
        await appliance.send_command({"Workmode": "Auto"})
    assert exc_info.value.status == 502
    assert resp is not None and resp.released is True


@pytest.mark.asyncio
async def test_async_update_and_properties():
    """async_update fetches /info once and refreshes /state on each call."""
    session = FakeClientSession()
    appliance = _make_appliance(session)
    assert appliance.id == "app-123"
    assert appliance.name == "Living Room Purifier"
    assert appliance.type == "PUREA9"

    info_url = "https://api.developer.electrolux.one/api/v1/appliances/app-123/info"
    state_url = "https://api.developer.electrolux.one/api/v1/appliances/app-123/state"
    info_resp = session.get_stub(
        info_url,
        payload={
            "applianceInfo": {
                "serialNumber": "SN123",
                "brand": "Electrolux",
                "model": "PA91-404GY",
                "pnc": "950011524",
                "deviceType": "AIR_PURIFIER",
            },
            "capabilities": {"Fanspeed": {"min": 1, "max": 9}},
        },
    )
    state_resp_1 = session.get_stub(
        state_url,
        payload={
            "status": "enabled",
            "connectionState": "Connected",
            "properties": {"reported": {"Fanspeed": 2}},
        },
    )
    state_resp_2 = session.get_stub(
        state_url,
        payload={
            "status": "enabled",
            "connectionState": "Connected",
            "properties": {"reported": {"Fanspeed": 5}},
        },
    )

    await appliance.async_update()
    assert appliance.serial_number == "SN123"
    assert appliance.brand == "Electrolux"
    assert appliance.model == "PA91-404GY"
    assert appliance.pnc == "950011524"
    assert appliance.device_type == "AIR_PURIFIER"
    assert appliance.status == "enabled"
    assert appliance.connection_state == "Connected"
    assert appliance.state == {"Fanspeed": 2}
    assert appliance.capabilities == {"Fanspeed": {"min": 1, "max": 9}}
    assert info_resp is not None and info_resp.released is True
    assert state_resp_1 is not None and state_resp_1.released is True

    await appliance.async_update()
    assert appliance.state == {"Fanspeed": 5}
    assert state_resp_2 is not None and state_resp_2.released is True


@pytest.mark.asyncio
async def test_maps_and_zone_power_mode():
    """InteractiveMap and MemoryMap parse zones/rooms and handle optional fields."""
    session = FakeClientSession()
    appliance = _make_appliance(session)
    interactive_url = (
        "https://api.developer.electrolux.one/api/v1/appliances/app-123/interactiveMap"
    )
    memory_url = (
        "https://api.developer.electrolux.one/api/v1/appliances/app-123/memoryMap"
    )
    session.get_stub(
        interactive_url,
        payload=[
            {
                "id": "map-1",
                "name": "Downstairs",
                "zones": [
                    {
                        "id": "z-1",
                        "name": "Kitchen",
                        "zoneType": "clean",
                        "powerMode": 2,
                    },
                    {
                        "id": "z-2",
                        "name": "Hallway",
                        "zoneType": "avoid",
                    },
                ],
            }
        ],
    )
    session.get_stub(
        memory_url,
        payload=[
            {
                "id": "mmap-1",
                "rooms": [{"id": "r-1", "name": "Bedroom"}],
            }
        ],
    )

    interactive_maps = await appliance.async_get_interactive_maps()
    assert len(interactive_maps) == 1
    imap = interactive_maps[0]
    assert isinstance(imap, InteractiveMap)
    assert imap.id == "map-1"
    assert imap.name == "Downstairs"
    assert len(imap.zones) == 2
    assert isinstance(imap.zones[0], Zone)
    assert imap.zones[0].type == "clean"
    assert imap.zones[0].power_mode == 2
    assert imap.zones[1].power_mode is None
    assert imap.areas == list(imap.zones)

    memory_maps = await appliance.async_get_memory_maps()
    assert len(memory_maps) == 1
    mmap = memory_maps[0]
    assert isinstance(mmap, MemoryMap)
    assert mmap.id == "mmap-1"
    assert mmap.name is None
    assert len(mmap.rooms) == 1
    assert isinstance(mmap.rooms[0], Room)
    assert mmap.rooms[0].id == "r-1"
    assert mmap.rooms[0].name == "Bedroom"
    assert mmap.areas == list(mmap.rooms)
