import asyncio
import logging
from unittest.mock import patch

import pytest

from pyelectroluxgroup.api import (
    STREAM_AUTH_REFRESH_COOLDOWN,
    ElectroluxHubAPI,
)
from pyelectroluxgroup.appliance import Appliance
from pyelectroluxgroup.token_manager import TokenManager
from tests.conftest import FakeClientSession

LIVESTREAM_CONFIG_URL = (
    "https://api.developer.electrolux.one/api/v1/configurations/livestream"
)
STREAM_URL = "https://livestream.developer.electrolux.one/stream"
REFRESH_URL = "https://api.developer.electrolux.one/api/v1/token/refresh"


class BreakLoopException(Exception):
    """Sentinel exception to terminate watch_appliances in tests."""


class MockTokenManager(TokenManager):
    """Mock implementation of the TokenManager for testing."""

    def __init__(self, access_token: str, refresh_token: str, api_key: str) -> None:
        super().__init__(access_token, refresh_token, api_key)
        self.token_valid = True

    def update(
        self, access_token: str, refresh_token: str, api_key: str | None = None
    ) -> None:
        super().update(access_token, refresh_token, api_key)

    def is_token_valid(self) -> bool:
        return self.token_valid

    def expire_token(self) -> None:
        """Expire the token to simulate an expired access token."""
        self.token_valid = False


@pytest.mark.asyncio
async def test_async_get_access_token():
    token_manager = MockTokenManager(
        access_token="expired_access_token",
        refresh_token="mock_refresh_token",
        api_key="mock_api_key",
    )
    token_manager.expire_token()
    session = FakeClientSession()
    resp = session.post_stub(
        REFRESH_URL,
        payload={
            "accessToken": "new_access_token",
            "refreshToken": "new_refresh_token",
        },
    )

    hub_api = ElectroluxHubAPI(session, token_manager)  # type: ignore[arg-type]
    access_token = await hub_api.async_get_access_token()

    assert access_token == "new_access_token"
    assert token_manager.access_token == "new_access_token"
    assert token_manager.refresh_token == "new_refresh_token"
    assert resp is not None and resp.released is True


@pytest.mark.asyncio
async def test_async_get_access_token_rejected_token_and_lock_concurrency():
    """Concurrent callers with the same rejected_token only trigger one refresh."""
    token_manager = MockTokenManager(
        access_token="valid_access_token",
        refresh_token="mock_refresh_token",
        api_key="mock_api_key",
    )
    session = FakeClientSession()
    session.post_stub(
        REFRESH_URL,
        payload={
            "accessToken": "refreshed_access_token",
            "refreshToken": "refreshed_refresh_token",
        },
    )

    hub_api = ElectroluxHubAPI(session, token_manager)  # type: ignore[arg-type]
    token_a, token_b = await asyncio.gather(
        hub_api.async_get_access_token(rejected_token="valid_access_token"),
        hub_api.async_get_access_token(rejected_token="valid_access_token"),
    )

    assert token_a == "refreshed_access_token"
    assert token_b == "refreshed_access_token"
    assert len(session.requests[("POST", REFRESH_URL)]) == 1


@pytest.mark.asyncio
async def test_async_get_appliances():
    token_manager = MockTokenManager(
        api_key="mock_api_key",
        access_token="valid_access_token",
        refresh_token="mock_refresh_token",
    )
    session = FakeClientSession()
    appliances_url = "https://api.developer.electrolux.one/api/v1/appliances"
    resp = session.get_stub(
        appliances_url,
        payload=[
            {
                "applianceId": "999011524",
                "applianceName": "My Air Conditioner",
                "applianceType": "AC",
                "created": "2022-07-20T08:19:06.521Z",
            }
        ],
    )

    hub_api = ElectroluxHubAPI(session, token_manager)  # type: ignore[arg-type]
    appliances = await hub_api.async_get_appliances()

    assert len(appliances) == 1
    assert isinstance(appliances[0], Appliance)
    assert appliances[0].id == "999011524"
    assert appliances[0].name == "My Air Conditioner"
    assert appliances[0].type == "AC"
    assert resp is not None and resp.released is True


