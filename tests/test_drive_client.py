from __future__ import annotations

import requests
import pytest

from RQrive.auth.errors import ReauthRequiredError
from RQrive.drive.client import (
    V2_DOWNLOAD_URL,
    V2_FILE_URL,
    V3_FILES_URL,
    V3_FILE_URL,
    DriveClient,
    parse_retry_after,
)
from RQrive.drive.errors import (
    DownloadAborted,
    PermanentDriveError,
    RateLimitError,
    TransientDriveError,
)


class FakeAuth:
    def __init__(self):
        self.tokens = ["token-1", "token-2", "token-3"]
        self.calls: list[tuple[str, bool]] = []
        self.invalidated: list[str] = []
        self.reauth_calls: list[tuple[str, str]] = []
        self.index = 0

    def require_reauth(self, account_id: str, message: str = "") -> None:
        self.reauth_calls.append((account_id, message))

    def get_access_token(self, account_id: str, force_refresh: bool = False) -> str:
        self.calls.append((account_id, force_refresh))
        token = self.tokens[min(self.index, len(self.tokens) - 1)]
        if force_refresh:
            self.index += 1
            token = self.tokens[min(self.index, len(self.tokens) - 1)]
        return token

    def invalidate_access_token(self, account_id: str) -> None:
        self.invalidated.append(account_id)


class FakeResponse:
    def __init__(self, status_code=200, json_data=None, headers=None, body=b""):
        self.status_code = status_code
        self._json = json_data if json_data is not None else {}
        self.headers = headers or {}
        self._body = body
        self.closed = False
        self.request = None

    def json(self):
        return self._json

    def iter_content(self, chunk_size=1024):
        for index in range(0, len(self._body), chunk_size):
            yield self._body[index : index + chunk_size]

    def close(self):
        self.closed = True


class ScriptedSession:
    def __init__(self, responses):
        self._responses = list(responses)
        self.requests: list[dict] = []
        self.headers = {}
        self.closed = False

    def request(self, method, url, **kwargs):
        self.requests.append({"method": method, "url": url, **kwargs})
        if not self._responses:
            raise AssertionError(f"Unexpected request {method} {url}")
        item = self._responses.pop(0)
        if isinstance(item, BaseException):
            raise item
        if callable(item):
            return item(method, url, kwargs)
        return item

    def close(self):
        self.closed = True


def make_client(responses, **kwargs):
    auth = kwargs.pop("auth", None) or FakeAuth()
    session = kwargs.pop("session", None) or ScriptedSession(responses)
    sleeps: list[float] = []
    now = [0.0]

    def fake_sleep(seconds):
        sleeps.append(seconds)
        now[0] += seconds

    client = DriveClient(
        auth,
        "acct_1",
        session=session,
        sleep=fake_sleep,
        clock=lambda: now[0],
        timeout=(5.0, 5.0),
        **kwargs,
    )
    return client, auth, session, sleeps


def test_get_metadata_uses_v2internal_endpoint():
    response = FakeResponse(
        200,
        {
            "id": "file_1234567890",
            "title": "Report.pdf",
            "mimeType": "application/pdf",
            "fileSize": "12345",
            "md5Checksum": "abc",
            "modifiedDate": "2024-01-01T00:00:00Z",
            "resourceKey": "rk",
        },
    )
    client, auth, session, _ = make_client([response])
    item = client.get_metadata("file_1234567890")
    assert item.id == "file_1234567890"
    assert item.name == "Report.pdf"
    assert item.size == 12345
    assert item.md5 == "abc"
    assert item.is_folder is False
    assert item.is_google_native is False
    request = session.requests[0]
    assert request["url"] == V2_FILE_URL.format(item_id="file_1234567890")
    assert request["params"]["supportsAllDrives"] == "true"
    assert request["headers"]["Authorization"] == "Bearer token-1"
    assert request["timeout"] == (5.0, 5.0)
    assert auth.calls == [("acct_1", False)]
    assert response.closed


