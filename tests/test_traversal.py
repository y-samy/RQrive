from __future__ import annotations

import pytest

from pathlib import Path

from RQrive.downloads.models import ITEM_UNSUPPORTED
from RQrive.downloads.paths import (
    build_url_shortcut,
    normalize_part_hash,
    part_file_path,
    sanitize_filename,
    url_shortcut_filename,
    write_url_shortcut,
)
from RQrive.downloads.traversal import (
    TraversalOptions,
    build_file_plan,
    build_preview,
    resolve_folder,
)
from RQrive.drive.errors import PermanentDriveError
from RQrive.drive.models import (
    COLAB_MIME_TYPES,
    FOLDER_MIME,
    SHORTCUT_MIME,
    DriveItem,
    content_hash,
)


class FakeClient:
    def __init__(self) -> None:
        self.items: dict[str, DriveItem] = {}
        self.children: dict[str, list[str]] = {}
        self.meta_calls: list[str] = []
        self.list_calls: list[str] = []

    def add_folder(self, item_id: str, name: str, parent: str | None = None) -> DriveItem:
        item = DriveItem(id=item_id, name=name, mime_type=FOLDER_MIME, size=None)
        self.items[item_id] = item
        self.children.setdefault(item_id, [])
        if parent is not None:
            self.children.setdefault(parent, []).append(item_id)
        return item

    def add_file(
        self,
        item_id: str,
        name: str,
        *,
        parent: str | None = None,
        mime: str = "application/pdf",
        size: int | None = 10,
        md5: str = "",
    ) -> DriveItem:
        item = DriveItem(id=item_id, name=name, mime_type=mime, size=size, md5=md5)
        self.items[item_id] = item
        if parent is not None:
            self.children.setdefault(parent, []).append(item_id)
        return item

    def add_shortcut(
        self,
        item_id: str,
        name: str,
        *,
        parent: str,
        target_id: str,
        target_mime: str,
    ) -> DriveItem:
        item = DriveItem(
            id=item_id,
            name=name,
            mime_type=SHORTCUT_MIME,
            shortcut_target_id=target_id,
            shortcut_target_mime_type=target_mime,
        )
        self.items[item_id] = item
        self.children.setdefault(parent, []).append(item_id)
        return item

    def get_metadata(self, item_id: str, abort=None) -> DriveItem:
        self.meta_calls.append(item_id)
        item = self.items.get(item_id)
        if item is None:
            raise PermanentDriveError("not found", status_code=404)
        return item

    def list_folder(self, folder_id: str, abort=None) -> list[DriveItem]:
        self.list_calls.append(folder_id)
        return [self.items[child] for child in self.children.get(folder_id, [])]


def build_tree() -> FakeClient:
    client = FakeClient()
    client.add_folder("root", "Root")
    client.add_file("file_a", "a.txt", parent="root", mime="text/plain", md5="a" * 32)
    client.add_folder("sub", "Sub", parent=None)
    client.add_file("file_b", "b.txt", parent="sub", mime="text/plain", md5="a" * 32)
    client.add_file("file_remote", "remote.pdf", parent=None, mime="application/pdf", md5="c" * 32)
    client.add_file("doc_1", "Notes", parent="root", mime="application/vnd.google-apps.document", size=None)
    client.add_file(
        "colab_1", "Train.ipynb", parent="root", mime=sorted(COLAB_MIME_TYPES)[0], size=None
    )
    client.add_shortcut(
        "sc_folder", "Linked Sub", parent="root", target_id="sub", target_mime=FOLDER_MIME
    )
    client.add_shortcut(
        "sc_back", "Back to root", parent="sub", target_id="root", target_mime=FOLDER_MIME
    )
    client.add_shortcut(
        "sc_file", "Remote Link", parent="root", target_id="file_remote", target_mime="application/pdf"
    )
    return client


