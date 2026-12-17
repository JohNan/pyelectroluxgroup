# API Usage Guide

This documentation provides an overview of how to interact with the Electrolux Group API using the `pyelectroluxgroup` client, including standard polling methods and the live stream API (Server-Sent Events) for real-time updates.

## Initializing the Client

`TokenManager` is an abstract base class. Subclass it to provide token persistence (or use the built-in `TokenManagerFileSystem`), then create an authenticated `ElectroluxHubAPI` instance:

```python
import aiohttp
from pyelectroluxgroup import ElectroluxHubAPI, TokenManager


class MyTokenManager(TokenManager):
    """Concrete TokenManager storing tokens in memory."""

    def __init__(self, access_token: str, refresh_token: str, api_key: str) -> None:
        super().__init__(access_token, refresh_token, api_key)

    def update(
        self, access_token: str, refresh_token: str, api_key: str | None = None
    ) -> None:
        super().update(access_token, refresh_token, api_key)
        # Persist updated tokens here if needed


token_manager = MyTokenManager(
    access_token="<your_access_token>",
    refresh_token="<your_refresh_token>",
    api_key="<your_api_key>",
)


async def main() -> None:
    async with aiohttp.ClientSession() as session:
        api = ElectroluxHubAPI(session, token_manager)
        # Use the api instance here
```

## Standard API (Polling)

The standard API allows you to fetch lists of appliances and query their state directly. Note that polling too frequently is discouraged; you should use the Live Stream API for real-time state changes instead.

### Listing Appliances

```python
appliances = await api.async_get_appliances()
for appliance in appliances:
    print(f"Appliance ID: {appliance.id}, Name: {appliance.name}")
```

### Getting Appliance State and Sending Commands

```python
# Fetch basic info and state
appliance = await api.async_get_appliance("<appliance_id>")
await appliance.async_update()

print(f"Current State: {appliance.state}")

# Send a command to the appliance
command = {"Workmode": "Auto"}
await appliance.send_command(command)
```

## Live Stream API (Server-Sent Events)

The Live Stream API is the recommended way to get real-time state changes from your appliances. Instead of polling, you establish a long-lived connection that yields changes as they happen.

You can also fetch the livestream configurations to see what properties are supported and will be livestreamed for each appliance:

```python
livestream_configs = await api.async_get_livestream_configurations()
print(f"Livestream URL: {livestream_configs['url']}")
for appliance in livestream_configs.get("appliances", []):
    print(
        f"Appliance {appliance['applianceId']} supports properties: "
        f"{appliance['properties']}"
    )
```

The `watch_appliances` method opens a direct `aiohttp` Server-Sent Events (SSE) stream and handles reconnection automatically.

### Using the Live Stream and Connection State Callback

You can pass an optional `on_state_change` callback to `watch_appliances` to be notified when the live stream transitions between connected (`True`) and disconnected (`False`):

```python
import asyncio


def handle_state_change(connected: bool) -> None:
    print(f"Live stream connected: {connected}")


async def listen_for_changes(api: ElectroluxHubAPI) -> None:
    print("Connecting to live stream...")

    async for event in api.watch_appliances(on_state_change=handle_state_change):
        # Event looks like: {"applianceId": "123", "property": "Fanspeed", "value": 3}
        appliance_id = event.get("applianceId")
        property_name = event.get("property")
        value = event.get("value")

        print(f"[{appliance_id}] {property_name} changed to {value}")


async def main() -> None:
    async with aiohttp.ClientSession() as session:
        api = ElectroluxHubAPI(session, token_manager)
        listener_task = asyncio.create_task(listen_for_changes(api))
        await listener_task
```

### Reconnection and Status-Aware Backoff

`watch_appliances()` caches the livestream configuration URL for up to 1 hour and applies status-aware backoff with ±20% jitter:

- **Healthy EOF recycle**: Clean server-side stream closures after receiving events or staying connected for at least 60 seconds reconnect without triggering `on_state_change(False)` unless the reconnect attempt itself fails.
- **401 / 403 Unauthorized**: Triggers a token refresh (subject to a 300-second cooldown) and retries after 5 seconds; repeated auth failures or cooldown hits back off from 60 seconds up to 1800 seconds.
- **429 Rate Limited**: Respects numeric `Retry-After` headers (clamped to 60–3600 seconds) and backs off from 60 seconds up to 1800 seconds.
- **4xx Client Errors (`400`, `404`, `405`, `406`, `410`, `422`)**: Invalidates cached livestream URLs on `400`/`404`/`410`, logs deduplicated warnings, and steps backoff through `60s -> 300s -> 900s -> 3600s`.
- **5xx / Network / Timeout**: Reuses the cached livestream URL and backs off exponentially from 5 seconds up to 300 seconds.
- **`asyncio.CancelledError`**: Propagates immediately without sleeping.
