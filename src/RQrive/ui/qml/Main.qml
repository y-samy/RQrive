import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "components"
import "views"

ApplicationWindow {
    id: window
    width: 1260
    height: 820
    minimumWidth: 1040
    minimumHeight: 680
    title: "RQrive"
    color: Theme.colors.background
    Behavior on color { ColorAnimation { duration: Theme.animationsEnabled ? 220 : 0; easing.type: Easing.InOutQuad } }
    // Keep Qt Quick Controls' built-in ToolTips, Menus, and Popups aligned with
    // the active theme pack instead of falling back to Basic style defaults.
    palette.window: Theme.colors.popover
    palette.windowText: Theme.colors.popoverForeground
    palette.base: Theme.colors.background
    palette.text: Theme.colors.foreground
    palette.button: Theme.colors.secondary
    palette.buttonText: Theme.colors.secondaryForeground
    palette.highlight: Theme.colors.accent
    palette.highlightedText: Theme.colors.accentForeground
    palette.toolTipBase: Theme.colors.popover
    palette.toolTipText: Theme.colors.popoverForeground
    palette.mid: Theme.colors.border
    palette.dark: Theme.colors.border
    palette.light: Theme.colors.muted
    property bool geometryReady: false
    property bool restoringUnmaximized: false
    property bool wasMaximized: false
    property int lastVisibility: Window.Windowed
    property int normalX: 0
    property int normalY: 0
    property int normalWidth: 1260
    property int normalHeight: 820
    property string currentPage: "downloads"
    property color previousBg: Theme.colors.background

    function applyUnmaximizedGeometry() {
        restoringUnmaximized = true
        geometrySaveTimer.stop()
        if (normalWidth > 0 && normalHeight > 0) {
            window.width = normalWidth
            window.height = normalHeight
        }
        window.x = normalX
        window.y = normalY
        restoreGuardTimer.restart()
    }

    function commitNormalGeometryIfWindowed() {
        if (!geometryReady || restoringUnmaximized || window.visibility !== Window.Windowed)
            return
        if (window.width > 0 && window.height > 0) {
            normalX = Math.round(window.x)
            normalY = Math.round(window.y)
            normalWidth = Math.round(window.width)
            normalHeight = Math.round(window.height)
            Settings.saveWindowGeometry(normalX, normalY, normalWidth, normalHeight)
        }
    }

    function restoreWindowGeometry() {
        var saved = Settings.getWindowGeometry()
        var savedMaximized = Settings.getWindowMaximized()
        if (saved && typeof saved === "object") {
            var w = Number(saved.width)
            var h = Number(saved.height)
            var x = Number(saved.x)
            var y = Number(saved.y)
            if (isFinite(w) && isFinite(h) && w > 0 && h > 0) {
                normalWidth = Math.round(w)
                normalHeight = Math.round(h)
                window.width = normalWidth
                window.height = normalHeight
            } else {
                normalWidth = Math.round(window.width)
                normalHeight = Math.round(window.height)
            }
            if (isFinite(x) && isFinite(y)) {
                normalX = Math.round(x)
                normalY = Math.round(y)
                window.x = normalX
                window.y = normalY
            } else {
                normalX = Math.round(window.x)
                normalY = Math.round(window.y)
            }
        } else {
            normalX = Math.round(window.x)
            normalY = Math.round(window.y)
            normalWidth = Math.round(window.width)
            normalHeight = Math.round(window.height)
        }
        wasMaximized = savedMaximized === true
        if (wasMaximized) {
            lastVisibility = Window.Maximized
        } else {
            lastVisibility = Window.Windowed
        }
    }

    function saveWindowGeometry() {
        if (!geometryReady)
            return
        if (window.visibility === Window.Minimized || window.visibility === Window.Hidden)
            return
        if (window.visibility === Window.Windowed && !restoringUnmaximized) {
            commitNormalGeometryIfWindowed()
            wasMaximized = false
        } else if (window.visibility === Window.Maximized) {
            wasMaximized = true
        }
        if (normalWidth > 0 && normalHeight > 0) {
            Settings.saveWindowGeometry(normalX, normalY, normalWidth, normalHeight)
        }
        Settings.saveWindowMaximized(wasMaximized)
    }

    Item {
        id: toolTipHost
        visible: false
    }

    function applyToolTipTheme() {
        var tt = toolTipHost.ToolTip.toolTip
        if (!tt)
            return
        if (tt.background && tt.background.radius !== undefined) {
            tt.background.radius = Qt.binding(function() { return Theme.radii.md })
            tt.background.color = Qt.binding(function() { return Theme.colors.popover })
            tt.background.border.width = Qt.binding(function() { return Theme.borders.width })
            tt.background.border.color = Qt.binding(function() { return Theme.colors.border })
        }
        if (tt.contentItem) {
            tt.contentItem.color = Qt.binding(function() { return Theme.colors.popoverForeground })
            tt.contentItem.font.family = Qt.binding(function() { return Theme.fontFamily })
            tt.contentItem.font.pixelSize = Qt.binding(function() { return Theme.typography.xs })
        }
        tt.leftPadding = 10
        tt.rightPadding = 10
        tt.topPadding = 6
        tt.bottomPadding = 6
    }

    Component.onCompleted: {
        restoreWindowGeometry()
        applyToolTipTheme()
        if (wasMaximized)
            window.showMaximized()
        else
            window.show()
        geometryReady = true
        if (!wasMaximized)
            geometrySaveTimer.restart()
        App.setWindowActive(window.active)
    }
    onActiveChanged: App.setWindowActive(window.active)
    onClosing: function(close) {
        saveWindowGeometry()
        if (quitBypass || Downloads.activeCount === 0)
            return
        if (!Settings.confirmExitRunningDownloads) {
            if (Settings.exitRunningDownloadAction === "cancel") Downloads.cancelAll()
            else Downloads.pauseAll()
            return
        }
        close.accepted = false
        quitDialog.open()
    }
    property bool quitBypass: false

    Dialog {
        id: quitDialog
        title: "Downloads are still active"
        modal: true
        anchors.centerIn: parent
        standardButtons: Dialog.NoButton
        padding: 20
        width: 520
        closePolicy: Popup.NoAutoClose
        background: Rectangle {
            color: Theme.colors.popover
            border.color: Theme.colors.border
            radius: Theme.radii.lg
        }
        contentItem: ColumnLayout {
            spacing: 12
            Label {
                text: "Pause or cancel active downloads before exiting?"
                color: Theme.colors.foreground
                font.family: Theme.fontFamily
                font.pixelSize: Theme.typography.body
                wrapMode: Text.WordWrap
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 9
                property bool checked: !Settings.confirmExitRunningDownloads
                Rectangle {
                    width: 20
                    height: 20
                    radius: Theme.radii.sm
                    color: parent.checked ? Theme.colors.primary : Theme.colors.background
                    border.color: parent.checked ? Theme.colors.primary : Theme.colors.border
                    border.width: 1
                    Text {
                        anchors.centerIn: parent
                        text: "✓"
                        visible: parent.parent.checked
                        color: Theme.colors.primaryForeground
                        font.pixelSize: 14
                    }
                }
                Text {
                    text: "Remember my choice for the future (change any time in settings)"
                    color: Theme.colors.foreground
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.typography.sm
                }
                Item { Layout.fillWidth: true }
                TapHandler {
                    onTapped: {
                        parent.checked = !parent.checked
                        Settings.setConfirmExitRunningDownloads(!parent.checked)
                    }
                }
            }
            RowLayout {
                Layout.alignment: Qt.AlignRight
                AppButton { text: "Go Back"; variant: "outline"; onClicked: quitDialog.close() }
                AppButton {
                    text: "Cancel All and Exit"
                    variant: "outline"
                    onClicked: {
                        Downloads.cancelAll()
                        window.quitBypass = true
                        Qt.quit()
                    }
                }
                AppButton {
                    text: "Pause All and Exit"
                    variant: "primary"
                    onClicked: {
                        Downloads.pauseAll()
                        window.quitBypass = true
                        Qt.quit()
                    }
                }
            }
        }
    }
    onXChanged: {
        if (geometryReady && !restoringUnmaximized && window.visibility === Window.Windowed)
            geometrySaveTimer.restart()
    }
    onYChanged: {
        if (geometryReady && !restoringUnmaximized && window.visibility === Window.Windowed)
            geometrySaveTimer.restart()
    }
    onWidthChanged: {
        if (geometryReady && !restoringUnmaximized && window.visibility === Window.Windowed)
            geometrySaveTimer.restart()
    }
    onHeightChanged: {
        if (geometryReady && !restoringUnmaximized && window.visibility === Window.Windowed)
            geometrySaveTimer.restart()
    }
    onVisibilityChanged: {
        if (!geometryReady)
            return
        var prev = lastVisibility
        lastVisibility = window.visibility
        if (window.visibility === Window.Maximized) {
            geometrySaveTimer.stop()
            wasMaximized = true
            Settings.saveWindowMaximized(true)
        } else if (window.visibility === Window.Windowed) {
            wasMaximized = false
            Settings.saveWindowMaximized(false)
            if (prev === Window.Maximized) {
                // Guard synchronously BEFORE Qt.callLater so intermediate
                // maximized-frame resize events cannot overwrite normal*.
                restoringUnmaximized = true
                geometrySaveTimer.stop()
                Qt.callLater(window.applyUnmaximizedGeometry)
                restoreRetryTimer.restart()
            }
        }
    }

    Timer {
        id: restoreRetryTimer
        interval: 60
        repeat: false
        onTriggered: {
            if (window.visibility === Window.Windowed)
                window.applyUnmaximizedGeometry()
        }
    }

    Timer {
        id: restoreGuardTimer
        interval: 300
        repeat: false
        onTriggered: window.restoringUnmaximized = false
    }

    Timer {
        id: geometrySaveTimer
        interval: 350
        repeat: false
        onTriggered: window.commitNormalGeometryIfWindowed()
    }

    Shortcut {
        sequence: "Ctrl+1"
        onActivated: window.currentPage = Settings.splitDownloadsPage ? "add-download" : "downloads"
    }
    Shortcut {
        sequence: "Ctrl+2"
        onActivated: window.currentPage = Settings.splitDownloadsPage ? "downloads" : "settings"
    }
    Shortcut {
        sequence: "Ctrl+3"
        enabled: Settings.splitDownloadsPage
        onActivated: window.currentPage = "settings"
    }

    Connections {
        target: Settings
        function onSplitDownloadsPageChanged() {
            if (!Settings.splitDownloadsPage && window.currentPage === "add-download")
                window.currentPage = "downloads"
        }
    }

    RowLayout {
        anchors.fill: parent
        spacing: 0

        Sidebar {
            Layout.fillHeight: true
            Layout.preferredWidth: 240
            currentPage: window.currentPage
            onNavigate: function(page) { window.currentPage = page }
        }

        Item {
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true

            StackLayout {
                anchors.fill: parent
                currentIndex: {
                    if (window.currentPage === "add-download") return 0
                    if (window.currentPage === "downloads") return 1
                    if (window.currentPage === "accounts") return 2
                    return 3
                }

                AddDownloadPage {}
                DownloadsView {}
                AccountsView {}
                SettingsView {}
            }
        }
    }

    // Subtle cross-fade overlay animated whenever the active theme or color mode swaps.
    Rectangle {
        id: themeFadeOverlay
        anchors.fill: parent
        color: window.previousBg
        opacity: 0.0
        visible: opacity > 0.001
        z: 900

        NumberAnimation {
            id: themeFadeAnim
            target: themeFadeOverlay
            property: "opacity"
            from: 0.45
            to: 0.0
            duration: Theme.animationsEnabled ? 280 : 0
            easing.type: Easing.OutCubic
        }
    }

    Connections {
        target: Theme
        function onColorsChanged() {
            if (window.geometryReady && Theme.animationsEnabled)
                themeFadeAnim.restart()
            window.previousBg = Theme.colors.background
        }
    }

    Loader {
        id: loginLoader
        anchors.fill: parent
        active: Login.active
        asynchronous: false
        source: "views/LoginView.qml"
        z: 500
    }

    // Pass-through tap handler that unfocuses active dropdowns (and other
    // controls) when the user clicks anywhere outside their bounds, without
    // overriding child cursor shapes (like I-beam on text inputs).
    TapHandler {
        acceptedButtons: Qt.LeftButton | Qt.RightButton | Qt.MiddleButton
        enabled: !quitDialog.visible
        onPressedChanged: {
            if (!pressed)
                return
            var focused = window.activeFocusItem
            if (focused && focused !== window.contentItem && focused.mapFromItem) {
                var pos = point.position
                var pt = focused.mapFromItem(window.contentItem, pos.x, pos.y)
                if (pt.x < 0 || pt.y < 0 || pt.x > focused.width || pt.y > focused.height) {
                    window.contentItem.forceActiveFocus()
                }
            }
        }
    }
}