# --------------------------------------------------------------------- paths
def test_part_file_path_uses_filename_hash_part_and_sanitizes_hash():
    target = Path("out") / "report.pdf"
    part = part_file_path(target, "ABCD-1234ef")
    assert part.name == "report.pdf.abcd1234ef.part"
    assert part.parent == Path("out")
    assert normalize_part_hash("") == "00000000"
    assert normalize_part_hash("x" * 100).__len__() == 64
    assert part_file_path(target, "not-hex-chars").name.startswith("report.pdf.nothexch")


def test_part_file_hash_prefers_drive_md5_and_falls_back_to_metadata_digest():
    with_md5 = DriveItem(id="id1", name="a.bin", mime_type="application/octet-stream", md5="a" * 32)
    assert with_md5.file_hash == "a" * 32
    without_md5 = DriveItem(id="id1", name="a.bin", mime_type="application/octet-stream", size=10)
    other = DriveItem(id="id2", name="a.bin", mime_type="application/octet-stream", size=10)
    assert len(without_md5.file_hash) == 32
    assert without_md5.file_hash != other.file_hash
    assert without_md5.file_hash == content_hash(
        item_id="id1", name="a.bin", size=10, modified_time="", resource_key=""
    )


def test_url_shortcut_bytes_and_writer(tmp_path: Path):
    path = url_shortcut_filename(tmp_path / "Folder", "windows_url")
    assert path.name == "Folder.url"
    assert url_shortcut_filename(tmp_path / "Folder", "linux_desktop").name == "Folder.desktop"
    assert url_shortcut_filename(tmp_path / "Folder", "macos_webloc").name == "Folder.webloc"
    body = build_url_shortcut("https://drive.google.com/open?id=abc")
    assert body.decode("utf-8") == (
        "[InternetShortcut]\r\nURL=https://drive.google.com/open?id=abc\r\n"
    )
    assert "[InternetShortcut]" in build_url_shortcut("line1\r\nURL=evil").decode("utf-8")
    assert "evil" not in build_url_shortcut("").decode("utf-8").replace("URL=", "")
    write_url_shortcut(tmp_path / "nested" / "link.url", "https://example.com")
    assert (tmp_path / "nested" / "link.url").read_bytes().startswith(b"[InternetShortcut]")
    assert sanitize_filename("CON") == "_CON"


# ----------------------------------------------------------------- traversal
def test_resolve_folder_follows_shortcuts_dedupes_hashes_and_stops_recursion():
    client = build_tree()
    result = resolve_folder(
        client,
        client.items["root"],
        TraversalOptions(file_dedup_mode="shortcut", file_dedup_shortcut_kind="lnk"),
    )

    items = {item.relative_path: item for item in result.items}
    assert "a.txt" in items
    assert items["a.txt"].file_hash == "a" * 32
    # b.txt has the same MD5 as a.txt and is reached through the folder shortcut.
    # With As Shortcut file dedup and .lnk selected it becomes a local .lnk.
    assert items["Linked Sub/b.txt.lnk"].is_link is True
    assert items["Linked Sub/b.txt.lnk"].shortcut_kind == "system"
    assert items["Linked Sub/b.txt.lnk"].shortcut_format == "windows_lnk"
    assert items["Linked Sub/b.txt.lnk"].dedup_target == "a.txt"
    assert items["Linked Sub/b.txt.lnk"].link_url == ""
    # The file shortcut resolves to its target under the shortcut's name.
    assert items["Remote Link.pdf"].item_id == "file_remote"
    assert items["Remote Link.pdf"].is_link is False
    # Exportable Google Docs are planned with their export target; non-exportable
    # native files (like Colab) remain unsupported (grayed out).
    assert items["Notes.docx"].status == "pending"
    assert items["Notes.docx"].export_mime_type == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    assert "Google Doc" in items["Notes.docx"].native_label
    assert items["Train.ipynb"].status == ITEM_UNSUPPORTED
    assert "Colab" in items["Train.ipynb"].native_label
    # Shortcut cycle back to the root is detected and recorded.
    assert any("recursive shortcut" in note.lower() for note in result.notes)
    assert client.list_calls.count("root") == 1
    assert client.list_calls.count("sub") == 1
    assert result.directories == ["Linked Sub"]


