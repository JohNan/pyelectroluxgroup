# pyelectroluxgroup

Python client for the Electrolux Group API.

## Installation

Install the library with `pip` or `uv`:

```bash
pip install pyelectroluxgroup
# Or with CLI dependencies:
pip install "pyelectroluxgroup[cli]"
```

For local development with `uv`:

```bash
uv sync --extra cli
```

## Documentation

See the [API Usage Guide](docs/api_usage.md) for information on how to interact with the API, fetch appliances, and consume the Server-Sent Events (SSE) live stream.

## CLI Usage

```bash
usage: cli.py [-h] {login,list,interactive_maps,memory_maps,command} ...

positional arguments:
  {login,list,interactive_maps,memory_maps,command}

options:
  -h, --help            show this help message and exit
```

### Authentication

Before using the CLI, obtain your access token, refresh token, and API key from the [Electrolux Developer Dashboard](https://developer.electrolux.one/dashboard).

Store credentials locally (`~/.cache/pyelectroluxgroup/credentials` with `0600` permissions) using `login`:

```bash
uv run python src/cli.py login -k "$API_KEY" -t "$ACCESS_TOKEN" -r "$REFRESH_TOKEN"
```

### Listing Devices

List all appliances along with their info and current reported state:

```bash
uv run python src/cli.py list
```

### Listing Maps

Fetch interactive maps (Pure i8 / i9 RVCs) or memory maps (700 series RVCs) for a specific appliance:

```bash
uv run python src/cli.py interactive_maps -d "$APPLIANCE_ID"
uv run python src/cli.py memory_maps -d "$APPLIANCE_ID"
```

### Sending Commands

Commands must be valid JSON. Use `list` to inspect appliance IDs and supported capabilities.

For example, to control an air purifier:

```bash
uv run python src/cli.py command -d "$APPLIANCE_ID" -c '{"Workmode": "Manual"}'
uv run python src/cli.py command -d "$APPLIANCE_ID" -c '{"Fanspeed": 3}'
uv run python src/cli.py command -d "$APPLIANCE_ID" -c '{"Workmode": "Auto"}'
```

## Disclaimer

This client is not officially supported by Electrolux Group. It is a community project, and it is not guaranteed to be up-to-date with the latest changes in the API.
