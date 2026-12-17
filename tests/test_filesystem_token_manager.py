import json
import os
import stat

from pyelectroluxgroup.token_managers.filesystem import TokenManagerFileSystem


def test_init_before_load_has_safe_defaults(tmp_path):
    """Accessing properties or ensure_credentials() before load() does not raise."""
    storage_file = tmp_path / "nested" / "credentials"
    token_manager = TokenManagerFileSystem(storage_file)

    assert storage_file.parent.is_dir()
    assert token_manager.access_token == ""
    assert token_manager.refresh_token == ""
    assert token_manager.api_key is None
    assert token_manager.ensure_credentials() is False


def test_save_enforces_0600_permissions(tmp_path):
    """save() writes credentials with 0o600 permissions even if file pre-existed."""
    storage_file = tmp_path / "credentials"
    storage_file.write_text("stale")
    os.chmod(storage_file, 0o644)

    token_manager = TokenManagerFileSystem(storage_file)
    token_manager.update("access-123", "refresh-456", "key-789")

    mode = stat.S_IMODE(storage_file.stat().st_mode)
    assert mode == 0o600

    saved = json.loads(storage_file.read_text())
    assert saved == {
        "access_token": "access-123",
        "refresh_token": "refresh-456",
        "api_key": "key-789",
    }


def test_load_does_not_rewrite_disk(tmp_path, monkeypatch):
    """load() populates in-memory credentials without rewriting the file on disk."""
    storage_file = tmp_path / "credentials"
    storage_file.write_text(
        json.dumps(
            {
                "access_token": "  loaded-access  ",
                "refresh_token": " loaded-refresh ",
                "api_key": " loaded-key ",
            }
        )
    )

    token_manager = TokenManagerFileSystem(storage_file)
    save_calls = 0

    def spy_save() -> None:
        nonlocal save_calls
        save_calls += 1

    monkeypatch.setattr(token_manager, "save", spy_save)

    token_manager.load()

    assert save_calls == 0
    assert token_manager.access_token == "loaded-access"
    assert token_manager.refresh_token == "loaded-refresh"
    assert token_manager.api_key == "loaded-key"
    assert token_manager.ensure_credentials() is True