def test_file_dedup_copy_downloads_every_repeated_file():
    client = build_tree()
    result = resolve_folder(client, client.items["root"], TraversalOptions())
    by_path = {item.relative_path: item for item in result.items}
    assert by_path["a.txt"].file_hash == "a" * 32
    assert by_path["Linked Sub/b.txt"].file_hash == "a" * 32
    assert by_path["Linked Sub/b.txt"].dedup_action == ""
    assert by_path["Linked Sub/b.txt"].is_link is False
    assert "Linked Sub/b.txt.lnk" not in by_path
    assert "Remote Link.pdf" in by_path


def test_drive_folder_and_file_shortcuts_handle_modes_independently():
    client = build_tree()
    # Folder shortcuts as URL, file shortcuts followed.
    result = resolve_folder(
        client,
        client.items["root"],
        TraversalOptions(
            drive_folder_shortcut_mode="as_url",
            drive_file_shortcut_mode="follow",
            url_shortcut_formats=["windows_url", "linux_desktop"],
        ),
    )
    by_path = {item.relative_path: item for item in result.items}
    assert by_path["Linked Sub.url"].link_url == "https://drive.google.com/drive/folders/sub"
    assert by_path["Linked Sub.url"].dedup_is_directory is True
    assert by_path["Linked Sub.desktop"].dedup_is_directory is True
    assert "Linked Sub" not in result.directories
    assert by_path["Remote Link.pdf"].item_id == "file_remote"
    assert "Remote Link.url" not in by_path
    assert "sub" not in client.list_calls

    # File shortcuts as URL, folder shortcuts followed.
    client = build_tree()
    result = resolve_folder(
        client,
        client.items["root"],
        TraversalOptions(
            drive_folder_shortcut_mode="follow",
            drive_file_shortcut_mode="as_url",
            url_shortcut_formats=["macos_webloc"],
        ),
    )
    by_path = {item.relative_path: item for item in result.items}
    assert "Remote Link.webloc" in by_path
    assert by_path["Remote Link.webloc"].link_url == "https://drive.google.com/open?id=file_remote"
    assert "Remote Link.pdf" not in by_path
    assert "Linked Sub/b.txt" in by_path


def test_drive_shortcut_as_url_emits_one_item_per_format():
    client = build_tree()
    result = resolve_folder(
        client,
        client.items["root"],
        TraversalOptions(
            drive_folder_shortcut_mode="as_url",
            drive_file_shortcut_mode="as_url",
            url_shortcut_formats=["macos_webloc", "windows_url", "linux_desktop"],
            file_dedup_mode="copy",
        ),
    )
    by_path = {item.relative_path: item for item in result.items}
    for ext, fmt in (
        (".url", "windows_url"),
        (".desktop", "linux_desktop"),
        (".webloc", "macos_webloc"),
    ):
        folder_link = by_path[f"Linked Sub{ext}"]
        assert folder_link.is_link is True
        assert folder_link.shortcut_kind == "drive"
        assert folder_link.shortcut_format == fmt
        assert folder_link.link_url == "https://drive.google.com/drive/folders/sub"
        file_link = by_path[f"Remote Link{ext}"]
        assert file_link.shortcut_kind == "drive"
        assert file_link.shortcut_format == fmt
        assert file_link.link_url == "https://drive.google.com/open?id=file_remote"
    # No target metadata lookups when shortcuts are materialized as URLs.
    assert "sub" not in client.meta_calls
    assert "file_remote" not in client.meta_calls
    assert "sub" not in client.list_calls


