from __future__ import annotations

import pytest

from RQrive.drive.errors import InvalidDriveInput
from RQrive.drive.urls import parse_drive_input

FILE_ID = "1AbCdEfGhIjK_lMnOpQ"
FOLDER_ID = "1FolderId_Abcdef"


@pytest.mark.parametrize(
    "text, expected_id, expected_hint",
    [
        (FILE_ID, FILE_ID, None),
        (f"https://drive.google.com/file/d/{FILE_ID}/view?usp=sharing", FILE_ID, "file"),
        (f"https://drive.google.com/drive/folders/{FOLDER_ID}?usp=drive_link", FOLDER_ID, "folder"),
        (f"https://drive.google.com/drive/u/0/folders/{FOLDER_ID}", FOLDER_ID, "folder"),
        (f"https://drive.google.com/drive/mobile/folders/{FOLDER_ID}", FOLDER_ID, "folder"),
        (f"https://docs.google.com/document/d/{FILE_ID}/edit", FILE_ID, None),
        (f"https://docs.google.com/spreadsheets/d/{FILE_ID}/edit#gid=0", FILE_ID, None),
        (f"https://drive.google.com/open?id={FILE_ID}", FILE_ID, None),
        (f"https://drive.google.com/uc?export=download&id={FILE_ID}", FILE_ID, None),
        (
            f"https://drive.usercontent.google.com/download?id={FILE_ID}&export=download",
            FILE_ID,
            None,
        ),
        (f"drive.google.com/file/d/{FILE_ID}/view", FILE_ID, "file"),
        (f"  {FILE_ID}  ", FILE_ID, None),
    ],
)
def test_parse_valid_inputs(text, expected_id, expected_hint):
    target = parse_drive_input(text)
    assert target.id == expected_id
    assert target.kind_hint == expected_hint


@pytest.mark.parametrize(
    "text",
    [
        "",
        "   ",
        "short",
        "not a link at all",
        "https://example.com/file/d/1AbCdEfGhIjK_lMnOpQ/view",
        "https://drive.google.com/",
        "https://drive.google.com/file/d/abc/view",
        "https://evil-drive.google.com/file/d/1AbCdEfGhIjK_lMnOpQ/view",
        "https://drive.google.com/open?foo=bar",
    ],
)
def test_parse_invalid_inputs(text):
    with pytest.raises(InvalidDriveInput):
        parse_drive_input(text)