def test_get_metadata_falls_back_to_v3_on_404_and_parses_drive_item():
    not_found = FakeResponse(404, {"error": {"message": "File not found", "errors": [{"reason": "notFound"}]}})
    v3_ok = FakeResponse(
        200,
        {
            "id": "folder_1234567890",
            "name": "My Folder",
            "mimeType": "application/vnd.google-apps.folder",
            "modifiedTime": "2024-02-02T00:00:00Z",
        },
    )
    client, _auth, session, _ = make_client([not_found, v3_ok])
    item = client.get_metadata("folder_1234567890")
    assert item.name == "My Folder"
    assert item.is_folder is True
    assert item.size is None
    assert session.requests[1]["url"] == V3_FILE_URL.format(item_id="folder_1234567890")
    assert session.requests[1]["params"]["fields"].startswith("id,name,mimeType")


def test_get_metadata_parses_shortcut_details_from_v3_and_requests_fields():
    not_found = FakeResponse(404, {"error": {"message": "File not found"}})
    v3_shortcut = FakeResponse(
        200,
        {
            "id": "shortcut_1",
            "name": "Linked folder",
            "mimeType": "application/vnd.google-apps.shortcut",
            "shortcutDetails": {
                "targetId": "folder_target",
                "targetMimeType": "application/vnd.google-apps.folder",
            },
        },
    )
    client, _auth, session, _ = make_client([not_found, v3_shortcut])
    item = client.get_metadata("shortcut_1")
    assert item.is_shortcut is True
    assert item.shortcut_target_id == "folder_target"
    assert item.shortcut_target_mime_type == "application/vnd.google-apps.folder"
    assert "shortcutDetails(targetId,targetMimeType)" in session.requests[1]["params"]["fields"]
    assert session.requests[1]["url"] == V3_FILE_URL.format(item_id="shortcut_1")


def test_get_metadata_falls_back_to_v3_when_v2_shortcut_has_no_details():
    v2_shortcut = FakeResponse(
        200,
        {
            "id": "shortcut_2",
            "title": "Link",
            "mimeType": "application/vnd.google-apps.shortcut",
        },
    )
    v3_shortcut = FakeResponse(
        200,
        {
            "id": "shortcut_2",
            "name": "Link",
            "mimeType": "application/vnd.google-apps.shortcut",
            "shortcutDetails": {"targetId": "file_target", "targetMimeType": "text/plain"},
        },
    )
    client, _auth, session, _ = make_client([v2_shortcut, v3_shortcut])
    item = client.get_metadata("shortcut_2")
    assert item.shortcut_target_id == "file_target"
    assert len(session.requests) == 2
    assert session.requests[1]["url"] == V3_FILE_URL.format(item_id="shortcut_2")


def test_list_folder_requests_shortcut_details_and_parses_them():
    page = FakeResponse(
        200,
        {
            "files": [
                {
                    "id": "sc_1",
                    "name": "Shortcut",
                    "mimeType": "application/vnd.google-apps.shortcut",
                    "shortcutDetails": {"targetId": "target_9", "targetMimeType": "application/pdf"},
                }
            ]
        },
    )
    client, _auth, session, _ = make_client([page])
    items = client.list_folder("folder_1")
    assert items[0].shortcut_target_id == "target_9"
    assert "shortcutDetails(targetId,targetMimeType)" in session.requests[0]["params"]["fields"]


def test_get_metadata_auth_and_permission_errors_are_not_swallowed():
    client, _auth, _session, _ = make_client(
        [FakeResponse(403, {"error": {"message": "No permission", "errors": [{"reason": "insufficientPermissions"}]}})]
    )
    with pytest.raises(PermanentDriveError) as excinfo:
        client.get_metadata("file_1234567890")
    assert excinfo.value.status_code == 403
    assert "permission" in str(excinfo.value).lower()