def test_resolve_folder_ignore_shortcut_modes_skips_shortcuts_entirely():
    client = build_tree()
    result = resolve_folder(
        client,
        client.items["root"],
        TraversalOptions(
            drive_folder_shortcut_mode="ignore",
            drive_file_shortcut_mode="ignore",
        ),
    )
    paths = {item.relative_path for item in result.items}
    assert "a.txt" in paths
    assert "Notes.docx" in paths
    assert "Linked Sub.url" not in paths
    assert "Remote Link.url" not in paths
    assert "Remote Link.pdf" not in paths
    assert "sub" not in client.meta_calls
    assert "sub" not in client.list_calls

    direct = build_file_plan(
        client.items["sc_file"],
        TraversalOptions(drive_file_shortcut_mode="ignore"),
    )
    assert direct.items == []
    assert any("ignored shortcut" in note.lower() for note in direct.notes)

    direct_folder = build_file_plan(
        client.items["sc_folder"],
        TraversalOptions(drive_folder_shortcut_mode="ignore"),
    )
    assert direct_folder.items == []
    assert any("ignored shortcut" in note.lower() for note in direct_folder.notes)


def test_hardlink_and_folder_dedup_planning():
    client = build_tree()
    client.add_shortcut(
        "sc_sub_again",
        "Linked Sub Again",
        parent="root",
        target_id="sub",
        target_mime=FOLDER_MIME,
    )
    result = resolve_folder(
        client,
        client.items["root"],
        TraversalOptions(
            drive_folder_shortcut_mode="follow",
            file_dedup_mode="hardlink",
            folder_dedup_mode="shortcut",
            folder_dedup_shortcut_kind="lnk",
        ),
    )
    by_path = {item.relative_path: item for item in result.items}
    repeated = by_path["Linked Sub/b.txt"]
    assert repeated.dedup_action == "hardlink"
    assert repeated.dedup_target == "a.txt"
    # The duplicate folder becomes a local .lnk shortcut instead of another tree.
    assert "Linked Sub Again.lnk" in by_path
    assert by_path["Linked Sub Again.lnk"].dedup_is_directory is True
    assert by_path["Linked Sub Again.lnk"].dedup_target == "Linked Sub"
    assert by_path["Linked Sub Again.lnk"].shortcut_format == "windows_lnk"
    assert "Linked Sub Again/b.txt" not in by_path
    assert "linked sub again" in " ".join(result.notes).lower()


def test_folder_dedup_no_recursion_skips_duplicate_folder():
    client = build_tree()
    client.add_shortcut(
        "sc_sub_again",
        "Linked Sub Again",
        parent="root",
        target_id="sub",
        target_mime=FOLDER_MIME,
    )
    result = resolve_folder(
        client,
        client.items["root"],
        TraversalOptions(
            drive_folder_shortcut_mode="follow",
            file_dedup_mode="copy",
            folder_dedup_mode="no_recursion",
        ),
    )
    paths = {item.relative_path for item in result.items}
    assert "Linked Sub/b.txt" in paths
    assert not any(path.startswith("Linked Sub Again") for path in paths)
    assert any("skipped duplicate folder" in note.lower() for note in result.notes)
    assert client.list_calls.count("sub") == 1


def test_folder_dedup_is_disabled_when_folder_shortcuts_are_not_followed():
    client = build_tree()
    client.add_shortcut(
        "sc_sub_again",
        "Linked Sub Again",
        parent="root",
        target_id="sub",
        target_mime=FOLDER_MIME,
    )
    result = resolve_folder(
        client,
        client.items["root"],
        TraversalOptions(
            drive_folder_shortcut_mode="as_url",
            folder_dedup_mode="shortcut",
            folder_dedup_shortcut_kind="lnk",
        ),
    )
    by_path = {item.relative_path: item for item in result.items}
    assert by_path["Linked Sub.url"].shortcut_kind == "drive"
    assert by_path["Linked Sub Again.url"].shortcut_kind == "drive"
    assert not any(item.dedup_action == "shortcut" for item in result.items)


