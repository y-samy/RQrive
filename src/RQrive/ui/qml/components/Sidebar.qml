import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Rectangle {
    id: root
    property string currentPage: "downloads"
    signal navigate(string page)

    color: Theme.colors.sidebar
    border.width: 0
    Behavior on color { ColorAnimation { duration: Theme.animationsEnabled ? 180 : 0; easing.type: Easing.InOutQuad } }

    Rectangle {
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        width: Theme.borders.width
        color: Theme.colors.border
        Behavior on color { ColorAnimation { duration: Theme.animationsEnabled ? 180 : 0; easing.type: Easing.InOutQuad } }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 12
        spacing: 6

        RowLayout {
            Layout.fillWidth: true
            Layout.leftMargin: 6
            Layout.topMargin: 6
            Layout.bottomMargin: 12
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
            ColumnLayout {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                spacing: 0
                Text {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    text: "RQrive"
                    color: Theme.colors.sidebarForeground
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.typography.h2
                    font.weight: Theme.typography.weightBold
                    elide: Text.ElideRight
                }
                Text {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    text: "Google Drive downloads"
                    color: Theme.colors.mutedForeground
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.typography.xs
                    elide: Text.ElideRight
                }
            }
        }

        NavItem {
            Layout.fillWidth: true
            visible: Settings.splitDownloadsPage
            iconName: "plus"
            label: "Add Download"
            active: root.currentPage === "add-download"
            onClicked: root.navigate("add-download")
        }
        NavItem {
            Layout.fillWidth: true
            iconName: "download"
            label: "Downloads"
            active: root.currentPage === "downloads"
            badgeText: Downloads.activeCount > 0 ? String(Downloads.activeCount) : ""
            onClicked: root.navigate("downloads")
        }
        Item { Layout.fillHeight: true }

        Rectangle {
            id: accountButton
            objectName: "accountMenuButton"
            Layout.fillWidth: true
            visible: Accounts.hasAccounts
            implicitHeight: accountButtonRow.implicitHeight + 20
            radius: Theme.radii.lg
            color: accountButtonMouse.containsMouse || accountPopup.visible
                   ? Theme.colors.accent
                   : Theme.colors.background
            border.width: Theme.borders.width
            border.color: Accounts.needsReauthCount > 0
                          ? Qt.rgba(Theme.colors.warning.r, Theme.colors.warning.g,
                                    Theme.colors.warning.b, 0.55)
                          : (root.currentPage === "accounts"
                             ? Theme.colors.primary
                             : Theme.colors.border)
            Behavior on color { ColorAnimation { duration: Theme.animationsEnabled ? 100 : 0 } }

            RowLayout {
                id: accountButtonRow
                anchors.fill: parent
                anchors.margins: 10
                spacing: 10

                Avatar {
                    size: 32
                    email: Accounts.defaultAccountInfo.email || ""
                    initials: Accounts.defaultAccountInfo.initials || ""
                    hue: Accounts.defaultAccountInfo.hue || 220
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    spacing: 0

                    Text {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        text: Accounts.defaultAccountInfo.displayName
                              || Accounts.defaultAccountEmail
                        color: Theme.colors.foreground
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.typography.sm
                        font.weight: Theme.typography.weightMedium
                        elide: Text.ElideRight
                    }
                    Text {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        text: Accounts.needsReauthCount > 0
                              ? "Accounts - sign-in needed"
                              : "Default account"
                        color: Accounts.needsReauthCount > 0
                               ? Theme.colors.warning
                               : Theme.colors.mutedForeground
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.typography.xs
                        elide: Text.ElideRight
                    }
                }
                AppBadge {
                    visible: Accounts.needsReauthCount > 0
                    text: String(Accounts.needsReauthCount) + "!"
                    tone: "warning"
                }
                AppIcon {
                    name: accountPopup.visible ? "chevron-down" : "chevron-right"
                    size: 14
                    color: Theme.colors.mutedForeground
                }
            }

            MouseArea {
                id: accountButtonMouse
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: {
                    if (accountPopup.visible) accountPopup.close()
                    else accountPopup.open()
                }
            }
            Accessible.role: Accessible.Button
            Accessible.name: "Accounts menu"
        }

        NavItem {
            Layout.fillWidth: true
            iconName: "settings"
            label: "Settings"
            active: root.currentPage === "settings"
            onClicked: root.navigate("settings")
        }

        Text {
            Layout.fillWidth: true
            Layout.topMargin: 2
            Layout.bottomMargin: 2
            horizontalAlignment: Text.AlignHCenter
            text: "v" + App.version
            color: Theme.colors.mutedForeground
            font.family: Theme.monoFontFamily
            font.pixelSize: Theme.typography.xs
        }
    }

    Connections {
        target: Accounts
        function onHasAccountsChanged() {
            if (!Accounts.hasAccounts) accountPopup.close()
        }
    }

    QtObject {
        id: accountMenuActions

        function close() {
            accountPopup.close()
        }
        function add() {
            accountPopup.close()
            Login.openAdd()
        }
        function manage() {
            accountPopup.close()
            root.navigate("accounts")
        }
    }

    Popup {
        id: accountPopup
        objectName: "accountMenuPopup"
        parent: root
        width: 340
        padding: 10
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        x: root.width + 8
        y: {
            var buttonPos = accountButton.mapToItem(root, 0, 0)
            var popupHeight = implicitHeight > 0 ? implicitHeight : height
            var preferred = buttonPos.y + accountButton.height - popupHeight
            return Math.max(12, Math.min(root.height - popupHeight - 12, preferred))
        }

        background: Rectangle {
            radius: Theme.radii.lg
            color: Theme.colors.popover
            border.width: Theme.borders.width
            border.color: Theme.colors.border
        }

        contentItem: ColumnLayout {
            width: accountPopup.availableWidth
            spacing: 8

            RowLayout {
                Layout.fillWidth: true
                spacing: 8

                Text {
                    text: "Accounts"
                    color: Theme.colors.foreground
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.typography.body
                    font.weight: Theme.typography.weightSemibold
                }
                AppBadge {
                    visible: Accounts.accountCount > 0
                    text: String(Accounts.accountCount)
                    tone: "neutral"
                }
                Item { Layout.fillWidth: true }
                AppButton {
                    variant: "outline"
                    size: "sm"
                    iconName: "plus"
                    text: "Add"
                    onClicked: accountMenuActions.add()
                }
            }

            ListView {
                id: accountMenuList
                Layout.fillWidth: true
                Layout.preferredHeight: Math.min(
                                            240,
                                            Math.max(52, Accounts.accountOptions.length * 52))
                property var menuActions: accountMenuActions
                clip: true
                spacing: 2
                model: Accounts.accountOptions
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

                delegate: Rectangle {
                    id: popupAccountRow
                    required property var modelData
                    property var menuActions: ListView.view ? ListView.view.menuActions : null
                    width: ListView.view ? ListView.view.width : accountPopup.availableWidth
                    height: 50
                    radius: Theme.radii.md
                    color: popupRowMouse.containsMouse ? Theme.colors.accent : "transparent"
                    border.width: modelData.isDefault === true ? 1 : 0
                    border.color: Theme.colors.border

                    RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: 8
                        anchors.rightMargin: 8
                        spacing: 8

                        Avatar {
                            size: 28
                            name: popupAccountRow.modelData.displayName || ""
                            email: popupAccountRow.modelData.email || ""
                            initials: popupAccountRow.modelData.initials || ""
                            hue: popupAccountRow.modelData.hue || 220
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 0

                            Text {
                                Layout.fillWidth: true
                                text: popupAccountRow.modelData.displayName
                                      || popupAccountRow.modelData.email || ""
                                color: Theme.colors.foreground
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.typography.sm
                                font.weight: Theme.typography.weightMedium
                                elide: Text.ElideRight
                            }
                            Text {
                                Layout.fillWidth: true
                                text: popupAccountRow.modelData.email || ""
                                color: Theme.colors.mutedForeground
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.typography.xs
                                elide: Text.ElideMiddle
                            }
                        }
                        AppBadge {
                            visible: popupAccountRow.modelData.needsReauth === true
                            text: "Sign-in needed"
                            tone: "warning"
                        }
                        AppBadge {
                            visible: popupAccountRow.modelData.isDefault === true
                            text: "Default"
                            tone: "primary"
                        }
                        AppIcon {
                            visible: popupAccountRow.modelData.isDefault === true
                            name: "check"
                            size: 14
                            color: Theme.colors.primary
                        }
                    }

                    MouseArea {
                        id: popupRowMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: {
                            if (popupAccountRow.modelData.isDefault !== true)
                                Accounts.setDefault(popupAccountRow.modelData.accountId)
                            if (popupAccountRow.menuActions)
                                popupAccountRow.menuActions.close()
                        }
                    }
                }
            }

            Rectangle {
                Layout.fillWidth: true
                height: 1
                color: Theme.colors.border
            }

            NavItem {
                Layout.fillWidth: true
                iconName: "user"
                label: "Manage accounts"
                active: root.currentPage === "accounts"
                onClicked: accountMenuActions.manage()
            }
        }
    }
}
