import logging
from collections.abc import Callable
from typing import Any

from aiohttp import ClientResponse, ClientSession, ClientTimeout

_LOGGER = logging.getLogger(__name__)

DEFAULT_REQUEST_TIMEOUT = ClientTimeout(total=30)


class Auth:
    """Class to make authenticated requests."""

    def __init__(
        self,
        session: ClientSession,
        host: str,
        api_key: str | None,
        async_get_access_token: Callable[..., Any],
    ) -> None:
        """Initialize the auth."""
        self.session = session
        self.host = host
        self.api_key = api_key
        self.async_get_access_token = async_get_access_token

    async def get_headers(self) -> dict[str, str]:
        """Get the authentication headers."""
        headers: dict[str, str] = {}
        if self.api_key:
            headers["x-api-key"] = self.api_key

        try:
            access_token = await self.async_get_access_token()
            headers["authorization"] = f"Bearer {access_token}"
        except Exception as e:
            _LOGGER.error(f"Failed to get access token: {e}")
            raise

        return headers

    async def request(self, method: str, path: str, **kwargs: Any) -> ClientResponse:
        """Make a request."""
        json = kwargs.get("json", None)
        headers = kwargs.get("headers")
        timeout = kwargs.get("timeout", DEFAULT_REQUEST_TIMEOUT)

        if headers is None:
            headers = {}
        else:
            headers = dict(headers)

        if not kwargs.get("skip_auth_headers", None):
            auth_headers = await self.get_headers()
            headers.update(auth_headers)

        return await self.session.request(
            method,
            f"{self.host}/{path}",
            headers=headers,
            json=json,
            timeout=timeout,
        )