@pytest.mark.asyncio
async def test_async_get_appliance():
    token_manager = MockTokenManager(
        api_key="mock_api_key",
        access_token="valid_access_token",
        refresh_token="mock_refresh_token",
    )
    session = FakeClientSession()
    appliance_id = "999011524_00:94700001-443E070ABC12"
    appliance_url = (
        f"https://api.developer.electrolux.one/api/v1/appliances/{appliance_id}/info"
    )
    resp = session.get_stub(
        appliance_url,
        payload={
            "applianceId": appliance_id,
            "applianceName": "My Air Conditioner",
            "applianceType": "AC",
            "created": "2022-07-20T08:19:06.521Z",
        },
    )

    hub_api = ElectroluxHubAPI(session, token_manager)  # type: ignore[arg-type]
    appliance = await hub_api.async_get_appliance(appliance_id)

    assert isinstance(appliance, Appliance)
    assert appliance.id == appliance_id
    assert appliance.name == "My Air Conditioner"
    assert appliance.type == "AC"
    assert resp is not None and resp.released is True


@pytest.mark.asyncio
async def test_async_get_livestream_configurations():
    token_manager = MockTokenManager(
        api_key="mock_api_key",
        access_token="valid_access_token",
        refresh_token="mock_refresh_token",
    )
    session = FakeClientSession()
    resp = session.get_stub(
        LIVESTREAM_CONFIG_URL,
        payload={
            "url": STREAM_URL,
            "appliances": [
                {
                    "applianceId": "999011524_00:94700001-443E070ABC12",
                    "properties": ["Fanspeed", "Workmode"],
                }
            ],
        },
    )

    hub_api = ElectroluxHubAPI(session, token_manager)  # type: ignore[arg-type]
    configs = await hub_api.async_get_livestream_configurations()

    assert configs["url"] == STREAM_URL
    assert len(configs["appliances"]) == 1
    assert (
        configs["appliances"][0]["applianceId"] == "999011524_00:94700001-443E070ABC12"
    )
    assert configs["appliances"][0]["properties"] == ["Fanspeed", "Workmode"]
    assert resp is not None and resp.released is True


@pytest.mark.asyncio
async def test_watch_appliances_sse_framing():
    """Parses WHATWG SSE framing, comments, multi-line data, and checks headers."""
    token_manager = MockTokenManager(
        api_key="mock_api_key",
        access_token="valid_access_token",
        refresh_token="mock_refresh_token",
    )
    states: list[bool] = []
    sse_body = (
        ": keepalive comment\n"
        "\n"
        'data: {"applianceId": "123",\n'
        'data: "property": "Fanspeed",\n'
        'data: "value": 3}\n'
        "\n"
        "data: not-valid-json\n"
        "\n"
        'data: {"unrelated": "payload"}\n'
        "\n"
        'data:{"applianceId": "123", "property": "Workmode", "value": "Auto"}\n'
        "\n"
    )
    session = FakeClientSession()
    session.get_stub(
        LIVESTREAM_CONFIG_URL,
        payload={"url": STREAM_URL, "appliances": [{"applianceId": "123"}]},
    )
    stream_resp = session.get_stub(
        STREAM_URL,
        status=200,
        body=sse_body,
        headers={"Content-Type": "text/event-stream; charset=utf-8"},
    )
    session.get_stub(STREAM_URL, exception=BreakLoopException())

    orig_sleep = asyncio.sleep

    async def fake_sleep(delay: float) -> None:
        await orig_sleep(0)

    hub_api = ElectroluxHubAPI(session, token_manager)  # type: ignore[arg-type]
    events = []
    with patch("asyncio.sleep", side_effect=fake_sleep):
        with pytest.raises(BreakLoopException):
            async for event in hub_api.watch_appliances(on_state_change=states.append):
                events.append(event)

    assert events == [
        {"applianceId": "123", "property": "Fanspeed", "value": 3},
        {"applianceId": "123", "property": "Workmode", "value": "Auto"},
    ]
    assert states == [True]
    assert stream_resp is not None and stream_resp.released is True

    req_headers = session.requests[("GET", STREAM_URL)][0].kwargs["headers"]
    assert req_headers["Authorization"] == "Bearer valid_access_token"
    assert req_headers["Accept"] == "text/event-stream"
    assert req_headers["x-api-key"] == "mock_api_key"
    assert "Cache-Control" not in req_headers
    assert "Last-Event-Id" not in req_headers


