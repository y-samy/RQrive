from __future__ import annotations

import json
from pathlib import Path

from RQrive.auth.models import METADATA_FIELDS, AccountRecord, AccountStatus
from RQrive.storage.atomic import atomic_write_json, read_json
from RQrive.storage.metadata import MetadataStore, account_id_for_email
from RQrive.storage.settings import (
    DEFAULT_SETTINGS,
    SettingsStore,
    default_settings,
    validate_settings,
)


def test_account_id_is_deterministic_and_case_insensitive():
    first = account_id_for_email("User@Example.com")
    second = account_id_for_email("user@example.com")
    assert first == second
    assert first.startswith("acct_")
    assert len(first) == len("acct_") + 16


def test_atomic_json_roundtrip(tmp_path: Path):
    path = tmp_path / "nested" / "data.json"
    atomic_write_json(path, {"value": 1, "text": "héllo"})
    assert read_json(path) == {"value": 1, "text": "héllo"}
    # Overwriting is atomic and leaves no temp files behind.
    atomic_write_json(path, {"value": 2})
    assert read_json(path) == {"value": 2}
    assert [p.name for p in path.parent.iterdir()] == ["data.json"]


def test_validate_settings_defaults_and_clamping():
    defaults = default_settings()
    assert validate_settings("garbage") == defaults
    assert validate_settings({}) == defaults

    validated = validate_settings(
        {
            "download_dir": "  ~/DownloadTest  ",
            "concurrency": 99,
            "collision_policy": "explode",
            "theme_id": "  ",
            "theme_mode": "sepia",
            "density": "tiny",
        }
    )
    assert validated["download_dir"].endswith("DownloadTest")
    assert validated["concurrency"] == 8
    assert validated["collision_policy"] == "rename"
    assert validated["theme_id"] == defaults["theme_id"]
    assert validated["theme_mode"] == "system"
    assert validated["density"] == "comfortable"

    assert validate_settings({"concurrency": -3})["concurrency"] == 1
    assert validate_settings({"concurrency": True})["concurrency"] == 3
    assert validate_settings({"concurrency": "5"})["concurrency"] == 5
    assert validate_settings({"collision_policy": "skip"})["collision_policy"] == "skip"
    assert validate_settings({"theme_mode": "dark"})["theme_mode"] == "dark"
    assert validate_settings({"density": "compact"})["density"] == "compact"
    assert validate_settings({"download_dir": 42})["download_dir"] == DEFAULT_SETTINGS["download_dir"]
    # Separate Drive shortcut modes, URL shortcut formats and always-on file
    # deduplication with conditional folder deduplication.
    from RQrive.downloads.paths import default_url_shortcut_formats

    platform_format = default_url_shortcut_formats()
    assert defaults["drive_folder_shortcut_mode"] == "follow"
    assert defaults["drive_file_shortcut_mode"] == "follow"
    assert defaults["url_shortcut_formats"] == platform_format
    assert defaults["file_dedup_mode"] == "copy"
    assert defaults["file_dedup_shortcut_kind"] == "symlink_fallback"
    assert defaults["folder_dedup_mode"] == "no_recursion"
    assert defaults["folder_dedup_shortcut_kind"] == "symlink_fallback"
    assert "shortcut_mode" not in defaults
    assert "follow_shortcuts" not in defaults
    assert "system_shortcut_formats" not in defaults
    assert "file_dedup_fallback" not in defaults
    assert "folder_dedup_fallback" not in defaults

    assert validate_settings({"drive_folder_shortcut_mode": "as_url"})[
        "drive_folder_shortcut_mode"
    ] == "as_url"
    assert validate_settings({"drive_file_shortcut_mode": "ignore"})[
        "drive_file_shortcut_mode"
    ] == "ignore"
    assert validate_settings({"drive_file_shortcut_mode": "keep_url"})[
        "drive_file_shortcut_mode"
    ] == "follow"
    assert validate_settings({"file_dedup_mode": "hardlink"})["file_dedup_mode"] == "hardlink"
    assert validate_settings({"file_dedup_mode": "shortcut"})["file_dedup_mode"] == "shortcut"
    assert validate_settings({"file_dedup_mode": "bogus"})["file_dedup_mode"] == "copy"
    assert validate_settings({"file_dedup_shortcut_kind": "lnk"})[
        "file_dedup_shortcut_kind"
    ] == "lnk"
    assert validate_settings({"file_dedup_shortcut_kind": "bogus"})[
        "file_dedup_shortcut_kind"
    ] == "symlink_fallback"
    assert validate_settings({"folder_dedup_mode": "shortcut"})[
        "folder_dedup_mode"
    ] == "shortcut"
    assert validate_settings({"folder_dedup_mode": "hardlink"})[
        "folder_dedup_mode"
    ] == "no_recursion"
    assert validate_settings({"folder_dedup_mode": "bogus"})[
        "folder_dedup_mode"
    ] == "no_recursion"
    assert validate_settings({"folder_dedup_shortcut_kind": "lnk"})[
        "folder_dedup_shortcut_kind"
    ] == "lnk"
    assert validate_settings({"folder_dedup_shortcut_kind": "bogus"})[
        "folder_dedup_shortcut_kind"
    ] == "symlink_fallback"
    assert validate_settings({"url_shortcut_formats": ["macos_webloc", "windows_url"]})[
        "url_shortcut_formats"
    ] == ["windows_url", "macos_webloc"]
    assert validate_settings({"url_shortcut_formats": []})[
        "url_shortcut_formats"
    ] == platform_format
    assert validate_settings({"url_shortcut_formats": ["bogus"]})[
        "url_shortcut_formats"
    ] == platform_format

    # Legacy settings migrate to the new schema.
    legacy_keep = validate_settings({"shortcut_mode": "keep_url"})
    assert legacy_keep["drive_folder_shortcut_mode"] == "as_url"
    assert legacy_keep["drive_file_shortcut_mode"] == "as_url"
    assert "shortcut_mode" not in legacy_keep
    legacy_ignore = validate_settings({"shortcut_mode": "ignore"})
    assert legacy_ignore["drive_folder_shortcut_mode"] == "ignore"
    assert legacy_ignore["drive_file_shortcut_mode"] == "ignore"
    legacy_follow = validate_settings({"follow_shortcuts": False})
    assert legacy_follow["drive_folder_shortcut_mode"] == "as_url"
    assert legacy_follow["drive_file_shortcut_mode"] == "as_url"
    assert validate_settings({"follow_shortcuts": True})[
        "drive_file_shortcut_mode"
    ] == "follow"
    assert validate_settings({"follow_shortcuts": "no"})[
        "drive_file_shortcut_mode"
    ] == "follow"
    assert validate_settings({"system_shortcut_formats": ["macos_webloc", "windows_url"]})[
        "url_shortcut_formats"
    ] == ["windows_url", "macos_webloc"]
    assert validate_settings({"dedup_level": "none"})["file_dedup_mode"] == "copy"
    assert validate_settings({"dedup_level": "common"})["file_dedup_mode"] == "copy"
    assert validate_settings({"dedup_level": "repeated"})["file_dedup_mode"] == "shortcut"
    assert validate_settings({"dedup_level": "bogus"})["file_dedup_mode"] == "copy"
    assert validate_settings({"file_dedup_mode": "off"})["file_dedup_mode"] == "copy"
    assert validate_settings({"folder_dedup_mode": "off"})[
        "folder_dedup_mode"
    ] == "no_recursion"
    assert validate_settings({"folder_dedup_mode": "hardlink"})[
        "folder_dedup_mode"
    ] == "no_recursion"
    # New explicit values win over legacy keys.
    mixed = validate_settings(
        {
            "drive_folder_shortcut_mode": "ignore",
            "shortcut_mode": "as_url",
            "url_shortcut_formats": ["linux_desktop"],
            "system_shortcut_formats": ["windows_url"],
        }
    )
    assert mixed["drive_folder_shortcut_mode"] == "ignore"
    assert mixed["drive_file_shortcut_mode"] == "as_url"
    assert mixed["url_shortcut_formats"] == ["linux_desktop"]

    assert defaults["split_downloads_page"] is False
    assert validate_settings({"split_downloads_page": True})["split_downloads_page"] is True
    assert validate_settings({"split_downloads_page": "yes"})["split_downloads_page"] is False
    geometry = {"x": 10, "y": 20, "width": 1280, "height": 800}
    assert validate_settings({"window_geometry": geometry})["window_geometry"] == geometry
    assert validate_settings({"window_geometry": {"x": 0, "width": 0}})["window_geometry"] == ""
    assert validate_settings({"window_geometry": "bad"})["window_geometry"] == "bad"

    # Exit confirmation settings must survive validation round-trips so the
    # Settings page checkbox and the exit dialog can change them.
    assert defaults["confirm_exit_running_downloads"] is True
    assert defaults["exit_running_download_action"] == "pause"
    assert validate_settings(
        {"confirm_exit_running_downloads": False}
    )["confirm_exit_running_downloads"] is False
    assert validate_settings(
        {"confirm_exit_running_downloads": "no"}
    )["confirm_exit_running_downloads"] is True
    assert validate_settings(
        {"exit_running_download_action": "cancel"}
    )["exit_running_download_action"] == "cancel"
    assert validate_settings(
        {"exit_running_download_action": "bogus"}
    )["exit_running_download_action"] == "pause"


