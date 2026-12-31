import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Effects
import QtWebEngine
import "../components"

Rectangle {
    id: root
    anchors.fill: parent
    color: Theme.colors.background

    readonly property bool hasWebEngine: activeProfile !== null
    readonly property bool isWebMode: Login.mode === "web"
    property var webEngineProfile: null
    property var persistentWebProfile: null
    readonly property var activeProfile: root.isWebMode ? root.persistentWebProfile : root.webEngineProfile

    WebEngineProfilePrototype {
        id: loginProfilePrototype
        // Leaving storageName empty creates an isolated off-the-record profile.
        httpCacheType: WebEngineProfile.MemoryHttpCache
        persistentCookiesPolicy: WebEngineProfile.NoPersistentCookies
    }

    WebEngineProfilePrototype {
        id: webSessionPrototype
        storageName: Login.reauthAccountId !== "" ? ("rqrive_web_" + Login.reauthAccountId) : "rqrive_web_default"
        persistentStoragePath: Login.reauthAccountId !== "" ? Accounts.webProfilePath(Login.reauthAccountId) : ""
        persistentCookiesPolicy: WebEngineProfile.AllowPersistentCookies
        httpCacheType: WebEngineProfile.DiskHttpCache
    }

    function verifyAndSaveWebSession() {
        var js = "(function(){"
            + "var nodes = document.querySelectorAll('[data-email],[data-identifier]');"
            + "for (var i=0;i<nodes.length;i++){"
            + "  var v = nodes[i].getAttribute('data-email') || nodes[i].getAttribute('data-identifier') || '';"
            + "  if (v && v.indexOf('@') > 0) return v.trim();"
            + "}"
            + "var labelled = document.querySelectorAll('[aria-label*=\"@\"]');"
            + "for (var j=0;j<labelled.length;j++){"
            + "  var m = (labelled[j].getAttribute('aria-label') || '').match(/[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\\.[A-Za-z]{2,}/);"
            + "  if (m) return m[0];"
            + "}"
            + "var text = (document.body && document.body.innerText) || '';"
            + "var bm = text.match(/[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\\.[A-Za-z]{2,}/);"
            + "return bm ? bm[0] : '';"
            + "})()"
        webView.runJavaScript(js, function(detectedEmail) {
            var email = String(detectedEmail || "").trim()
            var err = Accounts.attachWebSession(Login.reauthAccountId, email)
            if (err !== "") {
                if (root.persistentWebProfile && root.persistentWebProfile.cookieStore) {
                    root.persistentWebProfile.cookieStore().deleteAllCookies()
                }
                Login.reportWebError(err)
                return
            }
            Login.completeWebLogin()
        })
    }

    Component.onCompleted: {
        try {
            var profile = loginProfilePrototype.instance()
            root.webEngineProfile = profile
            if (!root.isWebMode) {
                Login.attachProfile(profile)
            }
        } catch (err) {
            root.webEngineProfile = null
        }
        try {
            if (root.isWebMode) {
                root.persistentWebProfile = webSessionPrototype.instance()
                Login.attachProfile(root.persistentWebProfile)
            }
        } catch (err2) {
            root.persistentWebProfile = null
        }
    }

    Rectangle {
        anchors.fill: parent
        color: Theme.colors.overlay
    }

    Rectangle {
        id: card
        anchors.centerIn: parent
        width: Math.min(1000, parent.width - 56)
        height: Math.min(720, parent.height - 56)
        radius: Theme.radii.xl
        color: Theme.colors.card
        border.width: Theme.borders.width
        border.color: Theme.colors.border
        clip: true

        RowLayout {
            anchors.fill: parent
            spacing: 0

            // ------------------------------------------------------ left panel
            Rectangle {
                Layout.preferredWidth: Math.min(320, card.width * 0.36)
                Layout.fillHeight: true
                color: Theme.colors.sidebar

                Rectangle {
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.bottom: parent.bottom
                    width: Theme.borders.width
                    color: Theme.colors.border
                }

                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 24
                    spacing: 14

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 10

                        Image {
                            Layout.preferredWidth: 32
                            Layout.preferredHeight: 32
                            source: Theme.resolvedMode === "dark"
                                    ? "../assets/icons/app-dark.svg"
                                    : "../assets/icons/app-light.svg"
                            sourceSize.width: 64
                            sourceSize.height: 64
                            fillMode: Image.PreserveAspectFit
                        }
                        Text {
                            text: "RQrive"
                            color: Theme.colors.sidebarForeground
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.typography.h2
                            font.weight: Theme.typography.weightBold
                        }
                        Item { Layout.fillWidth: true }
                    }

                    AppBadge {
                        text: Login.mode === "web"
                              ? "Web session"
                              : (Login.mode === "reauth" ? "Re-authentication" : "Add account")
                        tone: "primary"
                    }

                    Text {
                        Layout.fillWidth: true
                        text: Login.mode === "web"
                              ? "Add web login"
                              : (Login.mode === "reauth" ? "Sign in again" : "Connect a Google account")
                        color: Theme.colors.sidebarForeground
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.typography.h1
                        font.weight: Theme.typography.weightSemibold
                        wrapMode: Text.WordWrap
                    }

                    Text {
                        Layout.fillWidth: true
                        text: Login.mode === "web"
                              ? "Sign in with the same Google account to enable browser-backed tasks like private read-only Google Docs capture. Then click Verify & save."
                              : (Login.mode === "reauth"
                                 ? "Google no longer accepts the stored credentials. Sign in again to restore access without losing your downloads or settings."
                                 : "Sign in with the Google account that has access to the Drive files you want to download.")
                        color: Theme.colors.mutedForeground
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.typography.sm
                        wrapMode: Text.WordWrap
                        lineHeight: 1.3
                    }

                    AppCard {
                        Layout.fillWidth: true
                        visible: (Login.mode === "reauth" || Login.mode === "web") && Login.reauthEmail !== ""
                        implicitHeight: reauthRow.implicitHeight + 20
                        padding: 10
                        color: Theme.colors.background

                        RowLayout {
                            id: reauthRow
                            anchors.fill: parent
                            spacing: 10

                            Avatar {
                                size: 30
                                email: Login.reauthEmail
                            }
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 0

                                Text {
                                    Layout.fillWidth: true
                                    text: Login.reauthEmail
                                    color: Theme.colors.foreground
                                    font.family: Theme.fontFamily
                                    font.pixelSize: Theme.typography.sm
                                    font.weight: Theme.typography.weightMedium
                                    elide: Text.ElideMiddle
                                }
                                Text {
                                    text: "Account to re-authenticate"
                                    color: Theme.colors.mutedForeground
                                    font.family: Theme.fontFamily
                                    font.pixelSize: Theme.typography.xs
                                }
                            }
                        }
                    }

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 10

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 10

                            Rectangle {
                                Layout.preferredWidth: 22
                                Layout.preferredHeight: 22
                                radius: 11
                                color: Theme.colors.muted

                                Text {
                                    anchors.centerIn: parent
                                    text: "1"
                                    color: Theme.colors.foreground
                                    font.family: Theme.monoFontFamily
                                    font.pixelSize: Theme.typography.xs
                                    font.weight: Theme.typography.weightSemibold
                                }
                            }
                            Text {
                                Layout.fillWidth: true
                                text: "Sign in on Google's page to the right."
                                color: Theme.colors.sidebarForeground
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.typography.xs
                                wrapMode: Text.WordWrap
                            }
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 10

                            Rectangle {
                                Layout.preferredWidth: 22
                                Layout.preferredHeight: 22
                                radius: 11
                                color: Theme.colors.muted

                                Text {
                                    anchors.centerIn: parent
                                    text: "2"
                                    color: Theme.colors.foreground
                                    font.family: Theme.monoFontFamily
                                    font.pixelSize: Theme.typography.xs
                                    font.weight: Theme.typography.weightSemibold
                                }
                            }
                            Text {
                                Layout.fillWidth: true
                                text: "RQrive captures the one-time oauth_token cookie automatically."
                                color: Theme.colors.sidebarForeground
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.typography.xs
                                wrapMode: Text.WordWrap
                            }
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 10

                            Rectangle {
                                Layout.preferredWidth: 22
                                Layout.preferredHeight: 22
                                radius: 11
                                color: Theme.colors.muted

                                Text {
                                    anchors.centerIn: parent
                                    text: "3"
                                    color: Theme.colors.foreground
                                    font.family: Theme.monoFontFamily
                                    font.pixelSize: Theme.typography.xs
                                    font.weight: Theme.typography.weightSemibold
                                }
                            }
                            Text {
                                Layout.fillWidth: true
                                text: "The token is exchanged in the background and saved in " + Accounts.credentialBackendLabel + "."
                                color: Theme.colors.sidebarForeground
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.typography.xs
                                wrapMode: Text.WordWrap
                            }
                        }
                    }

                    Item { Layout.fillHeight: true }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8

                        AppIcon {
                            Layout.alignment: Qt.AlignTop
                            name: "shield"
                            size: 15
                            color: Theme.colors.success
                        }
                        Text {
                            Layout.fillWidth: true
                            text: "The sign-in page runs in an isolated in-memory browser profile. No browsing data is persisted."
                            color: Theme.colors.mutedForeground
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.typography.xs
                            wrapMode: Text.WordWrap
                            lineHeight: 1.25
                        }
                    }

                    AppButton {
                        Layout.fillWidth: true
                        visible: Accounts.hasAccounts && Accounts.hasUsableAccounts
                        variant: "outline"
                        iconName: "x"
                        text: "Cancel"
                        enabled: !Login.busy
                        onClicked: Login.cancel()
                    }
                }
            }

            // ----------------------------------------------------- right panel
            Item {
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true

                Rectangle {
                    anchors.fill: parent
                    visible: !root.hasWebEngine
                    color: Theme.colors.background

                    Column {
                        anchors.centerIn: parent
                        width: Math.min(360, parent.width - 48)
                        spacing: 12

                        AppIcon {
                            anchors.horizontalCenter: parent.horizontalCenter
                            name: "alert-triangle"
                            size: 28
                            color: Theme.colors.warning
                        }
                        Text {
                            width: parent.width
                            horizontalAlignment: Text.AlignHCenter
                            text: "Embedded sign-in is unavailable"
                            color: Theme.colors.foreground
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.typography.h3
                            font.weight: Theme.typography.weightSemibold
                        }
                        Text {
                            width: parent.width
                            horizontalAlignment: Text.AlignHCenter
                            text: "QtWebEngine could not be initialized. Reinstall RQrive with all QtWebEngine resources present."
                            color: Theme.colors.mutedForeground
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.typography.sm
                            wrapMode: Text.WordWrap
                        }
                    }
                }

                ColumnLayout {
                    anchors.fill: parent
                    spacing: 0

                    // Compact themed web navigation bar for stepping back or restarting sign-in.
                    Rectangle {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 44
                        visible: root.hasWebEngine
                        color: Theme.colors.sidebar

                        Rectangle {
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.bottom: parent.bottom
                            height: Theme.borders.width
                            color: Theme.colors.border
                        }

                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: 10
                            anchors.rightMargin: 12
                            spacing: 6

                            AppButton {
                                objectName: "loginBackButton"
                                variant: "outline"
                                size: "sm"
                                iconName: "arrow-left"
                                text: "Back"
                                enabled: webView.canGoBack && !Login.busy
                                onClicked: webView.goBack()
                                ToolTip.visible: hovered
                                ToolTip.text: "Go back to the previous sign-in step"
                            }
                            AppButton {
                                objectName: "loginRestartButton"
                                variant: "outline"
                                size: "sm"
                                iconName: "refresh"
                                text: "Restart"
                                enabled: !Login.busy
                                onClicked: Login.retry()
                                ToolTip.visible: hovered
                                ToolTip.text: "Clear session cookies and restart the sign-in flow"
                            }
                            Text {
                                Layout.fillWidth: true
                                Layout.leftMargin: 6
                                text: webView.title !== "" ? webView.title : "Google Sign-In"
                                color: Theme.colors.mutedForeground
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.typography.xs
                                elide: Text.ElideRight
                            }
                            AppButton {
                                objectName: "verifyWebSessionButton"
                                visible: root.isWebMode
                                variant: "primary"
                                size: "sm"
                                iconName: "check"
                                text: "Verify & save"
                                enabled: !Login.busy && !webView.loading
                                onClicked: root.verifyAndSaveWebSession()
                                ToolTip.visible: hovered
                                ToolTip.text: "Confirm this browser session belongs to " + Login.reauthEmail + " and save it"
                            }
                            Spinner {
                                size: 16
                                running: webView.loading && !Login.busy
                                visible: running
                            }
                        }
                    }

                    component WebMenuItem: MenuItem {
                        id: wItem
                        implicitHeight: 32
                        padding: 0
                        hoverEnabled: true
                        contentItem: Text {
                            leftPadding: 10
                            rightPadding: 10
                            verticalAlignment: Text.AlignVCenter
                            text: wItem.text
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.typography.sm
                            color: !wItem.enabled
                                   ? Theme.colors.mutedForeground
                                   : (wItem.highlighted ? Theme.colors.accentForeground : Theme.colors.popoverForeground)
                            opacity: wItem.enabled ? 1.0 : 0.42
                        }
                        background: Rectangle {
                            radius: Theme.radii.sm
                            color: wItem.enabled && wItem.highlighted ? Theme.colors.accent : "transparent"
                        }
                    }

                    Menu {
                        id: webContextMenu
                        property bool editable: false
                        property bool hasSelection: false
                        padding: 5
                        enter: Transition {
                            NumberAnimation {
                                property: "opacity"
                                from: 0.0
                                to: 1.0
                                duration: Theme.animationsEnabled ? 110 : 0
                            }
                        }
                        exit: Transition {
                            NumberAnimation {
                                property: "opacity"
                                from: 1.0
                                to: 0.0
                                duration: Theme.animationsEnabled ? 80 : 0
                            }
                        }
                        background: Rectangle {
                            implicitWidth: 168
                            color: Theme.colors.popover
                            border.width: Theme.borders.width
                            border.color: Theme.colors.border
                            radius: Theme.radii.lg
                        }
                        WebMenuItem {
                            text: "Back"
                            enabled: webView.canGoBack && !Login.busy
                            onTriggered: webView.goBack()
                        }
                        WebMenuItem {
                            text: "Reload"
                            enabled: !Login.busy
                            onTriggered: webView.reload()
                        }
                        MenuSeparator {
                            padding: 0
                            topPadding: 4
                            bottomPadding: 4
                            contentItem: Rectangle {
                                implicitHeight: 1
                                color: Theme.colors.border
                            }
                        }
                        WebMenuItem {
                            text: "Cut"
                            enabled: webContextMenu.editable && webContextMenu.hasSelection
                            onTriggered: webView.triggerWebAction(WebEngineView.Cut)
                        }
                        WebMenuItem {
                            text: "Copy"
                            enabled: webContextMenu.hasSelection
                            onTriggered: webView.triggerWebAction(WebEngineView.Copy)
                        }
                        WebMenuItem {
                            text: "Paste"
                            enabled: webContextMenu.editable
                            onTriggered: webView.triggerWebAction(WebEngineView.Paste)
                        }
                        MenuSeparator {
                            padding: 0
                            topPadding: 4
                            bottomPadding: 4
                            contentItem: Rectangle {
                                implicitHeight: 1
                                color: Theme.colors.border
                            }
                        }
                        WebMenuItem {
                            text: "Select all"
                            enabled: true
                            onTriggered: webView.triggerWebAction(WebEngineView.SelectAll)
                        }
                    }

                    WebEngineView {
                        id: webView
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        visible: root.hasWebEngine
                        profile: root.activeProfile
                        url: Login.webUrl
                        backgroundColor: Theme.colors.background
                        onLoadingChanged: function(loadRequest) {
                            Login.reportLoading(loadRequest.status === WebEngineView.LoadStartedStatus)
                        }
                        onContextMenuRequested: function(request) {
                            request.accepted = true
                            webContextMenu.editable = request.isContentEditable
                            webContextMenu.hasSelection = String(request.selectedText || "").length > 0
                            webContextMenu.popup(request.position.x, request.position.y)
                        }
                    }
                }

                Rectangle {
                    anchors.fill: parent
                    visible: Login.busy
                    color: Theme.colors.background
                    opacity: 0.94

                    Column {
                        anchors.centerIn: parent
                        spacing: 12

                        Spinner {
                            anchors.horizontalCenter: parent.horizontalCenter
                            size: 34
                            running: Login.busy
                        }
                        Text {
                            text: "Finishing sign-in..."
                            color: Theme.colors.foreground
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.typography.h3
                            font.weight: Theme.typography.weightSemibold
                        }
                        Text {
                            text: "Exchanging the Google token in the background."
                            color: Theme.colors.mutedForeground
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.typography.sm
                        }
                    }
                }

                Rectangle {
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.bottom: parent.bottom
                    anchors.margins: 16
                    visible: Login.statusMessage !== "" && !Login.busy
                    implicitHeight: errorLayout.implicitHeight + 20
                    radius: Theme.radii.lg
                    color: Theme.colors.popover
                    border.width: Theme.borders.width
                    border.color: Qt.rgba(Theme.colors.destructive.r, Theme.colors.destructive.g,
                                          Theme.colors.destructive.b, 0.55)

                    RowLayout {
                        id: errorLayout
                        anchors.fill: parent
                        anchors.margins: 10
                        spacing: 10

                        AppIcon {
                            Layout.alignment: Qt.AlignTop
                            name: "alert-circle"
                            size: 18
                            color: Theme.colors.destructive
                        }
                        Text {
                            Layout.fillWidth: true
                            text: Login.statusMessage
                            color: Theme.colors.foreground
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.typography.sm
                            wrapMode: Text.WordWrap
                        }
                        AppButton {
                            variant: "outline"
                            size: "sm"
                            iconName: "refresh"
                            text: "Try again"
                            onClicked: Login.retry()
                        }
                    }
                }
            }
        }
    }
}