@pytest.mark.asyncio
async def test_watch_appliances_ping_event_marks_session_healthy():
    """event:ping keepalive counts as healthy stream activity and resets backoff."""
    token_manager = MockTokenManager(
        api_key="mock_api_key",
        access_token="valid_access_token",
        refresh_token="mock_refresh_token",
    )
    sleep_calls: list[float] = []
    orig_sleep = asyncio.sleep

    async def fake_sleep(delay: float) -> None:
        sleep_calls.append(delay)
        await orig_sleep(0)

    session = FakeClientSession()
    session.get_stub(
        LIVESTREAM_CONFIG_URL,
        payload={"url": STREAM_URL, "appliances": [{"applianceId": "123"}]},
    )
    # 1st attempt: 503 (transient_backoff advances 5 -> 10)
    session.get_stub(STREAM_URL, status=503)
    # 2nd attempt: 200 with only event:ping keepalive -> resets backoff to 5
    session.get_stub(
        STREAM_URL,
        status=200,
        body="event:ping\n\n",
        headers={"Content-Type": "text/event-stream"},
    )
    # 3rd attempt: 503 -> should sleep initial 5.0 (not 10.0)
    session.get_stub(STREAM_URL, status=503)
    session.get_stub(STREAM_URL, exception=BreakLoopException())

    hub_api = ElectroluxHubAPI(session, token_manager)  # type: ignore[arg-type]
    with (
        patch("pyelectroluxgroup.api.random.uniform", return_value=1.0),
        patch("asyncio.sleep", side_effect=fake_sleep),
    ):
        with pytest.raises(BreakLoopException):
            async for _ in hub_api.watch_appliances():
                pass

    assert sleep_calls == [5.0, 5.0, 5.0]


@pytest.mark.asyncio
async def test_watch_appliances_empty_appliances_still_connects(caplog):
    """Empty appliances list in livestream config does not skip /events connection."""
    token_manager = MockTokenManager(
        api_key="mock_api_key",
        access_token="valid_access_token",
        refresh_token="mock_refresh_token",
    )
    sse_body = 'data: {"applianceId": "123", "property": "Fanspeed", "value": 1}\n\n'
    session = FakeClientSession()
    session.get_stub(
        LIVESTREAM_CONFIG_URL,
        payload={"url": STREAM_URL, "appliances": []},
    )
    session.get_stub(
        STREAM_URL,
        status=200,
        body=sse_body,
        headers={"Content-Type": "text/event-stream"},
    )
    session.get_stub(STREAM_URL, exception=BreakLoopException())

    orig_sleep = asyncio.sleep

    async def fake_sleep(delay: float) -> None:
        await orig_sleep(0)

    hub_api = ElectroluxHubAPI(session, token_manager)  # type: ignore[arg-type]
    events = []
    with (
        patch("asyncio.sleep", side_effect=fake_sleep),
        caplog.at_level(logging.DEBUG, logger="pyelectroluxgroup.api"),
    ):
        with pytest.raises(BreakLoopException):
            async for event in hub_api.watch_appliances():
                events.append(event)

    assert len(events) == 1
    assert "appliances_count=0" in caplog.text


@pytest.mark.asyncio
async def test_watch_appliances_400_backoff_dedup_and_url_invalidation(caplog):
    """400 sanitizes body, deduplicates warnings, invalidates URL, and backs off."""
    token_manager = MockTokenManager(
        api_key="mock_api_key",
        access_token="valid_access_token",
        refresh_token="mock_refresh_token",
    )
    long_body = "bad\nrequest  " + ("x" * 400)
    states: list[bool] = []
    sleep_calls: list[float] = []
    orig_sleep = asyncio.sleep

    async def fake_sleep(delay: float) -> None:
        sleep_calls.append(delay)
        await orig_sleep(0)

    session = FakeClientSession()
    for _ in range(6):
        session.get_stub(
            LIVESTREAM_CONFIG_URL,
            payload={"url": STREAM_URL, "appliances": []},
        )
    stream_resps = [
        session.get_stub(STREAM_URL, status=400, body=long_body) for _ in range(5)
    ]
    session.get_stub(STREAM_URL, exception=BreakLoopException())

    hub_api = ElectroluxHubAPI(session, token_manager)  # type: ignore[arg-type]
    with (
        patch("pyelectroluxgroup.api.random.uniform", return_value=1.0),
        patch("asyncio.sleep", side_effect=fake_sleep),
        caplog.at_level(logging.WARNING, logger="pyelectroluxgroup.api"),
    ):
        with pytest.raises(BreakLoopException):
            async for _ in hub_api.watch_appliances(on_state_change=states.append):
                pass

    assert states == [False]
    assert sleep_calls == [60.0, 300.0, 900.0, 3600.0, 3600.0]
    assert all(r is not None and r.released for r in stream_resps)
    assert len(session.requests[("GET", LIVESTREAM_CONFIG_URL)]) == 6

    warning_records = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warning_records) == 1
    msg = warning_records[0].getMessage()
    assert "appliances_count=0" in msg
    assert "bad request " in msg
    assert "x" * 301 not in msg