def test_list_folder_paginates_and_sorts_folders_first():
    page_1 = FakeResponse(
        200,
        {
            "nextPageToken": "page-2",
            "files": [
                {"id": "file_b_1234567890", "name": "b.txt", "mimeType": "text/plain", "size": "1"},
                {"id": "fold_1_1234567890", "name": "Zeta", "mimeType": "application/vnd.google-apps.folder"},
            ],
        },
    )
    page_2 = FakeResponse(
        200,
        {
            "files": [
                {"id": "file_a_1234567890", "name": "A.txt", "mimeType": "text/plain", "size": "2"},
                {"id": "fold_2_1234567890", "name": "alpha", "mimeType": "application/vnd.google-apps.folder"},
            ]
        },
    )
    client, _auth, session, _ = make_client([page_1, page_2])
    items = client.list_folder("root'folder\\id")
    assert [item.name for item in items] == ["alpha", "Zeta", "A.txt", "b.txt"]
    first_params = session.requests[0]["params"]
    assert first_params["q"] == "'root\\'folder\\\\id' in parents and trashed = false"
    assert first_params["pageSize"] == 1000
    assert first_params["supportsAllDrives"] == "true"
    assert "pageToken" not in first_params
    assert session.requests[1]["params"]["pageToken"] == "page-2"
    assert session.requests[0]["url"] == V3_FILES_URL


def test_401_forces_one_token_refresh_then_succeeds():
    unauthorized = FakeResponse(401, {"error": {"message": "Invalid Credentials"}})
    ok = FakeResponse(200, {"id": "file_1234567890", "title": "ok.txt", "mimeType": "text/plain", "fileSize": "1"})
    client, auth, session, sleeps = make_client([unauthorized, ok])
    item = client.get_metadata("file_1234567890")
    assert item.name == "ok.txt"
    assert auth.invalidated == ["acct_1"]
    # Initial acquire, forced refresh after the 401, then a cached lookup.
    assert auth.calls == [("acct_1", False), ("acct_1", True), ("acct_1", False)]
    assert session.requests[0]["headers"]["Authorization"] == "Bearer token-1"
    assert session.requests[1]["headers"]["Authorization"] == "Bearer token-2"
    assert sleeps == []
    assert unauthorized.closed


def test_repeated_401_requires_reauthentication():
    client, auth, _session, _ = make_client(
        [
            FakeResponse(401, {"error": {"message": "Invalid Credentials"}}),
            FakeResponse(401, {"error": {"message": "Invalid Credentials"}}),
        ]
    )
    with pytest.raises(ReauthRequiredError):
        client.get_metadata("file_1234567890")
    assert auth.invalidated == ["acct_1"]
    # Sustained 401 marks the shared auth service so the Accounts model shows
    # the "Sign-in required" indicator and CTA.
    assert len(auth.reauth_calls) == 1
    assert auth.reauth_calls[0][0] == "acct_1"
    assert "re-authenticate" in auth.reauth_calls[0][1].lower()


def test_429_honors_retry_after_and_succeeds():
    limited = FakeResponse(429, {"error": {"message": "Too many requests"}}, headers={"Retry-After": "7"})
    ok = FakeResponse(200, {"id": "file_1234567890", "name": "ok.txt", "mimeType": "text/plain", "size": "1"})
    client, _auth, session, sleeps = make_client([limited, ok])
    item = client.get_metadata("file_1234567890")
    assert item.name == "ok.txt"
    assert sleeps == [7.0]
    assert len(session.requests) == 2


def test_rate_limit_403_retries_and_then_raises_rate_limit_error():
    def limited():
        return FakeResponse(
            403,
            {"error": {"message": "Rate Limit Exceeded", "errors": [{"reason": "rateLimitExceeded"}]}},
            headers={"Retry-After": "2"},
        )

    client, _auth, session, sleeps = make_client(
        [limited(), limited(), limited()], max_retries=2, base_delay=0.01
    )
    with pytest.raises(RateLimitError) as excinfo:
        client.list_folder("folder_1234567890")
    assert excinfo.value.status_code == 403
    assert len(session.requests) == 3
    assert sleeps == [2.0, 2.0]


