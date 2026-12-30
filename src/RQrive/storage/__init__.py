"""Non-secret persistence: settings, account metadata, atomic JSON writes."""

from .atomic import atomic_write_json, atomic_write_text, read_json
from .metadata import MetadataStore, account_id_for_email
from .settings import DEFAULT_SETTINGS, SettingsStore

__all__ = [
    "DEFAULT_SETTINGS",
    "MetadataStore",
    "SettingsStore",
    "account_id_for_email",
    "atomic_write_json",
    "atomic_write_text",
    "read_json",
]