@pytest.mark.asyncio
async def test_watch_appliances_401_refresh_and_cooldown():
    """401 refreshes once, retries in 5s, and enforces 300s refresh cooldown."""
    token_manager = MockTokenManager(
        api_key="mock_api_key",
        access_token="token_1",
        refresh_token="refresh_1",
    )
    states: list[bool] = []
    sleep_calls: list[float] = []
    orig_sleep = asyncio.sleep
    now = 1000.0

    async def fake_sleep(delay: float) -> None:
        sleep_calls.append(delay)
        await orig_sleep(0)

    def fake_monotonic() -> float:
        return now

    session = FakeClientSession()
    session.get_stub(
        LIVESTREAM_CONFIG_URL,
        payload={"url": STREAM_URL, "appliances": [{"applianceId": "1"}]},
    )
    session.get_stub(STREAM_URL, status=401)
    session.post_stub(
        REFRESH_URL,
        payload={"accessToken": "token_2", "refreshToken": "refresh_2"},
    )
    session.get_stub(STREAM_URL, status=401)
    session.get_stub(STREAM_URL, status=403)
    session.get_stub(STREAM_URL, exception=BreakLoopException())

    hub_api = ElectroluxHubAPI(session, token_manager)  # type: ignore[arg-type]
    with (
        patch("pyelectroluxgroup.api.monotonic", side_effect=fake_monotonic),
        patch("pyelectroluxgroup.api.random.uniform", return_value=1.0),
        patch("asyncio.sleep", side_effect=fake_sleep),
    ):
        with pytest.raises(BreakLoopException):
            async for _ in hub_api.watch_appliances(on_state_change=states.append):
                pass

    assert states == [False]
    assert sleep_calls == [5.0, 60.0, 120.0]
    assert token_manager.access_token == "token_2"
    assert len(session.requests[("POST", REFRESH_URL)]) == 1
    assert STREAM_AUTH_REFRESH_COOLDOWN == 300.0


@pytest.mark.asyncio
async def test_watch_appliances_429_retry_after():
    """429 respects clamped numeric Retry-After and doubles rate_limit_backoff."""
    token_manager = MockTokenManager(
        api_key="mock_api_key",
        access_token="valid_access_token",
        refresh_token="mock_refresh_token",
    )
    sleep_calls: list[float] = []
    orig_sleep = asyncio.sleep

    async def fake_sleep(delay: float) -> None:
        sleep_calls.append(delay)
        await orig_sleep(0)

    session = FakeClientSession()
    session.get_stub(
        LIVESTREAM_CONFIG_URL,
        payload={"url": STREAM_URL, "appliances": []},
    )
    session.get_stub(STREAM_URL, status=429, headers={"Retry-After": "120"})
    session.get_stub(STREAM_URL, status=429, headers={"Retry-After": "10"})
    session.get_stub(STREAM_URL, status=429, headers={"Retry-After": "5000"})
    session.get_stub(STREAM_URL, exception=BreakLoopException())

    hub_api = ElectroluxHubAPI(session, token_manager)  # type: ignore[arg-type]
    with (
        patch("pyelectroluxgroup.api.random.uniform", return_value=1.0),
        patch("asyncio.sleep", side_effect=fake_sleep),
    ):
        with pytest.raises(BreakLoopException):
            async for _ in hub_api.watch_appliances():
                pass

    assert sleep_calls == [120.0, 120.0, 3600.0]


@pytest.mark.asyncio
async def test_watch_appliances_5xx_reuses_cached_url_and_warns_at_3(caplog):
    """5xx reuses cached livestream URL, backs off 5->10->20, warns at 3rd."""
    token_manager = MockTokenManager(
        api_key="mock_api_key",
        access_token="valid_access_token",
        refresh_token="mock_refresh_token",
    )
    states: list[bool] = []
    sleep_calls: list[float] = []
    orig_sleep = asyncio.sleep

    async def fake_sleep(delay: float) -> None:
        sleep_calls.append(delay)
        await orig_sleep(0)

    session = FakeClientSession()
    session.get_stub(
        LIVESTREAM_CONFIG_URL,
        payload={"url": STREAM_URL, "appliances": [{"applianceId": "1"}]},
    )
    session.get_stub(STREAM_URL, status=502)
    session.get_stub(STREAM_URL, status=503)
    session.get_stub(STREAM_URL, status=500)
    session.get_stub(STREAM_URL, exception=BreakLoopException())

    hub_api = ElectroluxHubAPI(session, token_manager)  # type: ignore[arg-type]
    with (
        patch("pyelectroluxgroup.api.random.uniform", return_value=1.0),
        patch("asyncio.sleep", side_effect=fake_sleep),
        caplog.at_level(logging.WARNING, logger="pyelectroluxgroup.api"),
    ):
        with pytest.raises(BreakLoopException):
            async for _ in hub_api.watch_appliances(on_state_change=states.append):
                pass

    assert states == [False]
    assert sleep_calls == [5.0, 10.0, 20.0]
    assert len(session.requests[("GET", LIVESTREAM_CONFIG_URL)]) == 1
    warning_records = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warning_records) == 1
    assert "attempt 3" in warning_records[0].getMessage()