def test_5xx_and_network_errors_retry_with_backoff_then_fail():
    session = ScriptedSession(
        [
            FakeResponse(503, {"error": {"message": "Backend error"}}),
            requests.ConnectionError("offline"),
            FakeResponse(500, {"error": {"message": "Server error"}}),
        ]
    )
    client, _auth, _session, sleeps = make_client(
        [], session=session, max_retries=2, base_delay=0.5
    )
    with pytest.raises(TransientDriveError):
        client.get_metadata("file_1234567890")
    assert len(session.requests) == 3
    assert len(sleeps) == 2
    assert all(0.3 <= delay <= 1.1 for delay in sleeps)


def test_5xx_then_success():
    session = ScriptedSession(
        [
            FakeResponse(502, {"error": {"message": "Bad gateway"}}),
            FakeResponse(200, {"id": "file_1234567890", "name": "ok.txt", "mimeType": "text/plain"}),
        ]
    )
    client, _auth, _session, sleeps = make_client(
        [], session=session, max_retries=2, base_delay=0.01
    )
    assert client.get_metadata("file_1234567890").name == "ok.txt"
    assert len(sleeps) == 1


def test_abort_callback_cancels_before_request_and_during_retry_sleep():
    client, _auth, session, sleeps = make_client(
        [FakeResponse(429, {"error": {"message": "slow down"}}, headers={"Retry-After": "10"})]
    )
    with pytest.raises(DownloadAborted):
        client.get_metadata("file_1234567890", abort=lambda: True)
    assert session.requests == []

    flags = {"value": False}
    client, _auth, session, sleeps = make_client(
        [FakeResponse(429, {"error": {"message": "slow down"}}, headers={"Retry-After": "10"})]
    )
    original_sleep = client._sleep

    def sleep_then_abort(seconds):
        original_sleep(seconds)
        flags["value"] = True

    client._sleep = sleep_then_abort
    with pytest.raises(DownloadAborted):
        client.get_metadata("file_1234567890", abort=lambda: flags["value"])
    assert len(session.requests) == 1


def test_open_download_uses_v2internal_and_range_header():
    body = FakeResponse(206, body=b"hello")
    client, _auth, session, _ = make_client([body])
    response = client.open_download("file_1234567890", offset=5)
    assert response is body
    request = session.requests[0]
    assert request["url"] == V2_DOWNLOAD_URL.format(item_id="file_1234567890")
    assert request["headers"]["Range"] == "bytes=5-"
    assert request["stream"] is True


def test_open_download_falls_back_to_v3_media_on_400():
    not_found = FakeResponse(404, {"error": {"message": "Not found"}})
    ok = FakeResponse(200, body=b"data")
    client, _auth, session, _ = make_client([not_found, ok])
    response = client.open_download("file_1234567890")
    assert response is ok
    assert session.requests[1]["url"] == V3_FILE_URL.format(item_id="file_1234567890")
    assert session.requests[1]["params"] == {"alt": "media", "supportsAllDrives": "true"}
    assert "Range" not in session.requests[1]["headers"]


def test_416_is_surfaced_as_permanent_error():
    client, _auth, _session, _ = make_client(
        [FakeResponse(416, {"error": {"message": "Range not satisfiable"}})]
    )
    with pytest.raises(PermanentDriveError) as excinfo:
        client.open_download("file_1234567890", offset=999)
    assert excinfo.value.status_code == 416


@pytest.mark.parametrize(
    "value, expected",
    [
        ("12", 12.0),
        (" 0 ", 0.0),
        ("-5", 0.0),
        ("99999", 3600.0),
        ("not-a-number", None),
        ("", None),
        (None, None),
    ],
)
def test_parse_retry_after_seconds(value, expected):
    assert parse_retry_after(value) == expected


def test_parse_retry_after_http_date():
    now = 1_700_000_000.0
    from email.utils import formatdate

    header = formatdate(now + 30, usegmt=True)
    seconds = parse_retry_after(header, now=now)
    assert seconds is not None
    assert 29.0 <= seconds <= 31.0
    past_header = formatdate(now - 30, usegmt=True)
    assert parse_retry_after(past_header, now=now) == 0.0
