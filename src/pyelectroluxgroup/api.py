import asyncio
import json
import logging
import math
import random
from collections.abc import AsyncGenerator, Callable, Mapping
from time import monotonic
from typing import Any

import aiohttp
from aiohttp import ClientSession

from pyelectroluxgroup.appliance import Appliance
from pyelectroluxgroup.auth import Auth
from pyelectroluxgroup.token_manager import TokenManager

_LOGGER = logging.getLogger(__name__)

STREAM_CONFIG_TTL = 3600.0
STREAM_HEALTHY_SESSION_SECONDS = 60.0
STREAM_AUTH_REFRESH_COOLDOWN = 300.0
STREAM_INITIAL_BACKOFF = 5.0
STREAM_MAX_BACKOFF = 300.0
STREAM_RATE_LIMIT_MIN_BACKOFF = 60.0
STREAM_RATE_LIMIT_MAX_BACKOFF = 1800.0
STREAM_CLIENT_ERROR_BACKOFF_STEPS = (60.0, 300.0, 900.0, 3600.0)
STREAM_ERROR_BODY_MAX_CHARS = 300
STREAM_CLIENT_ERROR_STATUSES = frozenset({400, 404, 405, 406, 410, 422})
STREAM_URL_INVALIDATING_STATUSES = frozenset({400, 404, 410})


def _apply_jitter(delay: float) -> float:
    """Apply ±20% jitter to a backoff delay."""
    return delay * random.uniform(0.8, 1.2)


def _sanitize_error_body(
    text: str, max_chars: int = STREAM_ERROR_BODY_MAX_CHARS
) -> str:
    """Collapse whitespace and truncate an error response snippet."""
    collapsed = " ".join(text.split())
    if len(collapsed) <= max_chars:
        return collapsed
    return collapsed[: max_chars - 3] + "..."


async def _read_error_snippet(response: aiohttp.ClientResponse) -> str:
    """Read and sanitize a bounded snippet from an error response."""
    try:
        raw = await response.content.read(4096)
        text = raw.decode("utf-8", errors="replace")
    except (aiohttp.ClientError, UnicodeDecodeError):
        return ""
    return _sanitize_error_body(text)


def _parse_retry_after(headers: Mapping[str, str] | None) -> float | None:
    """Parse numeric Retry-After header clamped to [60, 3600] seconds."""
    if not headers:
        return None
    raw = headers.get("Retry-After")
    if raw is None:
        raw = headers.get("retry-after")
    if raw is None:
        return None
    try:
        seconds = float(raw.strip())
    except ValueError:
        return None
    if not math.isfinite(seconds):
        return None
    return max(STREAM_RATE_LIMIT_MIN_BACKOFF, min(seconds, 3600.0))


