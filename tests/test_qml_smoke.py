"""Offscreen QML smoke test.

Runs in a subprocess because QtWebEngine requires ``QtWebEngineQuick.initialize()``
*before* a ``QGuiApplication`` exists and only one application instance can be
created per process.
"""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"

SCRIPT = textwrap.dedent(
    r"""
    import os
    import sys
    import tempfile
    import time
    from pathlib import Path

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu --no-sandbox")
    sys.path.insert(0, r"{src}")

    from PySide6.QtWebEngineQuick import QtWebEngineQuick

    QtWebEngineQuick.initialize()

    from PySide6.QtCore import QPoint, QPointF, Qt, QUrl, QMetaObject, Q_ARG, Q_RETURN_ARG
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlApplicationEngine, QQmlExpression
    from PySide6.QtQuickControls2 import QQuickStyle
    from PySide6.QtTest import QTest

    QQuickStyle.setStyle("Basic")
    app = QGuiApplication(sys.argv)

    from RQrive.app import build_runtime
    from RQrive.auth.credentials import CredentialVault, MemoryCredentialBackend
    from RQrive.auth.gpsoauth_client import AccessTokenResult, MasterTokenResult
    from RQrive.paths import AppPaths

    class FakeOAuth:
        def __init__(self):
            self.accounts = {}
            self.counter = 0

        def exchange_token(self, oauth_token, android_id):
            return self.accounts[oauth_token]

        def perform_oauth(self, email, master_token, android_id):
            self.counter += 1
            return AccessTokenResult(token="access-" + str(self.counter),
                                     expires_at=time.time() + 3300)

        def fetch_identity(self, access_token):
            return None

    tmp = Path(tempfile.mkdtemp(prefix="rqrive-qml-smoke-"))
    paths = AppPaths.resolve(tmp)
    fake_oauth = FakeOAuth()
    fake_oauth.accounts["oauth-alice"] = MasterTokenResult(
        email="alice@example.com", master_token="master-alice",
        display_name="Alice", avatar_url="https://example.com/alice.png"
    )
    fake_oauth.accounts["oauth-bob"] = MasterTokenResult(
        email="bob@example.com", master_token="master-bob",
        display_name="Bob", avatar_url="https://example.com/bob.png"
    )
    runtime = build_runtime(
        paths,
        oauth_client=fake_oauth,
        vault=CredentialVault(MemoryCredentialBackend()),
    )
    alice_id = runtime.auth_service.exchange_oauth_token("oauth-alice").id
    bob_id = runtime.auth_service.exchange_oauth_token("oauth-bob").id
    for _ in range(4):
        app.processEvents()

    preview_payload = {
        "root": {"name": "Root", "isFolder": True, "isGoogleNative": False},
        "kind": "folder",
        "entries": [
            {
                "path": "Sub", "name": "Sub", "parentPath": "", "depth": 0,
                "isFolder": True, "isSelectable": True, "isGoogleNative": False,
                "nativeLabel": "", "isLink": False, "isShortcut": False,
                "sizeText": "", "status": "folder", "error": "",
            },
            {
                "path": "Sub/a.txt", "name": "a.txt", "parentPath": "Sub",
                "depth": 1, "isFolder": False, "isSelectable": True,
                "isGoogleNative": False, "nativeLabel": "", "isLink": False,
                "isShortcut": False, "sizeText": "1 KB", "status": "pending",
                "error": "",
            },
            {
                "path": "Sub/b.txt", "name": "b.txt", "parentPath": "Sub",
                "depth": 1, "isFolder": False, "isSelectable": True,
                "isGoogleNative": False, "nativeLabel": "", "isLink": False,
                "isShortcut": False, "sizeText": "1 KB", "status": "pending",
                "error": "",
            },
            {
                "path": "top.txt", "name": "top.txt", "parentPath": "",
                "depth": 0, "isFolder": False, "isSelectable": True,
                "isGoogleNative": False, "nativeLabel": "", "isLink": False,
                "isShortcut": False, "sizeText": "1 KB", "status": "pending",
                "error": "",
            },
        ],
        "selectablePaths": ["Sub/a.txt", "Sub/b.txt", "top.txt"],
        "warnings": [],
        "nativeCount": 0,
        "linkCount": 0,
        "fileCount": 3,
    }
    # Seed a saved geometry so the QML window restores it on load, and later
    # verify debounced size changes are persisted back to settings.
    saved_x = 70
    saved_y = 50
    saved_width = 1180
    saved_height = 760
    assert runtime.settings_controller.saveWindowGeometry(
        saved_x, saved_y, saved_width, saved_height
    )

    engine = QQmlApplicationEngine()
    problems = []
    engine.warnings.connect(
        lambda items: [problems.append(w.toString()) for w in items]
    )
    ctx = engine.rootContext()
    ctx.setContextProperty("App", runtime.app)
    ctx.setContextProperty("Theme", runtime.theme)
    ctx.setContextProperty("Accounts", runtime.accounts)
    ctx.setContextProperty("AccountsModel", runtime.accounts.model)
    ctx.setContextProperty("Downloads", runtime.downloads)
    ctx.setContextProperty("DownloadsModel", runtime.downloads.model)
    ctx.setContextProperty("Settings", runtime.settings_controller)
    ctx.setContextProperty("Login", runtime.login)
    engine.load(QUrl.fromLocalFile(str(paths.qml_dir() / "Main.qml")))
    if not engine.rootObjects():
        print("LOAD FAILED: " + " | ".join(problems), flush=True)
        sys.exit(1)
    root = engine.rootObjects()[0]
    for _ in range(8):
        app.processEvents()
    if int(root.property("width")) != saved_width or int(root.property("height")) != saved_height:
        print("WINDOW GEOMETRY RESTORE FAILED: " + repr((root.property("width"), root.property("height"))), flush=True)
        sys.exit(1)
    root.setProperty("width", 1140)
    root.setProperty("height", 720)
    deadline = time.time() + 1.5
    while time.time() < deadline:
        app.processEvents()
        geom = runtime.settings.get("window_geometry")
        if isinstance(geom, dict) and geom.get("width") == 1140 and geom.get("height") == 720:
            break
        time.sleep(0.05)
    geom = runtime.settings.get("window_geometry")
    if not isinstance(geom, dict) or geom.get("width") != 1140 or geom.get("height") != 720:
        print("WINDOW GEOMETRY SAVE FAILED: " + repr(geom), flush=True)
        sys.exit(1)

    for page in ("accounts", "settings", "downloads"):
        root.setProperty("currentPage", page)
        for _ in range(3):
            app.processEvents()
        if problems:
            print("PAGE FAILED " + page + ": " + " | ".join(problems), flush=True)
            sys.exit(1)

    def descendants(obj, predicate, out=None):
        if out is None:
            out = []
        if obj is None:
            return out
        try:
            if predicate(obj):
                out.append(obj)
            children = obj.children()
        except Exception:
            return out
        for child in children:
            descendants(child, predicate, out)
        return out

    def fail(message):
        print(message, flush=True)
        sys.exit(1)

    def qml_eval(obj, expression):
        expr = QQmlExpression(engine.rootContext(), obj, expression)
        value = expr.evaluate()
        if expr.hasError():
            fail("QML EXPRESSION FAILED: " + expression + " -> " + expr.error().toString())
        return value[0] if isinstance(value, tuple) else value

    def find_visible(prefix, scope=None):
        items = descendants(
            scope if scope is not None else root,
            lambda obj: obj.metaObject().className().startswith(prefix) and obj.isVisible(),
        )
        return items[0] if items else None

    def visual_descendants(item, predicate, out=None):
        if out is None:
            out = []
        if item is None:
            return out
        try:
            if predicate(item):
                out.append(item)
            for child in item.childItems():
                visual_descendants(child, predicate, out)
        except Exception:
            pass
        return out

    # Accounts moved from a sidebar tab into the account button menu. The
    # button opens a dropdown with every account and choosing a row changes
    # the default download account.
    sidebar = find_visible("Sidebar_")
    if sidebar is None:
        fail("SIDEBAR NOT FOUND")
    nav_labels = [
        str(item.property("label"))
        for item in descendants(
            sidebar, lambda obj: obj.metaObject().className().startswith("NavItem_")
        )
    ]
    if "Accounts" in nav_labels or "Downloads" not in nav_labels:
        fail("SIDEBAR NAV ITEMS UNEXPECTED: " + repr(nav_labels))
    account_button = next(
        (item for item in descendants(sidebar, lambda obj: obj.objectName() == "accountMenuButton")),
        None,
    )
    if account_button is None or not account_button.isVisible():
        fail("ACCOUNT MENU BUTTON MISSING")
    account_pos = account_button.mapToScene(
        QPointF(account_button.width() / 2.0, account_button.height() / 2.0)
    ).toPoint()
    QTest.mouseClick(root, Qt.LeftButton, Qt.NoModifier, account_pos)
    for _ in range(12):
        app.processEvents()
    account_popup = next(
        (item for item in descendants(sidebar, lambda obj: obj.objectName() == "accountMenuPopup")),
        None,
    )
    if account_popup is None or not account_popup.property("visible"):
        fail("ACCOUNT MENU DID NOT OPEN")
    root.grabWindow()
    for _ in range(4):
        app.processEvents()
    popup_content = account_popup.property("contentItem")
    popup_texts = [
        str(item.property("text"))
        for item in visual_descendants(
            popup_content,
            lambda obj: obj.metaObject().className().startswith("QQuickText")
            and obj.isVisible(),
        )
    ]
    if "alice@example.com" not in popup_texts or "bob@example.com" not in popup_texts:
        fail("ACCOUNT MENU DID NOT LIST ALL ACCOUNTS: " + repr(popup_texts))
    bob_entry = next(
        (
            item for item in visual_descendants(
                popup_content,
                lambda obj: obj.metaObject().className().startswith("QQuickText")
                and str(obj.property("text")) == "bob@example.com",
            )
        ),
        None,
    )
    if bob_entry is None:
        fail("ACCOUNT MENU BOB ENTRY MISSING")
    option_pos = bob_entry.mapToScene(
        QPointF(bob_entry.width() / 2.0, bob_entry.height() / 2.0)
    ).toPoint()
    QTest.mouseClick(root, Qt.LeftButton, Qt.NoModifier, option_pos)
    for _ in range(12):
        app.processEvents()
    if runtime.accounts.defaultAccountId != bob_id:
        fail("ACCOUNT MENU DEFAULT SELECTION FAILED: " + repr(runtime.accounts.defaultAccountId))
    if account_popup.property("visible"):
        fail("ACCOUNT MENU DID NOT CLOSE AFTER SELECTION")
    panels_now = [
        item for item in descendants(
            root, lambda obj: obj.metaObject().className().startswith("AddDownloadPanel_")
        )
        if item.isVisible()
    ]
    if len(panels_now) != 1:
        fail("ADD DOWNLOAD PANEL NOT FOUND")
    add_panel = panels_now[0]
    account_combo = next(
        (item for item in descendants(add_panel, lambda obj: obj.objectName() == "accountCombo")),
        None,
    )
    if account_combo is None or str(account_combo.property("selectedValue")) != bob_id:
        fail("ADD DOWNLOAD PANEL DID NOT FOLLOW DEFAULT ACCOUNT: "
             + repr(account_combo.property("selectedValue") if account_combo else None))

    # Accounts page lists every account and can switch the default account.
    root.setProperty("currentPage", "accounts")
    for _ in range(8):
        app.processEvents()
    root.grabWindow()
    for _ in range(4):
        app.processEvents()
    accounts_view = find_visible("AccountsView_")
    if accounts_view is None:
        fail("ACCOUNTS VIEW NOT FOUND")
    if int(runtime.accounts.model.property("accountCount")) != 2:
        fail("ACCOUNT MODEL COUNT WRONG")
    visible_texts = [
        str(item.property("text"))
        for item in visual_descendants(
            accounts_view,
            lambda obj: obj.metaObject().className().startswith("QQuickText") and obj.isVisible(),
        )
    ]
    if not any("alice@example.com" in text for text in visible_texts):
        fail("ACCOUNTS VIEW MISSING ALICE: " + repr(visible_texts))
    if not any("bob@example.com" in text for text in visible_texts):
        fail("ACCOUNTS VIEW MISSING BOB: " + repr(visible_texts))
    set_default_buttons = [
        item for item in visual_descendants(
            accounts_view,
            lambda obj: obj.metaObject().className().startswith("AppButton_")
            and obj.isVisible() and str(obj.property("text")) == "Set default",
        )
    ]
    if len(set_default_buttons) != 1:
        fail("SET DEFAULT BUTTONS UNEXPECTED: " + repr(len(set_default_buttons)))
    button_pos = set_default_buttons[0].mapToScene(
        QPointF(set_default_buttons[0].width() / 2.0, set_default_buttons[0].height() / 2.0)
    ).toPoint()
    QTest.mouseClick(root, Qt.LeftButton, Qt.NoModifier, button_pos)
    for _ in range(8):
        app.processEvents()
    if runtime.accounts.defaultAccountId != alice_id:
        fail("ACCOUNTS VIEW SET DEFAULT FAILED: " + repr(runtime.accounts.defaultAccountId))
    if str(account_combo.property("selectedValue")) != alice_id:
        fail("ADD DOWNLOAD PANEL DID NOT FOLLOW ACCOUNTS PAGE DEFAULT")

    # Removal prompts for Google revocation while still allowing local removal.
    trash_buttons = [
        item for item in visual_descendants(
            accounts_view,
            lambda obj: obj.metaObject().className().startswith("AppButton_")
            and obj.isVisible() and str(obj.property("iconName")) == "trash",
        )
    ]
    if not trash_buttons:
        fail("ACCOUNT REMOVE BUTTON MISSING")
    trash_pos = trash_buttons[0].mapToScene(
        QPointF(trash_buttons[0].width() / 2.0, trash_buttons[0].height() / 2.0)
    ).toPoint()
    QTest.mouseClick(root, Qt.LeftButton, Qt.NoModifier, trash_pos)
    for _ in range(10):
        app.processEvents()
    remove_dialog = next(
        (item for item in descendants(accounts_view, lambda obj: obj.objectName() == "confirmRemoveDialog")),
        None,
    )
    if remove_dialog is None or not remove_dialog.property("visible"):
        fail("REMOVE ACCOUNT DIALOG DID NOT OPEN")
    root.grabWindow()
    for _ in range(4):
        app.processEvents()
    dialog_content = remove_dialog.property("contentItem")
    dialog_texts = [
        str(item.property("text"))
        for item in visual_descendants(
            dialog_content,
            lambda obj: obj.metaObject().className().startswith("QQuickText") and obj.isVisible(),
        )
    ]
    if "Revoke on Google" not in dialog_texts or "Remove locally" not in dialog_texts:
        fail("REMOVE ACCOUNT DIALOG MISSING ACTIONS: " + repr(dialog_texts))
    cancel_buttons = [
        item for item in visual_descendants(
            dialog_content,
            lambda obj: obj.metaObject().className().startswith("AppButton_")
            and obj.isVisible() and str(obj.property("text")) == "Cancel",
        )
    ]
    if not cancel_buttons:
        fail("REMOVE ACCOUNT DIALOG CANCEL MISSING")
    cancel_pos = cancel_buttons[0].mapToScene(
        QPointF(cancel_buttons[0].width() / 2.0, cancel_buttons[0].height() / 2.0)
    ).toPoint()
    QTest.mouseClick(root, Qt.LeftButton, Qt.NoModifier, cancel_pos)
    QTest.qWait(160)
    for _ in range(8):
        app.processEvents()
    if remove_dialog.property("visible"):
        fail("REMOVE ACCOUNT DIALOG DID NOT CLOSE")

    root.setProperty("currentPage", "downloads")
    for _ in range(8):
        app.processEvents()
    root.grabWindow()
    for _ in range(4):
        app.processEvents()

    # Merged Downloads page: the New Download and Downloads Queue mini headers
    # introduce their sections, with Downloads Queue above the stats panel.
    # Split mode hides both mini headers.
    new_header = next(
        (item for item in descendants(root, lambda obj: obj.objectName() == "newDownloadHeader")),
        None,
    )
    queue_header = next(
        (item for item in descendants(root, lambda obj: obj.objectName() == "downloadsQueueHeader")),
        None,
    )
    stats_panel = find_visible("StatsPanel_")
    if new_header is None or queue_header is None or stats_panel is None:
        fail("DOWNLOADS SECTION HEADERS OR STATS PANEL MISSING")
    if not new_header.isVisible() or not queue_header.isVisible():
        fail("MERGED DOWNLOADS MINI HEADERS NOT VISIBLE")
    if str(queue_header.property("text")) != "Downloads Queue":
        fail("DOWNLOADS QUEUE HEADER TEXT WRONG: "
             + repr(queue_header.property("text")))
    queue_y = queue_header.mapToScene(QPointF(0, 0)).y()
    stats_y = stats_panel.mapToScene(QPointF(0, 0)).y()
    if queue_y >= stats_y:
        fail("DOWNLOADS QUEUE HEADER NOT ABOVE STATS PANEL: "
             + repr((queue_y, stats_y)))
    runtime.settings_controller.setSplitDownloadsPage(True)
    for _ in range(8):
        app.processEvents()
    if new_header.isVisible() or queue_header.isVisible():
        fail("SPLIT DOWNLOADS MODE KEPT MINI HEADERS")
    if not stats_panel.isVisible():
        fail("SPLIT DOWNLOADS MODE HID STATS PANEL")
    runtime.settings_controller.setSplitDownloadsPage(False)
    for _ in range(8):
        app.processEvents()

    # Destination path bar: up and browse buttons live inside the bar and the
    # up button uses an up arrow and navigates to the parent folder.
    dest_root = tmp / "dest" / "nested"
    runtime.settings_controller.setDownloadDir(str(dest_root))
    root.setProperty("currentPage", "downloads")
    for _ in range(8):
        app.processEvents()
    bars = [
        item for item in descendants(root, lambda obj: "PathBar" in obj.metaObject().className())
        if item.isVisible()
    ]
    if len(bars) != 1:
        fail("PATH BAR NOT FOUND")
    bar = bars[0]
    buttons = descendants(bar, lambda obj: "AppButton" in obj.metaObject().className())
    icons = [str(button.property("iconName")) for button in buttons]
    if "arrow-up" not in icons or "folder-open" not in icons:
        fail("PATH BAR ICON BUTTONS MISSING: " + repr(icons))
    expected_parent = str(Path(runtime.settings_controller.downloadDir).parent)
    up_button = next(button for button in buttons if button.property("iconName") == "arrow-up")
    up_pos = up_button.mapToScene(
        QPointF(up_button.width() / 2.0, up_button.height() / 2.0)
    ).toPoint()
    QTest.mouseClick(root, Qt.LeftButton, Qt.NoModifier, up_pos)
    for _ in range(8):
        app.processEvents()
    if str(bar.property("text")) != expected_parent:
        fail("PATH BAR UP FAILED: " + repr(bar.property("text")) + " != " + repr(expected_parent))

    # Clicking outside the destination path field clears its focus.
    field = next(
        item for item in descendants(bar, lambda obj: obj.inherits("QQuickTextInput"))
    )
    field.forceActiveFocus()
    for _ in range(4):
        app.processEvents()
    if not field.property("activeFocus"):
        fail("PATH BAR FIELD DID NOT TAKE FOCUS")
    QTest.mouseClick(root, Qt.LeftButton, Qt.NoModifier, QPoint(300, 600))
    for _ in range(6):
        app.processEvents()
    if field.property("activeFocus"):
        fail("PATH BAR FIELD KEPT FOCUS AFTER OUTSIDE CLICK")

    # Folder explorer: every subfolder has a recursive selection checkbox,
    # including partial state, and the path bar has a working up arrow.
    add_panel = find_visible("AddDownloadPanel_")
    if add_panel is None:
        fail("ADD DOWNLOAD PANEL NOT FOUND FOR EXPLORER")
    source_field = next(
        (item for item in descendants(add_panel, lambda obj: obj.objectName() == "sourceField")),
        None,
    )
    if source_field is None:
        fail("SOURCE FIELD NOT FOUND")
    download_button = next(
        (
            item for item in visual_descendants(
                add_panel,
                lambda obj: obj.metaObject().className().startswith("AppButton_")
                and str(obj.property("text")) == "Download",
            )
        ),
        None,
    )
    if download_button is None:
        fail("DOWNLOAD BUTTON NOT FOUND")
    if source_field.property("text") != "" or download_button.property("enabled"):
        fail("DOWNLOAD BUTTON ENABLED WITHOUT A SOURCE")
    source_field.setProperty("text", "not a drive link")
    for _ in range(8):
        app.processEvents()
    if add_panel.property("sourceValid") is not False \
            or download_button.property("enabled"):
        fail("DOWNLOAD BUTTON ACCEPTED INVALID SOURCE")
    source_field.setProperty("text", "https://drive.google.com/drive/folders/folderid12345")
    for _ in range(8):
        app.processEvents()
    if add_panel.property("sourceValid") is not True \
            or not download_button.property("enabled"):
        fail("DOWNLOAD BUTTON REJECTED VALID SOURCE")
    add_panel.setProperty("previewRequested", True)
    runtime.downloads.previewReady.emit(preview_payload)
    for _ in range(10):
        app.processEvents()
    root.grabWindow()
    for _ in range(4):
        app.processEvents()
    if not add_panel.property("explorerOpen"):
        fail("FOLDER EXPLORER DID NOT OPEN")
    explorer = find_visible("FolderExplorerPanel_")
    if explorer is None:
        fail("FOLDER EXPLORER PANEL NOT FOUND")
    if float(explorer.width()) > float(add_panel.width()) + 1:
        fail("FOLDER EXPLORER OVERFLOWS PANEL: "
             + repr((explorer.width(), add_panel.width())))
    if qml_eval(explorer, "folderChecked('Sub')") is not True:
        fail("SUBFOLDER NOT CHECKED BY DEFAULT")
    if int(explorer.property("selectedCount")) != 3:
        fail("EXPLORER DEFAULT SELECTION WRONG")
    QMetaObject.invokeMethod(
        explorer, "toggleFolder", Qt.ConnectionType.DirectConnection,
        Q_RETURN_ARG("QVariant"), Q_ARG("QVariant", "Sub"),
    )
    for _ in range(4):
        app.processEvents()
    if int(explorer.property("selectedCount")) != 1:
        fail("SUBFOLDER CHECKBOX DID NOT CLEAR SUBTREE")
    if qml_eval(explorer, "folderChecked('Sub')") is not False:
        fail("SUBFOLDER REMAINED CHECKED")
    expr = QQmlExpression(engine.rootContext(), explorer, "toggleFile(entries[1])")
    expr.evaluate()
    if expr.hasError():
        fail("TOGGLE FILE EXPRESSION FAILED: " + expr.error().toString())
    for _ in range(4):
        app.processEvents()
    if int(explorer.property("selectedCount")) != 2:
        fail("SINGLE FILE TOGGLE FAILED")
    if qml_eval(explorer, "folderPartial('Sub')") is not True:
        fail("SUBFOLDER PARTIAL STATE NOT SET")
    QMetaObject.invokeMethod(
        explorer, "toggleFolder", Qt.ConnectionType.DirectConnection,
        Q_RETURN_ARG("QVariant"), Q_ARG("QVariant", "Sub"),
    )
    for _ in range(4):
        app.processEvents()
    if int(explorer.property("selectedCount")) != 3:
        fail("SUBFOLDER PARTIAL CHECKBOX DID NOT SELECT ALL")
    explorer_up_buttons = [
        item for item in descendants(
            explorer,
            lambda obj: obj.metaObject().className().startswith("AppButton_")
            and str(obj.property("iconName")) == "arrow-up",
        )
    ]
    if len(explorer_up_buttons) != 1:
        fail("FOLDER EXPLORER UP BUTTON MISSING")
    if explorer_up_buttons[0].property("enabled"):
        fail("FOLDER EXPLORER UP BUTTON ENABLED AT ROOT")
    explorer.setProperty("currentFolder", "Sub")
    for _ in range(4):
        app.processEvents()
    if not explorer_up_buttons[0].property("enabled"):
        fail("FOLDER EXPLORER UP BUTTON STAYED DISABLED IN SUBFOLDER")
    up_pos = explorer_up_buttons[0].mapToScene(
        QPointF(explorer_up_buttons[0].width() / 2.0, explorer_up_buttons[0].height() / 2.0)
    ).toPoint()
    QTest.mouseClick(root, Qt.LeftButton, Qt.NoModifier, up_pos)
    for _ in range(6):
        app.processEvents()
    if str(explorer.property("currentFolder")) != "":
        fail("FOLDER EXPLORER UP BUTTON DID NOT NAVIGATE")

    # Changing download options keeps the explorer open (and refreshes the
    # preview while preserving the current folder and selection).
    explorer.setProperty("currentFolder", "Sub")
    QMetaObject.invokeMethod(
        explorer, "toggleFolder", Qt.ConnectionType.DirectConnection,
        Q_RETURN_ARG("QVariant"), Q_ARG("QVariant", "Sub"),
    )
    for _ in range(4):
        app.processEvents()
    if int(explorer.property("selectedCount")) != 1:
        fail("EXPLORER SETUP FOR OPTION REFRESH FAILED")
    preview_calls = []

    def fake_preview(item_id, account_id, **kwargs):
        preview_calls.append((item_id, account_id, kwargs))
        return preview_payload

    runtime.manager.preview = fake_preview
    add_panel.setProperty("driveFolderShortcutMode", "follow")
    add_panel.setProperty("driveFileShortcutMode", "as_url")
    add_panel.setProperty("urlShortcutFormats", ["linux_desktop"])
    add_panel.setProperty("fileDedupMode", "hardlink")
    add_panel.setProperty("fileDedupShortcutKind", "lnk")
    add_panel.setProperty("folderDedupMode", "shortcut")
    add_panel.setProperty("folderDedupShortcutKind", "lnk")
    QMetaObject.invokeMethod(
        add_panel, "refreshPreviewForOptions", Qt.ConnectionType.DirectConnection
    )
    deadline = time.time() + 3.0
    while time.time() < deadline:
        app.processEvents()
        if preview_calls and not runtime.downloads.previewBusy \
                and not add_panel.property("previewRequested"):
            break
        time.sleep(0.02)
    if not add_panel.property("explorerOpen") or explorer is None or not explorer.isVisible():
        fail("OPTION CHANGE CLOSED FOLDER EXPLORER")
    root.grabWindow()
    for _ in range(4):
        app.processEvents()
    if not preview_calls:
        fail("OPTION CHANGE DID NOT REFRESH PREVIEW")
    preview_kwargs = preview_calls[-1][2]
    if preview_kwargs.get("drive_folder_shortcut_mode") != "follow" \
            or preview_kwargs.get("drive_file_shortcut_mode") != "as_url" \
            or list(preview_kwargs.get("url_shortcut_formats") or []) != ["linux_desktop"] \
            or preview_kwargs.get("file_dedup_mode") != "hardlink" \
            or preview_kwargs.get("file_dedup_shortcut_kind") != "lnk" \
            or preview_kwargs.get("folder_dedup_mode") != "shortcut" \
            or preview_kwargs.get("folder_dedup_shortcut_kind") != "lnk":
        fail("PREVIEW REFRESH USED WRONG OPTIONS: " + repr(preview_kwargs))
    if str(explorer.property("currentFolder")) != "Sub":
        fail("PREVIEW REFRESH LOST CURRENT FOLDER")
    if int(explorer.property("selectedCount")) != 1:
        fail("PREVIEW REFRESH LOST SELECTION")
    QMetaObject.invokeMethod(
        add_panel, "invalidatePreview", Qt.ConnectionType.DirectConnection
    )
    for _ in range(4):
        app.processEvents()

    # Worst-case dedup options wrap inside the panel at the minimum window width.
    root.setProperty("width", 1040)
    add_panel.setProperty("driveFolderShortcutMode", "follow")
    add_panel.setProperty("driveFileShortcutMode", "as_url")
    add_panel.setProperty(
        "urlShortcutFormats", ["windows_url", "linux_desktop", "macos_webloc"]
    )
    if add_panel.property("optionsExpanded") is not False:
        fail("MERGED DOWNLOADS PANEL SHOULD START WITH OPTIONS COLLAPSED")
    add_panel.setProperty("optionsExpanded", True)
    add_panel.setProperty("fileDedupMode", "shortcut")
    add_panel.setProperty("fileDedupShortcutKind", "lnk")
    add_panel.setProperty("folderDedupMode", "shortcut")
    add_panel.setProperty("folderDedupShortcutKind", "lnk")
    for _ in range(6):
        app.processEvents()
    if add_panel.property("showUrlFormats") is not True:
        fail("AS URL MODE DID NOT SHOW URL SHORTCUT FORMATS")
    if add_panel.property("folderDedupAvailable") is not True:
        fail("FOLLOW FOLDER SHORTCUTS DID NOT SHOW FOLDER DEDUPLICATION")
    panel_texts = [
        str(item.property("text"))
        for item in visual_descendants(
            add_panel,
            lambda obj: obj.inherits("QQuickText") and obj.isVisible(),
        )
    ]
    for expected_text in (
        "Drive Folder Shortcuts",
        "Drive File Shortcuts",
        "File Deduplication",
        "Folder Deduplication",
        "URL Shortcut Formats",
        "Follow",
        "As URL",
        "Ignore",
    ):
        if expected_text not in panel_texts:
            fail("ADD PANEL MISSING LABEL: " + expected_text)
    expected_option_names = ["fileDedupCombo", "folderDedupCombo"]
    if runtime.settings_controller.isWindows:
        expected_option_names += [
            "fileDedupShortcutKindCombo",
            "folderDedupShortcutKindCombo",
        ]
    visible_options = [
        item for item in descendants(
            add_panel,
            lambda obj: obj.isVisible()
            and str(obj.objectName()) in expected_option_names,
        )
    ]
    visible_option_names = sorted(str(item.objectName()) for item in visible_options)
    if visible_option_names != sorted(expected_option_names):
        fail("DEDUP OPTION CONTROLS NOT VISIBLE: " + repr(visible_option_names))
    visible_format_checks = visual_descendants(
        add_panel,
        lambda obj: obj.isVisible()
        and "CheckBox" in obj.metaObject().className()
        and str(obj.objectName()).startswith("urlShortcutFormat_"),
    )
    if len(visible_format_checks) != 3:
        fail("URL SHORTCUT FORMAT CHECKBOXES NOT VISIBLE: "
             + repr(len(visible_format_checks)))
    checked_formats = sorted(
        str(item.objectName()).removeprefix("urlShortcutFormat_")
        for item in visible_format_checks
        if item.property("checked")
    )
    if checked_formats != ["linux_desktop", "macos_webloc", "windows_url"]:
        fail("URL SHORTCUT FORMAT CHECKBOXES NOT CHECKED: " + repr(checked_formats))
    for child in visible_options + visible_format_checks:
        origin = child.mapToItem(add_panel, QPointF(0, 0))
        if (origin.x() < -1 or origin.y() < -1
                or origin.x() + child.width() > add_panel.width() + 1
                or origin.y() + child.height() > add_panel.height() + 1):
            fail("DEDUP OPTION OVERFLOWS PANEL: "
                 + repr((str(child.objectName()), origin.x(), origin.y(),
                         child.width(), child.height(),
                         add_panel.width(), add_panel.height())))
    # URL format checkboxes toggle Settings and never allow an empty selection.
    runtime.settings_controller.setUrlShortcutFormats(
        ["windows_url", "linux_desktop"]
    )
    for _ in range(8):
        app.processEvents()
    if list(add_panel.property("urlShortcutFormats")) != [
        "windows_url", "linux_desktop"
    ]:
        fail("SETTINGS URL FORMATS DID NOT SYNC TO PANEL: "
             + repr(add_panel.property("urlShortcutFormats")))
    format_check_by_name = {
        str(item.objectName()).removeprefix("urlShortcutFormat_"): item
        for item in visible_format_checks
    }
    checkbox_pos = format_check_by_name["windows_url"].mapToScene(
        QPointF(
            format_check_by_name["windows_url"].width() / 2.0,
            format_check_by_name["windows_url"].height() / 2.0,
        )
    ).toPoint()
    QTest.mouseClick(root, Qt.LeftButton, Qt.NoModifier, checkbox_pos)
    for _ in range(10):
        app.processEvents()
    if runtime.settings_controller.urlShortcutFormats != ["linux_desktop"]:
        fail("URL FORMAT CHECKBOX DID NOT UPDATE SETTINGS: "
             + repr(runtime.settings_controller.urlShortcutFormats))
    if format_check_by_name["windows_url"].property("checked"):
        fail("UNCHECKED URL FORMAT STAYED CHECKED")
    if not format_check_by_name["linux_desktop"].property("checked"):
        fail("CHECKED URL FORMAT WAS LOST")
    checkbox_pos = format_check_by_name["linux_desktop"].mapToScene(
        QPointF(
            format_check_by_name["linux_desktop"].width() / 2.0,
            format_check_by_name["linux_desktop"].height() / 2.0,
        )
    ).toPoint()
    QTest.mouseClick(root, Qt.LeftButton, Qt.NoModifier, checkbox_pos)
    for _ in range(10):
        app.processEvents()
    if runtime.settings_controller.urlShortcutFormats != ["linux_desktop"]:
        fail("LAST URL FORMAT WAS UNCHECKED: "
             + repr(runtime.settings_controller.urlShortcutFormats))
    if not format_check_by_name["linux_desktop"].property("checked"):
        fail("LAST URL FORMAT CHECKBOX DID NOT RESYNC")
    # Shortcut kind menus refresh the Windows developer mode check each time
    # they open, so symlink disabling follows changes without an app restart.
    if runtime.settings_controller.isWindows:
        import RQrive.ui.controllers as controllers_module

        symlink_state = {"available": False}
        original_symlink_check = controllers_module.symlinks_available
        controllers_module.symlinks_available = lambda: symlink_state["available"]
        add_panel.setProperty("folderDedupShortcutKind", "symlink_fallback")
        try:
            runtime.settings_controller.refreshSymlinkAvailability()
            for _ in range(8):
                app.processEvents()
            refresh_combo = next(
                item for item in visible_options
                if str(item.objectName()) == "folderDedupShortcutKindCombo"
            )
            if runtime.settings_controller.symlinkAvailable is not False:
                fail("SYMLINK AVAILABILITY SETUP FAILED")
            if qml_eval(refresh_combo, "optionDisabled(0)") is not True:
                fail("SYMLINK OPTION NOT DISABLED WHEN UNAVAILABLE")
            if str(refresh_combo.property("selectedValue")) != "lnk":
                fail("SYMLINK FALLBACK DID NOT SELECT LNK: "
                     + repr(refresh_combo.property("selectedValue")))
            symlink_state["available"] = True
            qml_eval(refresh_combo, "popup.open()")
            for _ in range(10):
                app.processEvents()
            if runtime.settings_controller.symlinkAvailable is not True:
                fail("POPUP DID NOT REFRESH SYMLINK AVAILABILITY")
            if qml_eval(refresh_combo, "optionDisabled(0)") is not False:
                fail("SYMLINK OPTION STAYED DISABLED AFTER REFRESH")
            if str(refresh_combo.property("selectedValue")) != "symlink_fallback":
                fail("EFFECTIVE SYMLINK KIND DID NOT UPDATE: "
                     + repr(refresh_combo.property("selectedValue")))
            qml_eval(refresh_combo, "popup.close()")
            for _ in range(8):
                app.processEvents()
            symlink_state["available"] = False
            qml_eval(refresh_combo, "popup.open()")
            for _ in range(10):
                app.processEvents()
            if runtime.settings_controller.symlinkAvailable is not False:
                fail("POPUP DID NOT REFRESH DISABLED SYMLINK AVAILABILITY")
            if qml_eval(refresh_combo, "optionDisabled(0)") is not True:
                fail("SYMLINK OPTION NOT RE-DISABLED AFTER REFRESH")
            if str(refresh_combo.property("selectedValue")) != "lnk":
                fail("EFFECTIVE SYMLINK KIND DID NOT FALL BACK: "
                     + repr(refresh_combo.property("selectedValue")))
            qml_eval(refresh_combo, "popup.close()")
            for _ in range(8):
                app.processEvents()
        finally:
            controllers_module.symlinks_available = original_symlink_check
            runtime.settings_controller.refreshSymlinkAvailability()
            for _ in range(8):
                app.processEvents()
    # A disabled ComboBox option is skipped and the selection is resynced.
    kind_option = next(
        (item for item in visible_options
         if str(item.objectName()) == "fileDedupShortcutKindCombo"),
        None,
    )
    if kind_option is not None:
        kind_option.setProperty(
            "model",
            [
                {"value": "one", "label": "One"},
                {"value": "two", "label": "Two", "disabled": True},
            ],
        )
        kind_option.setProperty("selectedValue", "one")
        QMetaObject.invokeMethod(
            kind_option, "syncIndex", Qt.ConnectionType.DirectConnection
        )
        for _ in range(4):
            app.processEvents()
        if qml_eval(kind_option, "optionDisabled(0)") is not False:
            fail("COMBOBOX ENABLED OPTION REPORTED AS DISABLED")
        if qml_eval(kind_option, "optionDisabled(1)") is not True:
            fail("COMBOBOX DISABLED OPTION NOT REPORTED AS DISABLED")
        QMetaObject.invokeMethod(
            kind_option, "activated", Qt.ConnectionType.DirectConnection,
            Q_ARG(int, 1),
        )
        for _ in range(6):
            app.processEvents()
        if int(kind_option.property("currentIndex")) != 0:
            fail("COMBOBOX ACCEPTED DISABLED OPTION: "
                 + repr(kind_option.property("currentIndex")))
        if str(kind_option.property("selectedValue")) != "one":
            fail("COMBOBOX SELECTED DISABLED OPTION: "
                 + repr(kind_option.property("selectedValue")))
    # Long option lists stay window-bound and scroll instead of growing the
    # window beyond reasonable bounds.
    scroll_combo = kind_option
    if scroll_combo is None:
        scroll_combo = next(
            item for item in visible_options
            if str(item.objectName()) == "folderDedupCombo"
        )
    scroll_combo.setProperty(
        "model",
        [{"value": "v" + str(index), "label": "Option " + str(index)}
         for index in range(20)],
    )
    scroll_combo.setProperty("selectedValue", "v0")
    QMetaObject.invokeMethod(
        scroll_combo, "syncIndex", Qt.ConnectionType.DirectConnection
    )
    for _ in range(4):
        app.processEvents()
    scroll_popup = next(
        child for child in scroll_combo.children()
        if "Popup" in child.metaObject().className()
    )
    qml_eval(scroll_combo, "popup.open()")
    for _ in range(10):
        app.processEvents()
    if not scroll_popup.property("visible"):
        fail("SCROLLABLE COMBOBOX POPUP DID NOT OPEN")
    if float(scroll_popup.property("height")) > 281:
        fail("COMBOBOX POPUP EXCEEDED MAX HEIGHT: "
             + repr(scroll_popup.property("height")))
    scroll_list = scroll_popup.property("contentItem")
    if scroll_list is None \
            or float(scroll_list.property("contentHeight")) <= float(scroll_list.height()):
        fail("COMBOBOX POPUP WAS NOT SCROLLABLE: "
             + repr((None if scroll_list is None else (
                 scroll_list.property("contentHeight"), scroll_list.height()))))
    scroll_combo_scene = scroll_combo.mapToScene(QPointF(0, 0))
    scroll_popup_top = scroll_combo_scene.y() + float(scroll_popup.property("y"))
    scroll_popup_bottom = scroll_popup_top + float(scroll_popup.property("height"))
    if scroll_popup_top < -1 \
            or scroll_popup_bottom > float(root.property("height")) + 1:
        fail("SCROLLABLE COMBOBOX POPUP OUTSIDE WINDOW: "
             + repr((scroll_popup_top, scroll_popup_bottom,
                     root.property("height"))))
    qml_eval(scroll_combo, "popup.close()")
    for _ in range(6):
        app.processEvents()
    # Folder Deduplication disappears unless Drive Folder Shortcuts are followed.
    add_panel.setProperty("driveFolderShortcutMode", "ignore")
    for _ in range(4):
        app.processEvents()
    if add_panel.property("folderDedupAvailable") is not False:
        fail("NON-FOLLOW FOLDER SHORTCUTS KEPT FOLDER DEDUPLICATION")
    still_visible_folder_controls = [
        item for item in descendants(
            add_panel,
            lambda obj: obj.isVisible()
            and str(obj.objectName()) in (
                "folderDedupCombo",
                "folderDedupShortcutKindCombo",
            ),
        )
    ]
    if still_visible_folder_controls:
        fail("FOLDER DEDUPLICATION VISIBLE WITHOUT FOLLOWED SHORTCUTS")
    add_panel.setProperty("driveFolderShortcutMode", "follow")
    add_panel.setProperty("driveFileShortcutMode", "follow")
    add_panel.setProperty(
        "urlShortcutFormats", runtime.settings_controller.urlShortcutFormats
    )
    add_panel.setProperty("fileDedupMode", "shortcut")
    add_panel.setProperty("folderDedupMode", "shortcut")
    root.setProperty("width", 1140)
    for _ in range(8):
        app.processEvents()
    for option_name in (
        "fileDedupCombo",
        "fileDedupShortcutKindCombo",
        "folderDedupCombo",
        "folderDedupShortcutKindCombo",
    ):
        option_combo = next(
            (
                item for item in descendants(
                    add_panel, lambda obj: str(obj.objectName()) == option_name
                )
                if item.isVisible()
            ),
            None,
        )
        if option_combo is None:
            fail("WIDTH CHECK COMBO NOT VISIBLE: " + option_name)
        if float(option_combo.width()) + 1 < float(option_combo.property("implicitWidth")):
            fail("COMBOBOX DID NOT GET CONTENT WIDTH: "
                 + repr((option_name, option_combo.width(),
                         option_combo.property("implicitWidth"),
                         add_panel.width())))
    add_panel.setProperty("fileDedupMode", "copy")
    add_panel.setProperty("folderDedupMode", "no_recursion")
    for _ in range(4):
        app.processEvents()

    # Settings view exposes separate shortcut modes, always-on file dedup, and
    # URL format controls that follow the selected shortcut modes.
    root.setProperty("currentPage", "settings")
    for _ in range(8):
        app.processEvents()
    settings_view = find_visible("SettingsView_")
    if settings_view is None:
        fail("SETTINGS VIEW NOT FOUND")
    settings_controls = {
        str(item.objectName()): item
        for item in descendants(
            settings_view,
            lambda obj: obj.objectName() in (
                "driveFolderShortcutControl",
                "driveFileShortcutControl",
                "fileDedupModeCombo",
                "folderDedupModeCombo",
            ),
        )
        if item.isVisible()
    }
    for control_name in (
        "driveFolderShortcutControl",
        "driveFileShortcutControl",
        "fileDedupModeCombo",
        "folderDedupModeCombo",
    ):
        if control_name not in settings_controls:
            fail("SETTINGS CONTROL NOT VISIBLE: " + control_name)
    settings_texts = [
        str(item.property("text"))
        for item in visual_descendants(
            settings_view,
            lambda obj: obj.inherits("QQuickText") and obj.isVisible(),
        )
    ]
    for expected_text in (
        "Drive Folder Shortcuts",
        "Drive File Shortcuts",
        "File Deduplication",
        "Folder Deduplication",
    ):
        if expected_text not in settings_texts:
            fail("SETTINGS VIEW MISSING LABEL: " + expected_text)

    def visible_settings_format_checks():
        return visual_descendants(
            settings_view,
            lambda obj: obj.isVisible()
            and "CheckBox" in obj.metaObject().className()
            and str(obj.objectName()).startswith("settingsUrlShortcutFormat_"),
        )

    if visible_settings_format_checks():
        fail("SETTINGS URL FORMATS VISIBLE WITHOUT AS URL MODES")
    runtime.settings_controller.setDriveFileShortcutMode("as_url")
    for _ in range(8):
        app.processEvents()
    format_checks = visible_settings_format_checks()
    if len(format_checks) != 3:
        fail("SETTINGS URL FORMAT CHECKBOXES NOT VISIBLE: "
             + repr(len(format_checks)))
    if not any(item.property("checked") for item in format_checks):
        fail("SETTINGS URL FORMAT CHECKBOXES NONE CHECKED")
    runtime.settings_controller.setDriveFileShortcutMode("follow")
    runtime.settings_controller.setDriveFolderShortcutMode("ignore")
    for _ in range(8):
        app.processEvents()
    if any(
        item.isVisible()
        for item in descendants(
            settings_view,
            lambda obj: str(obj.objectName()) == "folderDedupModeCombo",
        )
    ):
        fail("SETTINGS FOLDER DEDUP VISIBLE WITHOUT FOLLOWED SHORTCUTS")
    if visible_settings_format_checks():
        fail("SETTINGS URL FORMATS REMAINED AFTER AS URL MODES")
    runtime.settings_controller.setDriveFolderShortcutMode("follow")
    for _ in range(8):
        app.processEvents()

    # ComboBox popup opens, shows all options, and selecting one updates Settings.
    combos = [
        item for item in descendants(root, lambda obj: "ComboBox" in obj.metaObject().className())
        if item.isVisible() and item.objectName() == "fileDedupModeCombo"
    ]
    if not combos:
        fail("COMBOBOX NOT FOUND")
    combo = combos[0]
    settings_flicks = [
        item for item in descendants(
            settings_view, lambda obj: obj.inherits("QQuickFlickable")
        )
        if item.isVisible()
    ]
    if settings_flicks:
        flick = settings_flicks[0]
        content_item = flick.property("contentItem")
        if content_item is not None:
            combo_y = combo.mapToItem(content_item, QPointF(0, 0)).y()
            flick.setProperty(
                "contentY",
                max(0.0, combo_y - flick.height() / 2.0 + combo.height() / 2.0),
            )
            for _ in range(8):
                app.processEvents()
    popup = next(
        child for child in combo.children()
        if "Popup" in child.metaObject().className()
    )
    combo_pos = combo.mapToScene(
        QPointF(combo.width() / 2.0, combo.height() / 2.0)
    ).toPoint()
    QTest.mouseClick(root, Qt.LeftButton, Qt.NoModifier, combo_pos)
    for _ in range(12):
        app.processEvents()
    if not popup.property("visible"):
        fail("COMBOBOX POPUP DID NOT OPEN")
    if float(popup.property("height")) < 80:
        fail("COMBOBOX POPUP COLLAPSED: " + repr(popup.property("height")))
    combo_scene = combo.mapToScene(QPointF(0, 0))
    popup_top = combo_scene.y() + float(popup.property("y"))
    popup_bottom = popup_top + float(popup.property("height"))
    if popup_top < -1 or popup_bottom > float(root.property("height")) + 1:
        fail("COMBOBOX POPUP OUTSIDE WINDOW: "
             + repr((popup_top, popup_bottom, root.property("height"),
                     popup.property("y"), popup.property("height"))))
    if float(popup.property("width")) + 1 < float(combo.property("implicitWidth")):
        fail("COMBOBOX POPUP NARROWER THAN CONTENT: "
             + repr((popup.property("width"), combo.property("implicitWidth"))))
    popup_list = popup.property("contentItem")
    if popup_list is None or int(popup_list.property("count")) < 2:
        fail("COMBOBOX POPUP HAS NO OPTIONS")
    option_pos = popup_list.mapToScene(
        QPointF(popup_list.width() / 2.0, 34 * 2 + 2 * 2 + 17)
    ).toPoint()
    QTest.mouseClick(root, Qt.LeftButton, Qt.NoModifier, option_pos)
    for _ in range(12):
        app.processEvents()
    if runtime.settings.get("file_dedup_mode") != "hardlink":
        fail("COMBOBOX SELECTION FAILED: " + repr(runtime.settings.get("file_dedup_mode")))
    runtime.settings_controller.setFileDedupMode("shortcut")
    for _ in range(4):
        app.processEvents()

    # Settings controls stay inside the page at the minimum window size with
    # every conditional option visible.
    root.setProperty("width", 1040)
    root.setProperty("height", 680)
    runtime.settings_controller.setDriveFolderShortcutMode("follow")
    runtime.settings_controller.setFileDedupMode("shortcut")
    runtime.settings_controller.setFolderDedupMode("shortcut")
    for _ in range(10):
        app.processEvents()
    settings_controls = visual_descendants(
        settings_view,
        lambda obj: obj.isVisible()
        and (
            "ComboBox" in obj.metaObject().className()
            or "SegmentedControl" in obj.metaObject().className()
            or "CheckBox" in obj.metaObject().className()
        ),
    )
    if not settings_controls:
        fail("SETTINGS WIDTH CHECK FOUND NO CONTROLS")
    for control in settings_controls:
        origin = control.mapToItem(settings_view, QPointF(0, 0))
        if origin.x() < -1 \
                or origin.x() + control.width() > settings_view.width() + 1:
            chain = []
            cursor = control
            while cursor is not None and cursor is not settings_view:
                chain.append((cursor.metaObject().className(), cursor.x(), cursor.width(),
                              cursor.property("implicitWidth"),
                              cursor.property("Layout.minimumWidth")))
                cursor = cursor.parentItem()
            chain.append(("CONTROL CHILDREN", [
                (child.metaObject().className(), child.x(), child.width(),
                 child.property("implicitWidth"))
                for child in control.childItems()
            ]))
            row_item = control.parentItem()
            for row_child in row_item.childItems():
                chain.append(("ROW CHILD", row_child.metaObject().className(),
                              row_child.x(), row_child.width(),
                              row_child.property("implicitWidth"),
                              str(row_child.property("text")),
                              [(gc.metaObject().className(), gc.x(), gc.width(),
                                gc.property("implicitWidth"),
                                str(gc.property("text")))
                               for gc in row_child.childItems()]))
            fail("SETTINGS CONTROL OVERFLOWS PAGE: "
                 + repr((control.metaObject().className(),
                         str(control.objectName()), origin.x(), control.width(),
                         settings_view.width(), chain)))
    runtime.settings_controller.setFileDedupMode("copy")
    runtime.settings_controller.setFolderDedupMode("no_recursion")
    root.setProperty("width", 1140)
    root.setProperty("height", 720)
    for _ in range(8):
        app.processEvents()

    # Theme pack / mode / density swapping must not produce QML errors.
    runtime.theme.setTheme("nord")
    runtime.theme.setDensity("compact")
    runtime.theme.setMode("dark")
    for _ in range(3):
        app.processEvents()
    runtime.theme.setTheme("shadcn")
    runtime.theme.setMode("system")
    runtime.theme.setDensity("comfortable")
    for _ in range(3):
        app.processEvents()

    # Removing the last valid account returns to the login gate (creating the
    # offscreen WebEngineView) and the login overlay cannot be canceled.
    runtime.accounts.removeAccount(bob_id)
    for _ in range(6):
        app.processEvents()
    if runtime.login.active:
        fail("LOGIN OPENED WHILE A VALID ACCOUNT REMAINED")
    runtime.accounts.removeAccount(alice_id)
    for _ in range(12):
        app.processEvents()
    if not runtime.login.active or runtime.login.mode != "add":
        fail("LOGIN GATE DID NOT REOPEN AFTER LAST ACCOUNT REMOVED")
    login_view = find_visible("LoginView_")
    if login_view is None:
        fail("LOGIN OVERLAY DID NOT OPEN")
    login_cancel = [
        item for item in descendants(
            login_view,
            lambda obj: obj.metaObject().className().startswith("AppButton_")
            and str(obj.property("text")) == "Cancel",
        )
    ]
    if any(item.isVisible() for item in login_cancel):
        fail("LOGIN GATE OFFERED CANCEL WITH NO VALID ACCOUNT")
    if runtime.accounts.hasUsableAccounts:
        fail("USABLE ACCOUNT REMAINED AFTER REMOVING ALL ACCOUNTS")

    if problems:
        print("RUNTIME WARNINGS: " + " | ".join(problems), flush=True)
        sys.exit(1)

    runtime.app.shutdown()
    root.close()
    app.processEvents()
    del root
    engine.deleteLater()
    app.processEvents()
    # Keep runtime alive until the engine is gone to avoid teardown warnings.
    _keep = runtime
    print("SMOKE OK", flush=True)
    """
)


def test_main_qml_loads_offscreen():
    pytest.importorskip("PySide6")
    env = dict(os.environ)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu --no-sandbox")
    result = subprocess.run(
        [sys.executable, "-"],
        input=SCRIPT.replace("{src}", str(SRC)),
        capture_output=True,
        text=True,
        timeout=120,
        env=env,
    )
    combined = (result.stdout or "") + "\n" + (result.stderr or "")
    assert result.returncode == 0, combined
    assert "SMOKE OK" in result.stdout, combined