@pytest.mark.asyncio
async def test_watch_appliances_healthy_eof_recycle():
    """Healthy EOF reconnects without on_state_change(False) unless reconnect fails."""
    token_manager = MockTokenManager(
        api_key="mock_api_key",
        access_token="valid_access_token",
        refresh_token="mock_refresh_token",
    )
    states: list[bool] = []
    sse_body = 'data: {"applianceId": "123", "property": "Fanspeed", "value": 2}\n\n'
    orig_sleep = asyncio.sleep

    async def fake_sleep(delay: float) -> None:
        await orig_sleep(0)

    session = FakeClientSession()
    session.get_stub(
        LIVESTREAM_CONFIG_URL,
        payload={"url": STREAM_URL, "appliances": [{"applianceId": "123"}]},
    )
    session.get_stub(
        STREAM_URL,
        status=200,
        body=sse_body,
        headers={"Content-Type": "text/event-stream"},
    )
    session.get_stub(STREAM_URL, status=503)
    session.get_stub(STREAM_URL, exception=BreakLoopException())

    hub_api = ElectroluxHubAPI(session, token_manager)  # type: ignore[arg-type]
    events = []
    with patch("asyncio.sleep", side_effect=fake_sleep):
        with pytest.raises(BreakLoopException):
            async for event in hub_api.watch_appliances(on_state_change=states.append):
                events.append(event)

    assert len(events) == 1
    assert states == [True, False]


@pytest.mark.asyncio
async def test_watch_appliances_cancelled_error():
    """CancelledError propagates immediately without sleeping."""
    token_manager = MockTokenManager(
        api_key="mock_api_key",
        access_token="valid_access_token",
        refresh_token="mock_refresh_token",
    )
    sleep_calls: list[float] = []

    async def fake_sleep(delay: float) -> None:
        sleep_calls.append(delay)

    session = FakeClientSession()
    session.get_stub(
        LIVESTREAM_CONFIG_URL,
        payload={"url": STREAM_URL, "appliances": []},
    )
    session.get_stub(STREAM_URL, exception=asyncio.CancelledError())

    hub_api = ElectroluxHubAPI(session, token_manager)  # type: ignore[arg-type]
    with patch("asyncio.sleep", side_effect=fake_sleep):
        with pytest.raises(asyncio.CancelledError):
            async for _ in hub_api.watch_appliances():
                pass

    assert sleep_calls == []


@pytest.mark.asyncio
async def test_watch_appliances_config_429_routed_through_backoff():
    """ClientResponseError from async_get_livestream_configurations uses backoff."""
    token_manager = MockTokenManager(
        api_key="mock_api_key",
        access_token="valid_access_token",
        refresh_token="mock_refresh_token",
    )
    states: list[bool] = []
    sleep_calls: list[float] = []
    orig_sleep = asyncio.sleep

    async def fake_sleep(delay: float) -> None:
        sleep_calls.append(delay)
        await orig_sleep(0)

    session = FakeClientSession()
    config_resp = session.get_stub(
        LIVESTREAM_CONFIG_URL,
        status=429,
        headers={"Retry-After": "90"},
    )
    session.get_stub(LIVESTREAM_CONFIG_URL, exception=BreakLoopException())

    hub_api = ElectroluxHubAPI(session, token_manager)  # type: ignore[arg-type]
    with (
        patch("pyelectroluxgroup.api.random.uniform", return_value=1.0),
        patch("asyncio.sleep", side_effect=fake_sleep),
    ):
        with pytest.raises(BreakLoopException):
            async for _ in hub_api.watch_appliances(on_state_change=states.append):
                pass

    assert states == [False]
    assert sleep_calls == [90.0]
    assert config_resp is not None and config_resp.released is True


