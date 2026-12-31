import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs
import "../components"

Item {
    id: root
    Layout.fillWidth: true
    Layout.fillHeight: true

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 24
        spacing: 16

        RowLayout {
            Layout.fillWidth: true
            spacing: 12

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 2

                Text {
                    text: "Accounts"
                    color: Theme.colors.foreground
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.typography.display
                    font.weight: Theme.typography.weightSemibold
                }
                Text {
                    text: "All connected accounts are listed below. Choose which account is used by default for new downloads."
                    color: Theme.colors.mutedForeground
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.typography.sm
                }
                Text {
                    Layout.fillWidth: true
                    text: "The Revoke access button opens Google's device activity page, where RQrive appears registered as \"Android Device\" so you can revoke its access for an account. Revocation does not remove the account from this app; use Remove account to log out locally and delete its stored token even if you have not revoked access yet."
                    color: Theme.colors.mutedForeground
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.typography.xs
                    wrapMode: Text.WordWrap
                    lineHeight: 1.3
                }
            }
            AppButton {
                variant: "outline"
                text: "Revoke access"
                iconName: "external-link"
                onClicked: App.openExternal(Settings.deviceActivityUrl)
                ToolTip.visible: hovered
                ToolTip.text: "Open Google Account device activity to review or revoke this app's access"
            }
            AppButton {
                text: "Add account"
                iconName: "plus"
                onClicked: Login.openAdd()
            }
        }

        Rectangle {
            Layout.fillWidth: true
            visible: Accounts.hasNeedsReauth
            implicitHeight: reauthBanner.implicitHeight + 24
            radius: Theme.radii.lg
            color: Qt.rgba(Theme.colors.warning.r, Theme.colors.warning.g,
                           Theme.colors.warning.b, 0.12)
            border.width: 1
            border.color: Qt.rgba(Theme.colors.warning.r, Theme.colors.warning.g,
                                  Theme.colors.warning.b, 0.45)

            RowLayout {
                id: reauthBanner
                anchors.fill: parent
                anchors.margins: 12
                spacing: 10

                AppIcon {
                    name: "alert-triangle"
                    size: 18
                    color: Theme.colors.warning
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 2

                    Text {
                        Layout.fillWidth: true
                        text: Accounts.needsReauthCount === 1
                              ? "1 account needs to sign in again"
                              : Accounts.needsReauthCount + " accounts need to sign in again"
                        color: Theme.colors.foreground
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.typography.sm
                        font.weight: Theme.typography.weightSemibold
                    }
                    Text {
                        Layout.fillWidth: true
                        text: "Google rejected the stored access (for example after you revoked access or changed your password). Use Re-authenticate below to restore the account, or remove it. If you sign in with a different Google account, RQrive keeps them separate and the original account still needs sign-in."
                        color: Theme.colors.mutedForeground
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.typography.xs
                        wrapMode: Text.WordWrap
                        lineHeight: 1.25
                    }
                }
                AppButton {
                    variant: "outline"
                    size: "sm"
                    iconName: "external-link"
                    text: "Device activity"
                    onClicked: App.openExternal(Settings.deviceActivityUrl)
                }
            }
        }

        AppCard {
            Layout.fillWidth: true
            implicitHeight: securityRow.implicitHeight + 32
            padding: 16

            RowLayout {
                id: securityRow
                anchors.fill: parent
                spacing: 12

                Rectangle {
                    Layout.preferredWidth: 38
                    Layout.preferredHeight: 38
                    Layout.alignment: Qt.AlignTop
                    radius: Theme.radii.md
                    color: Qt.rgba(Theme.colors.success.r, Theme.colors.success.g,
                                   Theme.colors.success.b, 0.14)

                    AppIcon {
                        anchors.centerIn: parent
                        name: "shield"
                        size: 18
                        color: Theme.colors.success
                    }
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 3

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8

                        Text {
                            text: "Protected credential storage"
                            color: Theme.colors.foreground
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.typography.body
                            font.weight: Theme.typography.weightSemibold
                        }
                        AppBadge {
                            text: Accounts.credentialBackendLabel
                            tone: "success"
                        }
                    }
                    Text {
                        Layout.fillWidth: true
                        text: "Google master tokens are kept in the operating system's credential store via keyring (Windows Credential Manager, macOS Keychain, or Linux SecretService/KWallet, with a DPAPI-encrypted file fallback on Windows and a non-persistent session fallback). accounts.json only stores non-secret metadata like e-mail, avatar and token status - never tokens or passwords."
                        color: Theme.colors.mutedForeground
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.typography.xs
                        wrapMode: Text.WordWrap
                        lineHeight: 1.3
                    }
                    Text {
                        Layout.fillWidth: true
                        text: "Web login sessions are stored separately as per-account Qt WebEngine profiles under " + Settings.webProfilesDir + ". These profiles contain the browser cookies and site data used for read-only Google Docs capture. Removing a web session deletes that account's profile."
                        color: Theme.colors.mutedForeground
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.typography.xs
                        wrapMode: Text.WordWrap
                        lineHeight: 1.3
                        textFormat: Text.PlainText
                    }
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            visible: AccountsModel.accountCount > 0
            spacing: 8

            Text {
                text: "All accounts"
                color: Theme.colors.foreground
                font.family: Theme.fontFamily
                font.pixelSize: Theme.typography.h3
                font.weight: Theme.typography.weightSemibold
            }
            AppBadge {
                text: String(AccountsModel.accountCount)
                tone: "neutral"
            }
            Item { Layout.fillWidth: true }
            Text {
                text: "Click the selector or Set default on an account to choose the default for downloads."
                color: Theme.colors.mutedForeground
                font.family: Theme.fontFamily
                font.pixelSize: Theme.typography.xs
                elide: Text.ElideRight
                Layout.maximumWidth: 460
            }
        }

        AppCard {
            Layout.fillWidth: true
            Layout.fillHeight: true
            padding: 0
            visible: AccountsModel.accountCount === 0

            EmptyState {
                anchors.fill: parent
                iconName: "user"
                title: "No accounts connected"
                description: "Sign in with Google to add your first account."
                actionText: "Add account"
                onActionClicked: Login.openAdd()
            }
        }

        ListView {
            id: accountList
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.minimumWidth: 0
            Layout.preferredWidth: parent ? parent.width : 0
            Layout.maximumWidth: parent ? parent.width : 0
            visible: AccountsModel.accountCount > 0
            clip: true
            spacing: 10
            model: AccountsModel
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

            delegate: Rectangle {
                id: accountCard
                width: accountList.width
                implicitHeight: accountContent.implicitHeight + 32
                height: implicitHeight
                radius: Theme.radii.lg
                color: Theme.colors.card
                border.width: Theme.borders.width
                border.color: model.needsReauth
                              ? Qt.rgba(Theme.colors.warning.r, Theme.colors.warning.g,
                                        Theme.colors.warning.b, 0.55)
                              : (model.isDefault === true
                                 ? Theme.colors.primary
                                 : Theme.colors.border)

                ColumnLayout {
                    id: accountContent
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.margins: 16
                    spacing: 8

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 14

                        Rectangle {
                            Layout.alignment: Qt.AlignTop
                            Layout.topMargin: 12
                            width: 18
                            height: 18
                            radius: 9
                            color: model.isDefault === true
                                   ? Theme.colors.primary
                                   : "transparent"
                            border.width: 1
                            border.color: model.isDefault === true
                                          ? Theme.colors.primary
                                          : Theme.colors.input
                            opacity: model.isDefault === true ? 1.0 : 0.9

                            AppIcon {
                                anchors.centerIn: parent
                                visible: model.isDefault === true
                                name: "check"
                                size: 11
                                color: Theme.colors.primaryForeground
                            }
                            MouseArea {
                                anchors.fill: parent
                                anchors.margins: -6
                                hoverEnabled: true
                                enabled: model.isDefault !== true && model.isBusy !== true
                                cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
                                onClicked: Accounts.setDefault(model.accountId)
                                ToolTip.visible: containsMouse
                                ToolTip.text: model.isDefault === true
                                              ? "Default account for downloads"
                                              : "Set as default account for downloads"
                            }
                            Accessible.role: Accessible.RadioButton
                            Accessible.name: "Default account for downloads"
                            Accessible.checked: model.isDefault === true
                        }

                        Avatar {
                            Layout.alignment: Qt.AlignTop
                            size: 44
                            name: model.displayName
                            email: model.email
                            initials: model.initials
                            hue: model.avatarHue
                        }

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 4

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8

                                Text {
                                    Layout.fillWidth: true
                                    text: model.displayName
                                    color: Theme.colors.foreground
                                    font.family: Theme.fontFamily
                                    font.pixelSize: Theme.typography.h3
                                    font.weight: Theme.typography.weightSemibold
                                    elide: Text.ElideRight
                                }
                                AppBadge {
                                    visible: model.isDefault === true
                                    text: "Default"
                                    tone: "primary"
                                }
                                AppBadge {
                                    text: model.tokenLabel
                                    tone: model.tokenTone
                                    dot: model.isBusy === true
                                }
                            }

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 6

                                AppBadge {
                                    text: "Android"
                                    tone: model.needsReauth ? "warning" : "success"
                                }
                                AppBadge {
                                    text: model.hasWebCapability === true ? "Web" : "No web session"
                                    tone: model.hasWebCapability === true ? "success" : "neutral"
                                }
                                Item { Layout.fillWidth: true }
                            }

                            Text {
                                Layout.fillWidth: true
                                text: model.email
                                color: Theme.colors.mutedForeground
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.typography.sm
                                elide: Text.ElideRight
                            }

                            Text {
                                Layout.fillWidth: true
                                visible: (model.lastError || "") !== ""
                                text: model.lastError
                                color: model.needsReauth ? Theme.colors.warning : Theme.colors.destructive
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.typography.xs
                                wrapMode: Text.WordWrap
                                lineHeight: 1.25
                            }

                            Text {
                                Layout.fillWidth: true
                                text: "Android device ID  -  " + model.androidId
                                color: Theme.colors.mutedForeground
                                font.family: Theme.monoFontFamily
                                font.pixelSize: Theme.typography.xs
                                elide: Text.ElideMiddle
                            }
                        }

                        RowLayout {
                            Layout.alignment: Qt.AlignTop
                            spacing: 6

                            AppButton {
                                variant: "ghost"
                                size: "sm"
                                iconName: "lock"
                                implicitWidth: 32
                                enabled: model.isBusy !== true
                                onClicked: {
                                    revealMasterToken.email = model.email
                                    revealMasterToken.token = Accounts.revealMasterToken(model.accountId)
                                    if (revealMasterToken.token !== "")
                                        revealMasterToken.open()
                                }
                                ToolTip.visible: hovered
                                ToolTip.text: "Reveal this account's Android master token"
                            }
                            AppButton {
                                visible: model.hasWebCapability === true
                                variant: "ghost"
                                size: "sm"
                                iconName: "download"
                                implicitWidth: 32
                                onClicked: {
                                    exportCookiesDialog.accountId = model.accountId
                                    exportCookiesDialog.open()
                                }
                                ToolTip.visible: hovered
                                ToolTip.text: "Export this account's Web session as cookies.txt"
                            }

                            AppButton {
                                visible: model.needsReauth === true
                                variant: "primary"
                                size: "sm"
                                iconName: "refresh"
                                text: "Re-authenticate"
                                onClicked: Login.openReauth(model.accountId, model.email)
                            }
                            AppButton {
                                visible: model.needsReauth !== true
                                variant: "outline"
                                size: "sm"
                                iconName: "refresh"
                                text: model.isBusy ? "Refreshing..." : "Refresh"
                                enabled: model.isBusy !== true
                                onClicked: Accounts.refreshAccount(model.accountId)
                            }
                            AppButton {
                                visible: model.hasWebCapability !== true
                                variant: "outline"
                                size: "sm"
                                iconName: "external-link"
                                text: "Add web login"
                                enabled: model.isBusy !== true
                                onClicked: Login.openWebLogin(model.accountId, model.email)
                                ToolTip.visible: hovered
                                ToolTip.text: "Add a browser session for this account (used by read-only Google Docs capture)"
                            }
                            AppButton {
                                visible: model.hasWebCapability === true
                                variant: "outline"
                                size: "sm"
                                iconName: "refresh"
                                text: "Web login"
                                enabled: model.isBusy !== true
                                onClicked: Login.openWebLogin(model.accountId, model.email)
                                ToolTip.visible: hovered
                                ToolTip.text: "Update the saved browser session for this account"
                            }
                            AppButton {
                                visible: model.hasWebCapability === true
                                variant: "ghost"
                                size: "sm"
                                iconName: "x"
                                implicitWidth: 32
                                enabled: model.isBusy !== true
                                onClicked: Accounts.removeWebSession(model.accountId)
                                ToolTip.visible: hovered
                                ToolTip.text: "Remove the saved web login session for this account"
                            }
                            AppButton {
                                visible: model.isDefault !== true
                                variant: "outline"
                                size: "sm"
                                iconName: "check"
                                text: "Set default"
                                enabled: model.isBusy !== true
                                onClicked: Accounts.setDefault(model.accountId)
                                ToolTip.visible: hovered
                                ToolTip.text: "Use this account by default for new downloads"
                            }
                            AppButton {
                                variant: "ghost"
                                size: "sm"
                                iconName: "trash"
                                implicitWidth: 32
                                onClicked: {
                                    confirmRemove.accountId = model.accountId
                                    confirmRemove.email = model.email
                                    confirmRemove.open()
                                }
                                ToolTip.visible: hovered
                                ToolTip.text: "Remove account"
                            }
                        }
                    }
                }
            }
        }

        AppCard {
            Layout.fillWidth: true
            padding: 12
            implicitHeight: exportInfoText.implicitHeight + padding * 2

            RowLayout {
                anchors.fill: parent
                spacing: 10

                AppIcon {
                    name: "external-link"
                    size: 17
                    color: Theme.colors.primary
                }
                Text {
                    id: exportInfoText
                    Layout.fillWidth: true
                    textFormat: Text.RichText
                    text: "Exports let you deliberately copy an account's Android master token or save its web cookies for use outside the GUI with tools like <b>rqrive-cli</b> or <a href=\"https://github.com/yt-dlp/yt-dlp\">yt-dlp</a>."
                    color: Theme.colors.mutedForeground
                    linkColor: Theme.colors.primary
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.typography.xs
                    wrapMode: Text.WordWrap
                    onLinkActivated: function(link) { App.openExternal(link) }
                }
            }
        }
    }

    FileDialog {
        id: exportCookiesDialog
        property string accountId: ""
        title: "Export cookies.txt"
        fileMode: FileDialog.SaveFile
        nameFilters: ["Netscape cookies (*.txt)"]
        onAccepted: Accounts.exportCookies(accountId, selectedFile.toLocalFile())
    }

    Connections {
        target: Accounts
        function onCookiesExported(accountId, success, detail) {
            cookieExportStatus.title = success ? "Cookies exported" : "Cookie export failed"
            cookieExportStatus.description = success
                    ? "Saved this account's cookies to " + detail
                    : detail
            cookieExportStatus.open()
        }
    }

    AppDialog {
        id: cookieExportStatus
        title: "Cookie export"
        AppButton {
            Layout.alignment: Qt.AlignRight
            text: "Done"
            onClicked: cookieExportStatus.close()
        }
    }

    AppDialog {
        id: revealMasterToken
        objectName: "revealMasterTokenDialog"
        property string email: ""
        property string token: ""
        title: "Android master token"
        description: "Token for " + email + ". Anyone who obtains it may access this account with full permissions."

        AppTextField {
            Layout.fillWidth: true
            text: revealMasterToken.token
            readOnly: true
            selectByMouse: true
            font.family: Theme.monoFontFamily
        }
        RowLayout {
            Layout.fillWidth: true
            Item { Layout.fillWidth: true }
            AppButton {
                variant: "outline"
                iconName: "copy"
                text: "Copy token"
                onClicked: App.copyText(revealMasterToken.token)
            }
            AppButton {
                text: "Done"
                onClicked: revealMasterToken.close()
            }
        }
    }

    AppDialog {
        id: confirmRemove
        objectName: "confirmRemoveDialog"
        property string accountId: ""
        property string email: ""
        title: "Remove account locally?"
        description: (confirmRemove.email || "This account") + " will be removed from this device, deleting both its Android token and any saved Web session. Files already downloaded are kept."

        Rectangle {
            Layout.fillWidth: true
            implicitHeight: revokePrompt.implicitHeight + 20
            radius: Theme.radii.md
            color: Qt.rgba(Theme.colors.warning.r, Theme.colors.warning.g,
                           Theme.colors.warning.b, 0.12)
            border.width: 1
            border.color: Qt.rgba(Theme.colors.warning.r, Theme.colors.warning.g,
                                  Theme.colors.warning.b, 0.4)

            RowLayout {
                id: revokePrompt
                anchors.fill: parent
                anchors.margins: 10
                spacing: 8

                AppIcon {
                    Layout.alignment: Qt.AlignTop
                    name: "alert-triangle"
                    size: 16
                    color: Theme.colors.warning
                }
                Text {
                    Layout.fillWidth: true
                    text: "Removing the account here does not revoke RQrive's access in your Google Account. To actually revoke access, open Google Account device activity and remove the entry registered as \"Android Device\"."
                    color: Theme.colors.foreground
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.typography.xs
                    wrapMode: Text.WordWrap
                    lineHeight: 1.3
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 8

            AppButton {
                variant: "outline"
                size: "sm"
                iconName: "external-link"
                text: "Revoke on Google"
                onClicked: App.openExternal(Settings.deviceActivityUrl)
                ToolTip.visible: hovered
                ToolTip.text: "Open Google Account device activity to remove the \"Android Device\" entry"
            }
            Item { Layout.fillWidth: true }
            AppButton {
                variant: "outline"
                text: "Cancel"
                onClicked: confirmRemove.close()
            }
            AppButton {
                variant: "destructive"
                iconName: "trash"
                text: "Remove locally"
                onClicked: {
                    var id = confirmRemove.accountId
                    confirmRemove.close()
                    Accounts.removeAccount(id)
                }
            }
        }
    }
}
