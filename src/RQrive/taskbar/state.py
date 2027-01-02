"""Platform-neutral taskbar state and state resolution helpers.

This module is intentionally free of Qt and Windows-only imports so the CLI
can use it without pulling in any desktop dependencies.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum
from typing import Any, Iterable


class TaskbarStatus(str, Enum):
    """Visual kind of taskbar progress indicator."""

    IDLE = "idle"
    NORMAL = "normal"
    INDETERMINATE = "indeterminate"
    PAUSED = "paused"
    ERROR = "error"


@dataclass(frozen=True)
class TaskbarState:
    """Desired taskbar presentation for the current application state."""

    status: TaskbarStatus = TaskbarStatus.IDLE
    progress: float | None = None
    count: int = 0
    count_visible: bool = False
    alert: bool = False
    description: str = ""


def clamp_progress(value: Any) -> float | None:
    """Return a finite progress fraction clamped to 0..1, else ``None``."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return max(0.0, min(1.0, number))


def _snapshot_progress(snapshot: dict[str, Any]) -> float | None:
    raw = snapshot.get("progress")
    if raw is None:
        total = snapshot.get("totalBytes")
        downloaded = snapshot.get("downloadedBytes")
        try:
            total_value = float(total)
            downloaded_value = float(downloaded)
        except (TypeError, ValueError):
            return None
        if total_value > 0:
            return clamp_progress(downloaded_value / total_value)
        return None
    try:
        number = float(raw)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or number < 0:
        return None
    return max(0.0, min(1.0, number))


def _snapshot_weight(snapshot: dict[str, Any]) -> float:
    try:
        total = float(snapshot.get("totalBytes") or 0)
    except (TypeError, ValueError):
        total = 0.0
    if total > 0:
        return total
    try:
        pages = float(snapshot.get("pagesTotal") or 0)
    except (TypeError, ValueError):
        pages = 0.0
    if pages > 0:
        return pages
    return 1.0


def _aggregate_progress(snapshots: Iterable[dict[str, Any]]) -> float | None:
    weighted_sum = 0.0
    total_weight = 0.0
    for snapshot in snapshots:
        progress = _snapshot_progress(snapshot)
        if progress is None:
            return None
        weight = _snapshot_weight(snapshot)
        weighted_sum += progress * weight
        total_weight += weight
    if total_weight <= 0:
        return None
    return max(0.0, min(1.0, weighted_sum / total_weight))


def resolve_gui_state(
    snapshots: Iterable[dict[str, Any]],
    *,
    failed_since_viewed: bool = False,
    completed_count: int | None = None,
) -> TaskbarState:
    """Resolve the aggregate GUI taskbar state.

    Priority: intermediate loading (resolving or queued), active download
    progress, paused, unseen failure alert, then idle. The badge counter shows
    the number of successful download jobs known to the GUI.
    """
    jobs = list(snapshots or [])
    downloading: list[dict[str, Any]] = []
    intermediate: list[dict[str, Any]] = []
    paused: list[dict[str, Any]] = []
    counted_completed = 0

    for snapshot in jobs:
        if not isinstance(snapshot, dict):
            continue
        status = str(snapshot.get("status", "")).strip().lower()
        if status == "downloading":
            downloading.append(snapshot)
        elif status in ("resolving", "queued"):
            intermediate.append(snapshot)
        elif status == "paused":
            paused.append(snapshot)
        elif status == "completed":
            counted_completed += 1

    if completed_count is None:
        successful = counted_completed
    else:
        try:
            successful = max(0, int(completed_count))
        except (TypeError, ValueError):
            successful = counted_completed
    count_visible = successful > 0

    def _plural(n: int, word: str) -> str:
        return f"{n} {word}" if n == 1 else f"{n} {word}s"

    if intermediate:
        if downloading:
            progress = _aggregate_progress(downloading)
            desc = (
                f"Downloading {_plural(len(downloading), 'job')} "
                f"({len(intermediate)} queued)"
            )
            if progress is not None:
                return TaskbarState(
                    status=TaskbarStatus.NORMAL,
                    progress=progress,
                    count=successful,
                    count_visible=count_visible,
                    alert=False,
                    description=desc,
                )
            return TaskbarState(
                status=TaskbarStatus.INDETERMINATE,
                progress=None,
                count=successful,
                count_visible=count_visible,
                alert=False,
                description=desc,
            )
        return TaskbarState(
            status=TaskbarStatus.INDETERMINATE,
            progress=None,
            count=successful,
            count_visible=count_visible,
            alert=False,
            description=f"Preparing {_plural(len(intermediate), 'download')}...",
        )
    if downloading:
        progress = _aggregate_progress(downloading)
        desc = f"Downloading {_plural(len(downloading), 'job')}"
        if paused:
            desc += f" ({len(paused)} paused)"
        if progress is None:
            return TaskbarState(
                status=TaskbarStatus.INDETERMINATE,
                progress=None,
                count=successful,
                count_visible=count_visible,
                alert=False,
                description=desc,
            )
        return TaskbarState(
            status=TaskbarStatus.NORMAL,
            progress=progress,
            count=successful,
            count_visible=count_visible,
            alert=False,
            description=desc,
        )
    if paused:
        return TaskbarState(
            status=TaskbarStatus.PAUSED,
            progress=_aggregate_progress(paused),
            count=successful,
            count_visible=count_visible,
            alert=False,
            description=f"{_plural(len(paused), 'download')} paused",
        )
    if failed_since_viewed:
        return TaskbarState(
            status=TaskbarStatus.ERROR,
            progress=None,
            count=successful,
            count_visible=count_visible,
            alert=True,
            description="Download failed",
        )
    return TaskbarState(
        status=TaskbarStatus.IDLE,
        progress=None,
        count=successful,
        count_visible=count_visible,
        alert=False,
    )


def resolve_cli_state(snapshot: dict[str, Any] | None) -> TaskbarState:
    """Resolve the taskbar state for a single CLI download snapshot."""
    if not isinstance(snapshot, dict):
        return TaskbarState()
    status = str(snapshot.get("status", "")).strip().lower()
    progress = _snapshot_progress(snapshot)
    if status in ("queued", "resolving"):
        return TaskbarState(status=TaskbarStatus.INDETERMINATE)
    if status == "downloading":
        if progress is None:
            return TaskbarState(status=TaskbarStatus.INDETERMINATE)
        return TaskbarState(status=TaskbarStatus.NORMAL, progress=progress)
    if status == "paused":
        return TaskbarState(status=TaskbarStatus.PAUSED, progress=progress)
    if status == "failed":
        return TaskbarState(status=TaskbarStatus.ERROR, alert=True)
    return TaskbarState()