class ElectroluxHubAPI:
    """Class to communicate with the Electrolux Group API."""

    def __init__(self, session: ClientSession, token_manager: TokenManager) -> None:
        """Initialize the API and store the auth so we can make requests."""
        self.token_manager = token_manager
        if not self.token_manager.ensure_credentials():
            raise ValueError("Token manager is missing credentials")

        self._token_refresh_lock = asyncio.Lock()
        self.auth = Auth(
            session,
            "https://api.developer.electrolux.one/api/v1",
            token_manager.api_key,
            self.async_get_access_token,
        )

    async def async_get_access_token(self, *, rejected_token: str | None = None) -> str:
        """Return a valid access token, refreshing if expired or rejected."""
        async with self._token_refresh_lock:
            force_refresh = (
                rejected_token is not None
                and rejected_token == self.token_manager.access_token
            )
            if not force_refresh and self.token_manager.is_token_valid():
                return self.token_manager.access_token

            try:
                _LOGGER.debug("Refreshing access token")
                response = await self.auth.request(
                    "post",
                    "token/refresh",
                    json={"refreshToken": self.token_manager.refresh_token},
                    skip_auth_headers=True,
                )
                try:
                    response.raise_for_status()
                    data = await response.json()
                finally:
                    response.release()
            except Exception as e:
                raise ValueError(f"Failed to get access token: {e}") from e

            self.token_manager.update(data["accessToken"], data["refreshToken"])

            return self.token_manager.access_token

    async def async_get_appliances(self) -> list[Appliance]:
        """Return the appliances."""
        resp = await self.auth.request("get", "appliances")
        try:
            resp.raise_for_status()
            appliances_data = await resp.json()
        finally:
            resp.release()
        return [
            Appliance(appliance_data, self.auth) for appliance_data in appliances_data
        ]

    async def async_get_appliance(self, appliance_id: str) -> Appliance:
        """Return the appliance."""
        resp = await self.auth.request("get", f"appliances/{appliance_id}/info")
        try:
            resp.raise_for_status()
            appliance_data = await resp.json()
        finally:
            resp.release()
        return Appliance(appliance_data, self.auth)

    async def async_get_livestream_configurations(self) -> dict[str, Any]:
        """Return the livestream configurations."""
        resp = await self.auth.request("get", "configurations/livestream")
        try:
            resp.raise_for_status()
            data: dict[str, Any] = await resp.json()
            return data
        finally:
            resp.release()

    async def watch_appliances(
        self, *, on_state_change: Callable[[bool], None] | None = None
    ) -> AsyncGenerator[dict[str, Any], None]:
        """Listen to the live stream for changes."""
        cached_url: str | None = None
        cached_url_at: float = float("-inf")
        cached_appliances_count: int | None = None
        last_connected: bool | None = None
        last_error_key: tuple[Any, ...] | None = None
        next_auth_refresh_at: float = float("-inf")

        transient_backoff = STREAM_INITIAL_BACKOFF
        rate_limit_backoff = STREAM_RATE_LIMIT_MIN_BACKOFF
        auth_backoff = STREAM_RATE_LIMIT_MIN_BACKOFF
        client_error_idx = 0
        consecutive_transient_errors = 0

        def _notify_state(connected: bool) -> None:
            nonlocal last_connected
            if on_state_change is not None and last_connected is not connected:
                last_connected = connected
                try:
                    on_state_change(connected)
                except Exception:
                    _LOGGER.exception("Live stream state callback failed")

        def _reset_backoffs() -> None:
            nonlocal transient_backoff, rate_limit_backoff, auth_backoff
            nonlocal client_error_idx, consecutive_transient_errors
            transient_backoff = STREAM_INITIAL_BACKOFF
            rate_limit_backoff = STREAM_RATE_LIMIT_MIN_BACKOFF
            auth_backoff = STREAM_RATE_LIMIT_MIN_BACKOFF
            client_error_idx = 0
            consecutive_transient_errors = 0

        def _log_dedup_warning(
            error_key: tuple[Any, ...], message: str, *args: Any
        ) -> None:
            nonlocal last_error_key
            if error_key != last_error_key:
                last_error_key = error_key
                _LOGGER.warning(message, *args)
            else:
                _LOGGER.debug(message, *args)

        def _handle_transient_failure(desc: str) -> float:
            nonlocal transient_backoff, consecutive_transient_errors
            _notify_state(False)
            consecutive_transient_errors += 1
            if consecutive_transient_errors == 3:
                _LOGGER.warning(
                    "Live stream transient error (attempt %d): %s",
                    consecutive_transient_errors,
                    desc,
                )
            else:
                _LOGGER.debug(
                    "Live stream transient error (attempt %d): %s",
                    consecutive_transient_errors,
                    desc,
                )
            delay = transient_backoff
            transient_backoff = min(transient_backoff * 2, STREAM_MAX_BACKOFF)
            return delay

        async def _handle_http_status_error(
            status: int,
            headers: Mapping[str, str] | None,
            snippet: str,
            rejected_token: str | None,
            desc: str,
        ) -> float:
            nonlocal cached_url, cached_url_at, next_auth_refresh_at
            nonlocal rate_limit_backoff, auth_backoff, client_error_idx

            if status in (401, 403):
                _notify_state(False)
                now = monotonic()
                if now >= next_auth_refresh_at:
                    next_auth_refresh_at = now + STREAM_AUTH_REFRESH_COOLDOWN
                    try:
                        await self.async_get_access_token(rejected_token=rejected_token)
                        return STREAM_INITIAL_BACKOFF
                    except asyncio.CancelledError:
                        raise
                    except Exception as refresh_err:
                        if type(refresh_err).__name__ == "BreakLoopException":
                            raise refresh_err
                        _log_dedup_warning(
                            ("auth_refresh_failed", status, str(refresh_err)),
                            "Live stream auth error (%s) and token refresh failed: %s",
                            status,
                            refresh_err,
                        )
                else:
                    _log_dedup_warning(
                        ("auth_cooldown", status),
                        "Live stream auth error (%s) during refresh cooldown",
                        status,
                    )
                delay = auth_backoff
                auth_backoff = min(auth_backoff * 2, STREAM_RATE_LIMIT_MAX_BACKOFF)
                return delay

            if status == 429:
                _notify_state(False)
                retry_after = _parse_retry_after(headers)
                _log_dedup_warning(
                    ("rate_limit", 429, retry_after),
                    "Live stream rate limited (429, Retry-After=%s): %s",
                    retry_after,
                    snippet or desc,
                )
                delay = max(retry_after or 0.0, rate_limit_backoff)
                rate_limit_backoff = min(
                    rate_limit_backoff * 2, STREAM_RATE_LIMIT_MAX_BACKOFF
                )
                return delay

            if status in STREAM_CLIENT_ERROR_STATUSES:
                if status in STREAM_URL_INVALIDATING_STATUSES:
                    cached_url = None
                    cached_url_at = 0.0
                _log_dedup_warning(
                    (status, snippet),
                    "Live stream client error %s (appliances_count=%s): %s",
                    status,
                    cached_appliances_count,
                    snippet or desc,
                )
                _notify_state(False)
                delay = STREAM_CLIENT_ERROR_BACKOFF_STEPS[client_error_idx]
                if client_error_idx < len(STREAM_CLIENT_ERROR_BACKOFF_STEPS) - 1:
                    client_error_idx += 1
                return delay

            return _handle_transient_failure(desc)

        while True:
            sleep_delay: float | None = None
            session_started_at: float | None = None
            session_healthy_reset_done = False

            try:
                now = monotonic()
                if cached_url is None or (now - cached_url_at) >= STREAM_CONFIG_TTL:
                    stream_data = await self.async_get_livestream_configurations()
                    raw_url = stream_data.get("url")
                    if not isinstance(raw_url, str) or not raw_url.strip():
                        raise ValueError("Livestream configuration missing valid 'url'")
                    cached_url = raw_url.strip()
                    cached_url_at = monotonic()
                    appliances = stream_data.get("appliances")
                    cached_appliances_count = (
                        len(appliances) if isinstance(appliances, list) else None
                    )
                    _LOGGER.debug(
                        "Fetched livestream configuration (appliances_count=%s)",
                        cached_appliances_count,
                    )

                access_token = await self.async_get_access_token()
                headers: dict[str, str] = {
                    "Authorization": f"Bearer {access_token}",
                    "Accept": "text/event-stream",
                }
                if self.token_manager.api_key:
                    headers["x-api-key"] = self.token_manager.api_key

                timeout = aiohttp.ClientTimeout(
                    total=None, sock_connect=10, sock_read=120
                )

                wrong_content_type: str | None = None
                wrong_content_snippet = ""
                error_status: int | None = None
                error_headers: Mapping[str, str] | None = None
                error_snippet = ""

                async with self.auth.session.get(
                    cached_url,
                    headers=headers,
                    timeout=timeout,
                ) as response:
                    if response.status == 200:
                        content_type = (response.content_type or "").lower()
                        if content_type != "text/event-stream":
                            wrong_content_type = response.content_type
                            wrong_content_snippet = await _read_error_snippet(response)
                        else:
                            _notify_state(True)
                            last_error_key = None
                            session_started_at = monotonic()
                            data_lines: list[str] = []
                            event_name: str | None = None

                            while True:
                                raw_line = await response.content.readline()
                                if not raw_line:
                                    break
                                line = raw_line.decode(
                                    "utf-8", errors="replace"
                                ).rstrip("\r\n")
                                if line == "":
                                    if (
                                        event_name == "ping"
                                        and not session_healthy_reset_done
                                    ):
                                        _reset_backoffs()
                                        session_healthy_reset_done = True
                                    event_name = None
                                    if data_lines:
                                        payload_str = "\n".join(data_lines)
                                        data_lines.clear()
                                        try:
                                            data = json.loads(payload_str)
                                        except json.JSONDecodeError:
                                            _LOGGER.warning(
                                                "Failed to decode stream event: %s",
                                                payload_str,
                                            )
                                            continue

                                        if not session_healthy_reset_done:
                                            _reset_backoffs()
                                            session_healthy_reset_done = True

                                        if (
                                            isinstance(data, dict)
                                            and "applianceId" in data
                                            and "property" in data
                                            and "value" in data
                                        ):
                                            yield data
                                    continue

                                if line.startswith(":"):
                                    continue

                                if ":" in line:
                                    field, _, value = line.partition(":")
                                    if value.startswith(" "):
                                        value = value[1:]
                                else:
                                    field = line
                                    value = ""

                                if field == "event":
                                    event_name = value
                                elif field == "data":
                                    data_lines.append(value)

                            if (
                                not session_healthy_reset_done
                                and (monotonic() - session_started_at)
                                >= STREAM_HEALTHY_SESSION_SECONDS
                            ):
                                _reset_backoffs()
                                session_healthy_reset_done = True

                            if session_healthy_reset_done:
                                _LOGGER.debug(
                                    "Live stream closed cleanly, reconnecting..."
                                )
                                sleep_delay = STREAM_INITIAL_BACKOFF
                            else:
                                _LOGGER.debug(
                                    "Live stream closed prematurely before receiving events"
                                )
                                _notify_state(False)
                                sleep_delay = transient_backoff
                                transient_backoff = min(
                                    transient_backoff * 2, STREAM_MAX_BACKOFF
                                )
                    else:
                        error_status = response.status
                        error_headers = response.headers
                        error_snippet = await _read_error_snippet(response)

                if wrong_content_type is not None:
                    _notify_state(False)
                    _log_dedup_warning(
                        (
                            "wrong_content_type",
                            wrong_content_type,
                            wrong_content_snippet,
                        ),
                        "Live stream unexpected content type '%s': %s",
                        wrong_content_type,
                        wrong_content_snippet,
                    )
                    sleep_delay = transient_backoff
                    transient_backoff = min(transient_backoff * 2, STREAM_MAX_BACKOFF)
                elif error_status is not None:
                    desc = (
                        f"HTTP {error_status}: {error_snippet}"
                        if error_snippet
                        else f"HTTP {error_status}"
                    )
                    sleep_delay = await _handle_http_status_error(
                        error_status,
                        error_headers,
                        error_snippet,
                        access_token,
                        desc,
                    )
            except asyncio.CancelledError:
                _LOGGER.debug("Live stream task cancelled, exiting loop.")
                raise
            except aiohttp.ClientResponseError as e:
                if (
                    session_started_at is not None
                    and not session_healthy_reset_done
                    and (monotonic() - session_started_at)
                    >= STREAM_HEALTHY_SESSION_SECONDS
                ):
                    _reset_backoffs()
                snippet = _sanitize_error_body(e.message or "")
                sleep_delay = await _handle_http_status_error(
                    e.status,
                    e.headers,
                    snippet,
                    self.token_manager.access_token,
                    str(e),
                )
            except (
                aiohttp.ClientError,
                ConnectionError,
                asyncio.TimeoutError,
                ValueError,
            ) as e:
                if (
                    session_started_at is not None
                    and not session_healthy_reset_done
                    and (monotonic() - session_started_at)
                    >= STREAM_HEALTHY_SESSION_SECONDS
                ):
                    _reset_backoffs()
                sleep_delay = _handle_transient_failure(str(e))
            except Exception as e:
                if type(e).__name__ == "BreakLoopException":
                    raise e
                if (
                    session_started_at is not None
                    and not session_healthy_reset_done
                    and (monotonic() - session_started_at)
                    >= STREAM_HEALTHY_SESSION_SECONDS
                ):
                    _reset_backoffs()
                _LOGGER.error("Live stream unexpected error: %s", e)
                _notify_state(False)
                sleep_delay = transient_backoff
                transient_backoff = min(transient_backoff * 2, STREAM_MAX_BACKOFF)

            if sleep_delay is not None:
                jittered = _apply_jitter(sleep_delay)
                _LOGGER.debug(
                    "Reconnecting to live stream in %.2f seconds...", jittered
                )
                await asyncio.sleep(jittered)
