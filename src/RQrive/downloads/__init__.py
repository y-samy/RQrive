"""Download engine: models, path helpers and the concurrent queue manager."""

from .manager import DownloadManager, ManagerOptions
from .models import (
    ACTIVE_STATUSES,
    COLLISION_POLICY_LABELS,
    FINISHED_STATUSES,
    JobStatus,
    DownloadItem,
    DownloadJob,
    format_eta,
    format_size,
    format_speed,
    initials_from_name,
)
from .paths import (
    resolve_collision,
    safe_join,
    sanitize_filename,
    sanitize_relative_path,
    unique_path,
)

__all__ = [
    "ACTIVE_STATUSES",
    "COLLISION_POLICY_LABELS",
    "DownloadItem",
    "DownloadJob",
    "DownloadManager",
    "FINISHED_STATUSES",
    "JobStatus",
    "ManagerOptions",
    "format_eta",
    "format_size",
    "format_speed",
    "initials_from_name",
    "resolve_collision",
    "safe_join",
    "sanitize_filename",
    "sanitize_relative_path",
    "unique_path",
]