@pytest.mark.asyncio
async def test_watch_appliances_wrong_content_type():
    """200 response with non-SSE content type notifies False and backs off."""
    token_manager = MockTokenManager(
        api_key="mock_api_key",
        access_token="valid_access_token",
        refresh_token="mock_refresh_token",
    )
    states: list[bool] = []
    sleep_calls: list[float] = []
    orig_sleep = asyncio.sleep

    async def fake_sleep(delay: float) -> None:
        sleep_calls.append(delay)
        await orig_sleep(0)

    session = FakeClientSession()
    session.get_stub(
        LIVESTREAM_CONFIG_URL,
        payload={"url": STREAM_URL, "appliances": []},
    )
    stream_resp = session.get_stub(
        STREAM_URL,
        status=200,
        body="<html>Maintenance</html>",
        headers={"Content-Type": "text/html"},
    )
    session.get_stub(STREAM_URL, exception=BreakLoopException())

    hub_api = ElectroluxHubAPI(session, token_manager)  # type: ignore[arg-type]
    with (
        patch("pyelectroluxgroup.api.random.uniform", return_value=1.0),
        patch("asyncio.sleep", side_effect=fake_sleep),
    ):
        with pytest.raises(BreakLoopException):
            async for _ in hub_api.watch_appliances(on_state_change=states.append):
                pass

    assert states == [False]
    assert sleep_calls == [5.0]
    assert stream_resp is not None and stream_resp.released is True


@pytest.mark.asyncio
async def test_watch_appliances_premature_eof_notifies_false_and_backs_off():
    """Premature 200 EOF (<60s, no events/pings) notifies False and backs off."""
    token_manager = MockTokenManager(
        api_key="mock_api_key",
        access_token="valid_access_token",
        refresh_token="mock_refresh_token",
    )
    states: list[bool] = []
    sleep_calls: list[float] = []
    orig_sleep = asyncio.sleep

    async def fake_sleep(delay: float) -> None:
        sleep_calls.append(delay)
        await orig_sleep(0)

    session = FakeClientSession()
    session.get_stub(
        LIVESTREAM_CONFIG_URL,
        payload={"url": STREAM_URL, "appliances": [{"applianceId": "1"}]},
    )
    session.get_stub(
        STREAM_URL,
        status=200,
        body="",
        headers={"Content-Type": "text/event-stream"},
    )
    session.get_stub(
        STREAM_URL,
        status=200,
        body="",
        headers={"Content-Type": "text/event-stream"},
    )
    session.get_stub(STREAM_URL, exception=BreakLoopException())

    hub_api = ElectroluxHubAPI(session, token_manager)  # type: ignore[arg-type]
    with (
        patch("pyelectroluxgroup.api.random.uniform", return_value=1.0),
        patch("asyncio.sleep", side_effect=fake_sleep),
    ):
        with pytest.raises(BreakLoopException):
            async for _ in hub_api.watch_appliances(on_state_change=states.append):
                pass

    assert states == [True, False, True, False]
    assert sleep_calls == [5.0, 10.0]


@pytest.mark.asyncio
async def test_watch_appliances_callback_exception_isolated():
    """Exceptions raised by on_state_change callback do not break watch_appliances."""
    token_manager = MockTokenManager(
        api_key="mock_api_key",
        access_token="valid_access_token",
        refresh_token="mock_refresh_token",
    )
    orig_sleep = asyncio.sleep

    async def fake_sleep(delay: float) -> None:
        await orig_sleep(0)

    def failing_callback(connected: bool) -> None:
        raise RuntimeError("callback boom")

    session = FakeClientSession()
    session.get_stub(
        LIVESTREAM_CONFIG_URL,
        payload={"url": STREAM_URL, "appliances": [{"applianceId": "1"}]},
    )
    session.get_stub(
        STREAM_URL,
        status=200,
        body='data: {"applianceId": "123", "property": "Fanspeed", "value": 4}\n\n',
        headers={"Content-Type": "text/event-stream"},
    )
    session.get_stub(STREAM_URL, exception=BreakLoopException())

    hub_api = ElectroluxHubAPI(session, token_manager)  # type: ignore[arg-type]
    events = []
    with patch("asyncio.sleep", side_effect=fake_sleep):
        with pytest.raises(BreakLoopException):
            async for event in hub_api.watch_appliances(
                on_state_change=failing_callback
            ):
                events.append(event)

    assert events == [{"applianceId": "123", "property": "Fanspeed", "value": 4}]