def test_settings_store_persists_between_instances(tmp_path: Path):
    path = tmp_path / "settings.json"
    store = SettingsStore(path)
    assert store.snapshot() == default_settings()
    assert store.set("concurrency", 6) == 6
    store.set("download_dir", tmp_path / "downloads")
    store.set("theme_id", "nord")
    store.update({"theme_mode": "dark", "density": "compact", "collision_policy": "overwrite"})
    assert path.exists()

    reloaded = SettingsStore(path)
    assert reloaded.get("concurrency") == 6
    assert reloaded.get("download_dir") == str((tmp_path / "downloads").resolve())
    assert reloaded.get("theme_id") == "nord"
    assert reloaded.get("theme_mode") == "dark"
    assert reloaded.get("density") == "compact"
    assert reloaded.get("collision_policy") == "overwrite"

    # Invalid file contents fall back to defaults instead of crashing.
    path.write_text("{ broken json", encoding="utf-8")
    assert SettingsStore(path).snapshot() == default_settings()


def test_metadata_store_roundtrip_is_metadata_only(tmp_path: Path):
    path = tmp_path / "accounts.json"
    store = MetadataStore(path)
    assert store.load() == ([], None)

    first = AccountRecord(
        id=account_id_for_email("alice@example.com"),
        email="alice@example.com",
        display_name="Alice Example",
        avatar_url="https://example.com/a.png",
        android_id="0123456789abcdef",
        token_status=AccountStatus.REFRESHING.value,
        token_expires_at=1234.5,
        last_refreshed_at=1200.0,
        created_at=1000.0,
        updated_at=1100.0,
    )
    second = AccountRecord(
        id=account_id_for_email("bob@example.com"),
        email="bob@example.com",
        android_id="fedcba9876543210",
        created_at=2000.0,
    )
    store.save([first, second], second.id)

    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["version"] == 1
    assert raw["default_account_id"] == second.id
    assert len(raw["accounts"]) == 2
    for entry in raw["accounts"]:
        assert set(entry.keys()) == set(METADATA_FIELDS)
    # Transient "refreshing" is never persisted.
    assert raw["accounts"][0]["token_status"] == "ready"

    accounts, default_id = MetadataStore(path).load()
    assert default_id == second.id
    assert [a.email for a in accounts] == ["alice@example.com", "bob@example.com"]
    assert accounts[0].display_name == "Alice Example"
    assert accounts[0].android_id == "0123456789abcdef"
    assert accounts[1].token_status == "ready"


def test_metadata_store_filters_bad_entries_and_repairs_default(tmp_path: Path):
    path = tmp_path / "accounts.json"
    atomic_write_json(
        path,
        {
            "version": 99,
            "default_account_id": "acct_missing",
            "accounts": [
                "nope",
                {"id": "acct_1"},
                {"id": "acct_2", "email": "valid@example.com", "token_status": "bogus", "extra": "secret"},
                {"id": "acct_3", "email": "VALID@example.com"},
                {"id": "acct_4", "email": "second@example.com", "token_status": "needs_reauth"},
            ],
        },
    )
    accounts, default_id = MetadataStore(path).load()
    assert [a.id for a in accounts] == ["acct_2", "acct_4"]
    assert default_id == "acct_2"
    assert accounts[0].token_status == "ready"
    assert accounts[1].token_status == "needs_reauth"

    path.write_text("not json", encoding="utf-8")
    assert MetadataStore(path).load() == ([], None)