def test_selection_filters_files_and_keeps_parent_directories():
    client = build_tree()
    result = resolve_folder(
        client,
        client.items["root"],
        TraversalOptions(
            drive_folder_shortcut_mode="follow",
            selected_paths={"linked sub"},
        ),
    )
    paths = [item.relative_path for item in result.items]
    assert paths == ["Linked Sub/b.txt"]
    assert result.directories == ["Linked Sub"]

    single = resolve_folder(
        client,
        client.items["root"],
        TraversalOptions(
            drive_folder_shortcut_mode="follow",
            selected_paths={"a.txt"},
        ),
    )
    assert [item.relative_path for item in single.items] == ["a.txt"]
    assert single.directories == []


def test_shortcut_root_is_resolved_when_following_shortcuts():
    client = build_tree()
    preview = build_preview(client, "sc_folder")
    assert preview["root"]["id"] == "sub"
    paths = {entry["path"] for entry in preview["entries"]}
    assert "b.txt" in paths
    assert any("recursive shortcut" in warning.lower() for warning in preview["warnings"])


def test_build_file_plan_as_url_uses_drive_folder_url_for_root_folder_shortcut():
    shortcut = DriveItem(
        id="sc_root_folder",
        name="Folder Link",
        mime_type=SHORTCUT_MIME,
        shortcut_target_id="folder_target",
        shortcut_target_mime_type=FOLDER_MIME,
    )
    plan = build_file_plan(
        shortcut,
        TraversalOptions(
            drive_folder_shortcut_mode="as_url",
            url_shortcut_formats=["windows_url", "linux_desktop"],
        ),
    )
    assert len(plan.items) == 2
    by_name = {item.name: item for item in plan.items}
    assert by_name["Folder Link.url"].link_url == (
        "https://drive.google.com/drive/folders/folder_target"
    )
    assert by_name["Folder Link.desktop"].link_url == (
        "https://drive.google.com/drive/folders/folder_target"
    )
    assert all(item.is_link is True for item in plan.items)


def test_build_file_plan_marks_direct_google_native_file_for_failure():
    client = FakeClient()
    form = client.add_file("form", "Survey", mime="application/vnd.google-apps.form", size=None)
    plan = build_file_plan(form)
    assert len(plan.items) == 1
    item = plan.items[0]
    assert item.is_google_native is True
    assert item.export_mime_type == ""
    assert item.status == "pending"
    assert item.native_label == "Google Form"

    doc = client.add_file("doc", "Doc", mime="application/vnd.google-apps.document", size=None)
    doc_plan = build_file_plan(doc)
    assert len(doc_plan.items) == 1
    doc_item = doc_plan.items[0]
    assert doc_item.is_google_native is True
    assert doc_item.name == "Doc.docx"
    assert doc_item.export_mime_type == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    assert doc_item.status == "pending"


def test_build_preview_reports_tree_flags_and_selectable_paths():
    client = build_tree()
    preview = build_preview(
        client,
        "root",
        TraversalOptions(file_dedup_mode="shortcut", file_dedup_shortcut_kind="lnk"),
    )
    assert preview["kind"] == "folder"
    assert preview["root"]["id"] == "root"
    assert preview["root"]["isFolder"] is True
    assert preview["nativeCount"] == 2
    assert preview["linkCount"] >= 1
    entries = {entry["path"]: entry for entry in preview["entries"]}
    assert entries["Notes.docx"]["isGoogleNative"] is True
    assert entries["Notes.docx"]["isSelectable"] is True
    assert "Notes.docx" in preview["selectablePaths"]
    assert entries["Train.ipynb"]["isGoogleNative"] is True
    assert entries["Train.ipynb"]["isSelectable"] is False
    assert "Train.ipynb" not in preview["selectablePaths"]
    assert "a.txt" in preview["selectablePaths"]
    assert entries["Linked Sub"]["isFolder"] is True
    assert entries["Linked Sub/b.txt.lnk"]["isLink"] is True
    assert preview["warnings"]  # cycle warning surfaced to the UI

    native_preview = build_preview(client, "doc_1")
    assert native_preview["kind"] == "file"
    assert native_preview["selectablePaths"] == ["Notes.docx"]
    assert native_preview["entries"][0]["isGoogleNative"] is True
