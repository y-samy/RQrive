"""Folder traversal, shortcut expansion, cycle detection and path preview.

Pure Python (no Qt) so it can be unit tested and reused by both the download
manager and the async folder-explorer controller.

Rules
-----
* Google Docs/Sheets/Slides/Colab and similar native files have no binary
  payload.  They are detected as *non-traditional* entries, kept in the item
  list with status ``unsupported`` so the UI can gray them out, and skipped
  during transfer instead of failing the whole folder.
* Google Drive shortcuts (``application/vnd.google-apps.shortcut``) are
  resolved through ``shortcutDetails.targetId``.  Drive Folder Shortcuts and
  Drive File Shortcuts are configured separately and can be followed,
  materialized as platform URL shortcuts, or ignored.
* Shortcut traversal tracks the ancestor chain for every folder, so a shortcut
  pointing back to an ancestor is always stopped as recursion.  Duplicate
  folders reached elsewhere are handled by the Folder deduplication setting.
* File deduplication is always active: repeated files are copied, linked as a
  relative symlink, or hardlinked to the first local copy depending on the
  configured mode.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any, Callable

from ..drive.errors import DownloadAborted, PermanentDriveError
from ..drive.models import (
    FOLDER_MIME,
    GDOCS_EXPORT_FORMATS,
    GSHEETS_EXPORT_FORMATS,
    GSLIDES_EXPORT_FORMATS,
    SHORTCUT_MIME,
    DriveItem,
    append_export_extension,
    append_mime_extension,
    drive_open_url,
    export_spec_for_mime,
)
from .models import (
    FILE_DEDUP_MODES,
    FOLDER_DEDUP_MODES,
    ITEM_CANCELED,
    ITEM_SKIPPED,
    ITEM_UNSUPPORTED,
    DownloadItem,
    format_size,
)
from .paths import (
    SHORTCUT_KINDS,
    default_url_shortcut_formats,
    effective_local_shortcut_format,
    local_shortcut_filename,
    normalize_part_hash,
    normalize_url_shortcut_formats,
    sanitize_filename,
    url_shortcut_filename,
)

AbortFn = Callable[[], bool]


@dataclass
class TraversalOptions:
    drive_folder_shortcut_mode: str = ""
    drive_file_shortcut_mode: str = ""
    url_shortcut_formats: Any = None
    file_dedup_mode: str = ""
    file_dedup_shortcut_kind: str = "symlink_fallback"
    folder_dedup_mode: str = ""
    folder_dedup_shortcut_kind: str = "symlink_fallback"
    gdocs_export_format: str = "docx"
    gsheets_export_format: str = "xlsx"
    gslides_export_format: str = "pptx"
    selected_paths: set[str] | None = None

    def normalized(self) -> "TraversalOptions":
        folder_shortcut_mode = (
            self.drive_folder_shortcut_mode
            if self.drive_folder_shortcut_mode in ("follow", "as_url", "ignore")
            else "follow"
        )
        file_shortcut_mode = (
            self.drive_file_shortcut_mode
            if self.drive_file_shortcut_mode in ("follow", "as_url", "ignore")
            else "follow"
        )

        file_mode = (
            self.file_dedup_mode if self.file_dedup_mode in FILE_DEDUP_MODES else "copy"
        )
        file_kind = (
            self.file_dedup_shortcut_kind
            if self.file_dedup_shortcut_kind in SHORTCUT_KINDS
            else "symlink_fallback"
        )

        folder_mode = (
            self.folder_dedup_mode
            if self.folder_dedup_mode in FOLDER_DEDUP_MODES
            else "no_recursion"
        )
        if folder_shortcut_mode != "follow":
            folder_mode = "no_recursion"

        folder_kind = (
            self.folder_dedup_shortcut_kind
            if self.folder_dedup_shortcut_kind in SHORTCUT_KINDS
            else "symlink_fallback"
        )
        formats = normalize_url_shortcut_formats(
            self.url_shortcut_formats
            if self.url_shortcut_formats is not None
            else default_url_shortcut_formats()
        )
        gdocs_fmt = (
            self.gdocs_export_format
            if self.gdocs_export_format in GDOCS_EXPORT_FORMATS
            else "docx"
        )
        gsheets_fmt = (
            self.gsheets_export_format
            if self.gsheets_export_format in GSHEETS_EXPORT_FORMATS
            else "xlsx"
        )
        gslides_fmt = (
            self.gslides_export_format
            if self.gslides_export_format in GSLIDES_EXPORT_FORMATS
            else "pptx"
        )
        return TraversalOptions(
            drive_folder_shortcut_mode=folder_shortcut_mode,
            drive_file_shortcut_mode=file_shortcut_mode,
            url_shortcut_formats=formats,
            file_dedup_mode=file_mode,
            file_dedup_shortcut_kind=file_kind,
            folder_dedup_mode=folder_mode,
            folder_dedup_shortcut_kind=folder_kind,
            gdocs_export_format=gdocs_fmt,
            gsheets_export_format=gsheets_fmt,
            gslides_export_format=gslides_fmt,
            selected_paths=normalize_selection(self.selected_paths),
        )


@dataclass
class TraversalResult:
    root: DriveItem
    directories: list[str] = field(default_factory=list)
    items: list[DownloadItem] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def normalize_selection(paths: Any) -> set[str] | None:
    if paths is None:
        return None
    if isinstance(paths, str):
        raw_values = [part for part in paths.replace("\\", "/").split("\n") if part.strip()]
    else:
        raw_values = []
        for value in paths:
            if isinstance(value, str) and value.strip():
                raw_values.append(value)
    cleaned = {
        str(value).replace("\\", "/").strip("/").casefold()
        for value in raw_values
        if str(value).strip()
    }
    return cleaned


def _path_selected(relative_path: str, selected: set[str]) -> bool:
    key = relative_path.replace("\\", "/").strip("/").casefold()
    if key in selected:
        return True
    for chosen in selected:
        if chosen and key.startswith(chosen + "/"):
            return True
    return False


def _parent(relative_path: str) -> str:
    path = PurePosixPath(relative_path)
    parent = str(path.parent)
    return "" if parent in (".", "") else parent


def _url_shortcut_items(
    *,
    item_id: str,
    directory: str,
    shortcut_name: str,
    url: str,
    formats: list[str],
    is_dir: bool = False,
    is_shortcut: bool = True,
) -> list[DownloadItem]:
    """Create one Drive URL shortcut file per selected platform format."""
    base_name = sanitize_filename(shortcut_name, "shortcut")
    items: list[DownloadItem] = []
    for shortcut_format in formats:
        link_filename = sanitize_filename(
            url_shortcut_filename(PurePosixPath(base_name), shortcut_format).name,
            "shortcut.url",
        )
        relative = f"{directory}/{link_filename}" if directory else link_filename
        items.append(
            DownloadItem(
                item_id=item_id,
                name=link_filename,
                relative_path=relative,
                size=0,
                size_known=True,
                mime_type=SHORTCUT_MIME,
                is_link=True,
                link_url=url,
                is_shortcut=is_shortcut,
                shortcut_kind="drive",
                shortcut_format=shortcut_format,
                dedup_is_directory=is_dir,
                shortcut_formats=[shortcut_format],
            )
        )
    return items


def _local_shortcut_item(
    *,
    item_id: str,
    directory: str,
    base_name: str,
    target_relative: str,
    shortcut_format: str,
    dedup_is_directory: bool = False,
    mime_type: str = "",
) -> DownloadItem:
    """Create a local symlink or .lnk item pointing at the first copy."""
    link_name = local_shortcut_filename(base_name, shortcut_format)
    relative = f"{directory}/{link_name}" if directory else link_name
    return DownloadItem(
        item_id=item_id,
        name=link_name,
        relative_path=relative,
        size=0,
        size_known=True,
        mime_type=mime_type or (FOLDER_MIME if dedup_is_directory else ""),
        is_link=True,
        is_shortcut=True,
        shortcut_kind="system",
        shortcut_format=shortcut_format,
        dedup_action="shortcut",
        dedup_target=target_relative,
        dedup_is_directory=dedup_is_directory,
        shortcut_formats=[shortcut_format],
    )


def _hardlink_item(
    *,
    item_id: str,
    directory: str,
    base_name: str,
    target_relative: str,
    mime_type: str = "",
    file_hash: str = "",
    size: int = 0,
    size_known: bool = True,
) -> DownloadItem:
    """Create a placeholder item that hardlinks to the first local copy."""
    relative = f"{directory}/{base_name}" if directory else base_name
    return DownloadItem(
        item_id=item_id,
        name=base_name,
        relative_path=relative,
        size=size,
        size_known=size_known,
        mime_type=mime_type,
        file_hash=file_hash,
        is_link=False,
        is_shortcut=False,
        shortcut_kind="",
        dedup_action="hardlink",
        dedup_target=target_relative,
        dedup_is_directory=False,
    )


def _shortcut_file_name(shortcut_name: str, target_name: str) -> str:
    """Keep the shortcut's display name, borrowing the target's extension."""
    safe = sanitize_filename(shortcut_name, "shortcut")
    target_suffix = PurePosixPath(sanitize_filename(target_name, "file")).suffix
    if target_suffix and "." not in safe:
        safe = f"{safe}{target_suffix}"
    return safe


def _append_file(
    items: list[DownloadItem],
    *,
    source: DriveItem,
    directory: str,
    name: str,
    options: TraversalOptions,
    seen_hashes: dict[str, str],
) -> None:
    relative = f"{directory}/{name}" if directory else name
    if source.is_google_native:
        label = source.native_label or "Non-traditional Google file"
        spec = export_spec_for_mime(
            source.mime_type,
            options.gdocs_export_format,
            options.gsheets_export_format,
            options.gslides_export_format,
        )
        if spec is not None:
            export_mime, export_ext, export_label = spec
            if not export_mime:
                items.append(
                    DownloadItem(
                        item_id=source.id,
                        name=name,
                        relative_path=relative,
                        size=0,
                        size_known=False,
                        mime_type=source.mime_type,
                        is_google_native=True,
                        native_label=label,
                        status=ITEM_SKIPPED,
                        error=f"{label} - skipped (export format set to Skip)",
                    )
                )
                return
            export_name = append_export_extension(name, export_ext)
            export_relative = f"{directory}/{export_name}" if directory else export_name
            items.append(
                DownloadItem(
                    item_id=source.id,
                    name=export_name,
                    relative_path=export_relative,
                    size=0,
                    size_known=False,
                    mime_type=source.mime_type,
                    is_google_native=True,
                    native_label=f"{label} ({export_label})",
                    export_mime_type=export_mime,
                    export_extension=export_ext,
                    status="pending",
                    error="",
                )
            )
            return
        items.append(
            DownloadItem(
                item_id=source.id,
                name=name,
                relative_path=relative,
                size=int(source.size or 0),
                size_known=source.size is not None,
                mime_type=source.mime_type,
                is_google_native=True,
                native_label=label,
                status=ITEM_UNSUPPORTED,
                error=f"{label} - non-traditional Google file (not downloadable)",
            )
        )
        return

    file_hash = source.file_hash
    part_hash = normalize_part_hash(file_hash)
    first_relative = seen_hashes.get(file_hash)
    if first_relative is not None and options.file_dedup_mode != "copy":
        if options.file_dedup_mode == "shortcut":
            shortcut_format = effective_local_shortcut_format(
                options.file_dedup_shortcut_kind
            )
            items.append(
                _local_shortcut_item(
                    item_id=source.id,
                    directory=directory,
                    base_name=name,
                    target_relative=first_relative,
                    shortcut_format=shortcut_format,
                    dedup_is_directory=False,
                    mime_type=source.mime_type,
                )
            )
        else:
            items.append(
                _hardlink_item(
                    item_id=source.id,
                    directory=directory,
                    base_name=name,
                    target_relative=first_relative,
                    mime_type=source.mime_type,
                    file_hash=part_hash,
                    size=int(source.size or 0),
                    size_known=source.size is not None,
                )
            )
        return

    if file_hash not in seen_hashes:
        seen_hashes[file_hash] = relative
    items.append(
        DownloadItem(
            item_id=source.id,
            name=name,
            relative_path=relative,
            size=int(source.size or 0),
            size_known=source.size is not None,
            mime_type=source.mime_type,
            file_hash=part_hash,
        )
    )


def _load_shortcut_target(client: Any, child: DriveItem, abort: AbortFn | None) -> DriveItem | None:
    target_id = child.shortcut_target_id
    if target_id:
        try:
            return client.get_metadata(target_id, abort=abort)
        except DownloadAborted:
            raise
        except PermanentDriveError:
            return None
    return None


def _target_is_folder(child: DriveItem, target: DriveItem) -> bool:
    return target.is_folder or child.shortcut_target_mime_type == FOLDER_MIME


def _shortcut_is_folder(child: DriveItem) -> bool:
    return child.shortcut_target_mime_type == FOLDER_MIME


def _shortcut_mode(options: TraversalOptions, is_folder: bool) -> str:
    return (
        options.drive_folder_shortcut_mode
        if is_folder
        else options.drive_file_shortcut_mode
    )


def resolve_root_shortcut(
    client: Any, root: DriveItem, options: TraversalOptions, abort: AbortFn | None = None
) -> DriveItem:
    """Resolve a root shortcut to its target when its kind is followed."""
    if not root.is_shortcut:
        return root
    opts = options.normalized()
    is_folder = _shortcut_is_folder(root)
    if _shortcut_mode(opts, is_folder) != "follow":
        return root
    target = _load_shortcut_target(client, root, abort)
    return target if target is not None else root


def resolve_folder(
    client: Any,
    root: DriveItem,
    options: TraversalOptions | None = None,
    abort: AbortFn | None = None,
) -> TraversalResult:
    """Walk ``root`` breadth-first and build the download plan."""
    opts = (options or TraversalOptions()).normalized()
    directories: list[str] = []
    items: list[DownloadItem] = []
    notes: list[str] = []
    seen_hashes: dict[str, str] = {}

    visited_folders: dict[str, str] = {root.id: ""}
    queue: deque[tuple[str, DriveItem, tuple[str, ...]]] = deque([("", root, (root.id,))])

    def handle_folder(
        folder_item: DriveItem,
        directory: str,
        safe_name: str,
        chain: tuple[str, ...],
        *,
        via_shortcut: bool,
    ) -> None:
        relative = f"{directory}/{safe_name}" if directory else safe_name
        folder_id = folder_item.id
        if folder_id in chain:
            if via_shortcut:
                notes.append(
                    f"Stopped recursive shortcut '{relative}' -> '{folder_item.name}' "
                    "(already visited on this path)."
                )
            else:
                notes.append(f"Stopped recursive folder '{relative}' (cycle detected).")
            return
        if folder_id in visited_folders:
            first_relative = visited_folders.get(folder_id) or "the root folder"
            if opts.folder_dedup_mode == "shortcut":
                shortcut_format = effective_local_shortcut_format(
                    opts.folder_dedup_shortcut_kind
                )
                items.append(
                    _local_shortcut_item(
                        item_id=folder_id,
                        directory=directory,
                        base_name=safe_name,
                        target_relative=first_relative,
                        shortcut_format=shortcut_format,
                        dedup_is_directory=True,
                        mime_type=FOLDER_MIME,
                    )
                )
                notes.append(
                    f"Replaced duplicate folder '{relative}' with a local shortcut "
                    f"to '{first_relative}'."
                )
            else:
                notes.append(
                    f"Skipped duplicate folder '{relative}' (no recursion; first copy: {first_relative})."
                )
            return
        visited_folders[folder_id] = relative
        directories.append(relative)
        queue.append((relative, folder_item, chain + (folder_id,)))

    while queue:
        directory, folder, chain = queue.popleft()
        if abort is not None and abort():
            raise DownloadAborted("aborted during folder traversal")
        children = client.list_folder(folder.id, abort=abort)
        for child in children:
            if abort is not None and abort():
                raise DownloadAborted("aborted during folder traversal")
            child_name = append_mime_extension(
                child.name,
                child.shortcut_target_mime_type if child.is_shortcut else child.mime_type,
            )
            safe_name = sanitize_filename(child_name, "unnamed")
            relative = f"{directory}/{safe_name}" if directory else safe_name

            if child.is_shortcut:
                is_folder_target = _shortcut_is_folder(child)
                mode = _shortcut_mode(opts, is_folder_target)
                if mode == "ignore":
                    continue
                target_id = child.shortcut_target_id
                target_url = drive_open_url(
                    target_id or child.id,
                    is_folder=is_folder_target,
                )
                if mode == "as_url":
                    items.extend(
                        _url_shortcut_items(
                            item_id=child.id,
                            directory=directory,
                            shortcut_name=safe_name,
                            url=target_url,
                            formats=list(opts.url_shortcut_formats),
                            is_dir=is_folder_target,
                        )
                    )
                    continue
                if not target_id:
                    items.extend(
                        _url_shortcut_items(
                            item_id=child.id,
                            directory=directory,
                            shortcut_name=safe_name,
                            url=target_url,
                            formats=list(opts.url_shortcut_formats),
                            is_dir=is_folder_target,
                        )
                    )
                    continue

                target = _load_shortcut_target(client, child, abort)
                if target is None:
                    notes.append(
                        f"Could not resolve shortcut '{relative}'; kept it as a URL shortcut."
                    )
                    items.extend(
                        _url_shortcut_items(
                            item_id=child.id,
                            directory=directory,
                            shortcut_name=safe_name,
                            url=target_url,
                            formats=list(opts.url_shortcut_formats),
                            is_dir=is_folder_target,
                        )
                    )
                    continue

                if _target_is_folder(child, target):
                    handle_folder(target, directory, safe_name, chain, via_shortcut=True)
                    continue

                file_name = _shortcut_file_name(
                    safe_name, append_mime_extension(target.name, target.mime_type)
                )
                _append_file(
                    items,
                    source=target,
                    directory=directory,
                    name=file_name,
                    options=opts,
                    seen_hashes=seen_hashes,
                )
                continue

            if child.is_folder:
                handle_folder(child, directory, safe_name, chain, via_shortcut=False)
                continue

            _append_file(
                items,
                source=child,
                directory=directory,
                name=safe_name,
                options=opts,
                seen_hashes=seen_hashes,
            )

    result = TraversalResult(root=root, directories=directories, items=items, notes=notes)
    return apply_selection(result, opts.selected_paths)


def apply_selection(
    result: TraversalResult, selected_paths: set[str] | None
) -> TraversalResult:
    """Keep the complete plan and mark files outside the chosen paths canceled."""
    if selected_paths is None:
        result.items.sort(key=lambda entry: entry.relative_path.lower())
        result.directories.sort(key=lambda entry: entry.lower())
        return result

    kept_items = result.items
    for item in kept_items:
        if not _path_selected(item.relative_path, selected_paths):
            item.status = ITEM_CANCELED
            item.downloaded = 0
    kept_items.sort(key=lambda entry: entry.relative_path.lower())
    kept_dirs = sorted(result.directories, key=lambda entry: entry.lower())
    return TraversalResult(
        root=result.root,
        directories=kept_dirs,
        items=kept_items,
        notes=list(result.notes),
    )


def build_file_plan(
    root: DriveItem,
    options: TraversalOptions | None = None,
) -> TraversalResult:
    """Plan for a single-file target (honours unsupported/native detection)."""
    opts = (options or TraversalOptions()).normalized()
    safe_name = sanitize_filename(
        append_mime_extension(root.name, root.mime_type), "download"
    )
    if root.is_shortcut:
        is_folder = _shortcut_is_folder(root)
        mode = _shortcut_mode(opts, is_folder)
        if mode == "ignore":
            return TraversalResult(
                root=root,
                items=[],
                notes=[f"Ignored shortcut '{safe_name}' (shortcut mode is set to Ignore)."],
            )
        url = drive_open_url(
            root.shortcut_target_id or root.id,
            is_folder=is_folder,
        )
        items = _url_shortcut_items(
            item_id=root.id,
            directory="",
            shortcut_name=safe_name,
            url=url,
            formats=list(opts.url_shortcut_formats),
            is_dir=is_folder,
        )
        notes = []
        if mode == "follow":
            notes.append(
                f"Could not resolve shortcut '{safe_name}'; kept it as a URL shortcut."
            )
        return apply_selection(
            TraversalResult(root=root, items=items, notes=notes),
            opts.selected_paths,
        )
    items: list[DownloadItem] = []
    _append_file(
        items,
        source=root,
        directory="",
        name=safe_name,
        options=opts,
        seen_hashes={},
    )
    if root.is_google_native and items and items[0].status == ITEM_UNSUPPORTED:
        # A directly requested non-exportable document cannot be fetched as a
        # binary; let the item downloader fail the single-file job clearly.
        items[0].status = "pending"
        items[0].error = ""
    return apply_selection(TraversalResult(root=root, items=items), opts.selected_paths)


def _entry_from_item(item: DownloadItem) -> dict[str, Any]:
    return {
        "path": item.relative_path,
        "name": item.name,
        "parentPath": _parent(item.relative_path),
        "depth": item.relative_path.count("/"),
        "isFolder": False,
        "isSelectable": (not item.is_google_native) or bool(item.export_mime_type),
        "isGoogleNative": item.is_google_native,
        "nativeLabel": item.native_label,
        "isLink": item.is_link,
        "isShortcut": item.is_shortcut,
        "mimeType": item.mime_type,
        "size": item.size,
        "sizeKnown": item.size_known,
        "sizeText": format_size(item.size) if item.size_known else "-",
        "status": item.status,
        "error": item.error,
        "itemId": item.item_id,
        "linkUrl": item.link_url,
        "shortcutKind": item.shortcut_kind,
        "shortcutFormat": item.shortcut_format,
        "dedupAction": item.dedup_action,
        "dedupIsDirectory": item.dedup_is_directory,
    }


def _entry_from_folder(directory: str) -> dict[str, Any]:
    return {
        "path": directory,
        "name": PurePosixPath(directory).name,
        "parentPath": _parent(directory),
        "depth": directory.count("/"),
        "isFolder": True,
        "isSelectable": True,
        "isGoogleNative": False,
        "nativeLabel": "",
        "isLink": False,
        "isShortcut": False,
        "mimeType": FOLDER_MIME,
        "size": 0,
        "sizeKnown": False,
        "sizeText": "",
        "status": "folder",
        "error": "",
        "itemId": "",
        "linkUrl": "",
    }


def preview_to_dict(result: TraversalResult, kind: str) -> dict[str, Any]:
    root = result.root
    entries: list[dict[str, Any]] = []
    if kind == "folder":
        for directory in result.directories:
            entries.append(_entry_from_folder(directory))
    for item in result.items:
        entries.append(_entry_from_item(item))
    entries.sort(key=lambda entry: (str(entry["path"]).lower(), 0 if entry["isFolder"] else 1))

    root_info = {
        "id": root.id,
        "name": root.name,
        "mimeType": root.mime_type,
        "isFolder": kind == "folder",
        "isGoogleNative": root.is_google_native,
        "nativeLabel": root.native_label,
        "isShortcut": root.is_shortcut,
        "size": int(root.size or 0),
        "sizeKnown": root.size is not None,
        "sizeText": format_size(root.size) if root.size is not None else "-",
    }
    selectable = [entry for entry in entries if entry["isSelectable"]]
    native_count = sum(1 for entry in entries if entry["isGoogleNative"])
    link_count = sum(1 for entry in entries if entry["isLink"])
    return {
        "root": root_info,
        "kind": kind,
        "entries": entries,
        "selectablePaths": [entry["path"] for entry in selectable if not entry["isFolder"]],
        "warnings": list(result.notes),
        "nativeCount": native_count,
        "linkCount": link_count,
        "fileCount": sum(1 for entry in entries if not entry["isFolder"]),
    }


def build_preview(
    client: Any,
    item_id: str,
    options: TraversalOptions | None = None,
    abort: AbortFn | None = None,
) -> dict[str, Any]:
    """Resolve ``item_id`` into a flat tree preview for the explorer dialog.

    Raises Drive/auth errors to the caller (the controller reports them on the
    UI thread).
    """
    opts = (options or TraversalOptions(selected_paths=None)).normalized()
    opts = TraversalOptions(
        drive_folder_shortcut_mode=opts.drive_folder_shortcut_mode,
        drive_file_shortcut_mode=opts.drive_file_shortcut_mode,
        url_shortcut_formats=opts.url_shortcut_formats,
        file_dedup_mode=opts.file_dedup_mode,
        file_dedup_shortcut_kind=opts.file_dedup_shortcut_kind,
        folder_dedup_mode=opts.folder_dedup_mode,
        folder_dedup_shortcut_kind=opts.folder_dedup_shortcut_kind,
        gdocs_export_format=opts.gdocs_export_format,
        gsheets_export_format=opts.gsheets_export_format,
        gslides_export_format=opts.gslides_export_format,
        selected_paths=None,
    )
    root = client.get_metadata(item_id, abort=abort)
    root = resolve_root_shortcut(client, root, opts, abort=abort)
    if root.is_folder:
        result = resolve_folder(client, root, opts, abort=abort)
        return preview_to_dict(result, "folder")
    result = build_file_plan(root, opts)
    preview = preview_to_dict(result, "file")
    details_loader = getattr(client, "get_inspect_details", None)
    if callable(details_loader):
        details = details_loader(root.id, abort=abort)
        preview["root"]["details"] = {
            key: details.get(key)
            for key in (
                "createdTime", "modifiedTime", "description", "webViewLink",
                "shared", "starred", "owners", "permissions",
            )
            if key in details
        }
    return preview
