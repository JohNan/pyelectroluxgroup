from unittest.mock import AsyncMock, MagicMock

import pytest

from pyelectroluxgroup.auth import DEFAULT_REQUEST_TIMEOUT, Auth
from tests.conftest import FakeClientSession


@pytest.mark.asyncio
async def test_auth_request_with_auth_headers():
    mock_get_access_token = AsyncMock(return_value="mock_access_token")
    session = FakeClientSession()
    url = "https://api.developer.electrolux.one/api/v1/test-endpoint"
    session.get_stub(url, status=200, payload={"key": "value"})

    auth = Auth(
        session=session,  # type: ignore[arg-type]
        host="https://api.developer.electrolux.one/api/v1",
        api_key="mock_api_key",
        async_get_access_token=mock_get_access_token,
    )

    response = await auth.request("get", "test-endpoint")

    assert response.status == 200
    assert await response.json() == {"key": "value"}
    mock_get_access_token.assert_called_once()

    request_entry = session.requests[("GET", url)]
    request_headers = request_entry[0].kwargs["headers"]
    assert request_headers["authorization"] == "Bearer mock_access_token"
    assert request_headers["x-api-key"] == "mock_api_key"
    assert request_entry[0].kwargs["timeout"] == DEFAULT_REQUEST_TIMEOUT


@pytest.mark.asyncio
async def test_auth_request_without_auth_headers():
    mock_get_access_token = MagicMock()
    session = FakeClientSession()
    url = "https://api.developer.electrolux.one/api/v1/test-endpoint"
    session.get_stub(url, status=200, payload={"key": "value"})

    auth = Auth(
        session=session,  # type: ignore[arg-type]
        host="https://api.developer.electrolux.one/api/v1",
        api_key="mock_api_key",
        async_get_access_token=mock_get_access_token,
    )

    response = await auth.request("get", "test-endpoint", skip_auth_headers=True)

    assert response.status == 200
    assert await response.json() == {"key": "value"}
    mock_get_access_token.assert_not_called()

    request_headers = session.requests[("GET", url)][0].kwargs["headers"]
    assert "authorization" not in request_headers
    assert "x-api-key" not in request_headers


@pytest.mark.asyncio
async def test_auth_request_with_custom_headers():
    mock_get_access_token = AsyncMock(return_value="mock_access_token")
    session = FakeClientSession()
    url = "https://api.developer.electrolux.one/api/v1/test-endpoint"
    session.get_stub(url, status=200, payload={"key": "value"})

    auth = Auth(
        session=session,  # type: ignore[arg-type]
        host="https://api.developer.electrolux.one/api/v1",
        api_key="mock_api_key",
        async_get_access_token=mock_get_access_token,
    )

    response = await auth.request(
        "get", "test-endpoint", headers={"custom-header": "custom_value"}
    )

    assert response.status == 200
    assert await response.json() == {"key": "value"}
    mock_get_access_token.assert_called_once()

    request_headers = session.requests[("GET", url)][0].kwargs["headers"]
    assert request_headers["custom-header"] == "custom_value"
    assert request_headers["authorization"] == "Bearer mock_access_token"
    assert request_headers["x-api-key"] == "mock_api_key"
