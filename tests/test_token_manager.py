from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import jwt

from pyelectroluxgroup.token_manager import TokenManager


class ConcreteTokenManager(TokenManager):
    """Concrete implementation of TokenManager for testing."""

    def __init__(self, access_token: str, refresh_token: str, api_key: str) -> None:
        super().__init__(access_token, refresh_token, api_key)

    def update(
        self, access_token: str, refresh_token: str, api_key: str | None = None
    ) -> None:
        super().update(access_token, refresh_token, api_key)


def test_is_token_valid_when_expired():
    """Test that a token with less than 10 minutes to expiry is invalid."""
    token_manager = ConcreteTokenManager("access_token", "refresh_token", "api_key")

    mock_now_utc = datetime(2024, 3, 31, 1, 55, 0, tzinfo=timezone.utc)
    mock_exp_utc = mock_now_utc + timedelta(minutes=5)
    exp_timestamp = mock_exp_utc.timestamp()

    with patch("pyelectroluxgroup.token_manager.datetime") as mock_datetime:
        mock_datetime.now.return_value = mock_now_utc
        mock_datetime.fromtimestamp.side_effect = datetime.fromtimestamp

        with patch("pyelectroluxgroup.token_manager.jwt.decode") as mock_jwt_decode:
            mock_jwt_decode.return_value = {"exp": exp_timestamp}
            assert token_manager.is_token_valid() is False


def test_is_token_valid_when_valid():
    """Test that a token with more than 10 minutes to expiry is valid."""
    token_manager = ConcreteTokenManager("access_token", "refresh_token", "api_key")

    mock_now_utc = datetime(2024, 3, 31, 1, 55, 0, tzinfo=timezone.utc)
    mock_exp_utc = mock_now_utc + timedelta(minutes=15)
    exp_timestamp = mock_exp_utc.timestamp()

    with patch("pyelectroluxgroup.token_manager.datetime") as mock_datetime:
        mock_datetime.now.return_value = mock_now_utc
        mock_datetime.fromtimestamp.side_effect = datetime.fromtimestamp

        with patch("pyelectroluxgroup.token_manager.jwt.decode") as mock_jwt_decode:
            mock_jwt_decode.return_value = {"exp": exp_timestamp}
            assert token_manager.is_token_valid() is True


def test_is_token_valid_handles_expired_signature():
    """Test that if jwt.decode raises ExpiredSignatureError, token is invalid."""
    token_manager = ConcreteTokenManager("access_token", "refresh_token", "api_key")

    with patch(
        "pyelectroluxgroup.token_manager.jwt.decode",
        side_effect=jwt.ExpiredSignatureError,
    ):
        assert token_manager.is_token_valid() is False


def test_is_token_valid_handles_invalid_jwt():
    """Test that malformed/corrupt JWT returns False without raising."""
    token_manager = ConcreteTokenManager("not-a-valid-jwt", "refresh_token", "api_key")
    assert token_manager.is_token_valid() is False


def test_is_token_valid_handles_missing_exp():
    """Test that a JWT payload missing 'exp' returns False."""
    token_without_exp = jwt.encode(
        {"sub": "user123"}, "test-secret-key-at-least-32-bytes", algorithm="HS256"
    )
    token_manager = ConcreteTokenManager(token_without_exp, "refresh_token", "api_key")
    assert token_manager.is_token_valid() is False


def test_is_token_valid_handles_invalid_exp_type():
    """Test that non-numeric 'exp' claim returns False."""
    token_manager = ConcreteTokenManager("access_token", "refresh_token", "api_key")

    with patch(
        "pyelectroluxgroup.token_manager.jwt.decode",
        return_value={"exp": "not-a-timestamp"},
    ):
        assert token_manager.is_token_valid() is False


def test_update_strips_whitespace():
    """Test that update() defensively strips leading/trailing whitespace."""
    token_manager = ConcreteTokenManager(
        "  access_token \n", "\trefresh_token  ", "  api_key  "
    )
    assert token_manager.access_token == "access_token"
    assert token_manager.refresh_token == "refresh_token"
    assert token_manager.api_key == "api_key"

    token_manager.update(" new_access ", " new_refresh ", None)
    assert token_manager.access_token == "new_access"
    assert token_manager.refresh_token == "new_refresh"
    assert token_manager.api_key == "api_key"

    token_manager.update("access3", "refresh3", "  new_key\r\n")
    assert token_manager.api_key == "new_key"
