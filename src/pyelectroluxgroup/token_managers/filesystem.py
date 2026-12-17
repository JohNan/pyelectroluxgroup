import json
import os
from pathlib import Path

from pyelectroluxgroup.token_manager import TokenManager


class TokenManagerFileSystem(TokenManager):
    """Token manager class, with filesystem based persistent storage."""

    def __init__(self, storage_file: Path | None = None) -> None:
        """Initialize the token manager."""
        self._api_key: str | None = None
        self._refresh_token: str = ""
        self._access_token: str = ""

        if storage_file is not None:
            self._storage_file = storage_file
        else:
            self._storage_file = (
                Path.home() / ".cache" / "pyelectroluxgroup" / "credentials"
            )

        # Make sure that the parent directory exists
        self._storage_file.parent.mkdir(parents=True, exist_ok=True)

    def update(
        self, access_token: str, refresh_token: str, api_key: str | None = None
    ) -> None:
        """Update the tokens."""
        super().update(access_token, refresh_token, api_key)
        self.save()

    def save(self) -> None:
        """Save the tokens to filesystem."""
        fd = os.open(self._storage_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(
                {
                    "access_token": self.access_token,
                    "refresh_token": self.refresh_token,
                    "api_key": self.api_key,
                },
                f,
            )
        os.chmod(self._storage_file, 0o600)

    def load(self) -> None:
        """Load the tokens from filesystem."""
        with open(self._storage_file) as f:
            credentials = json.load(f)
            super().update(
                credentials.get("access_token", ""),
                credentials.get("refresh_token", ""),
                credentials.get("api_key"),
            )
