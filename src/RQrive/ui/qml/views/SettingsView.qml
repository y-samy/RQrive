import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs
import "../components"

Item {
    id: root
    Layout.fillWidth: true
    Layout.fillHeight: true
    readonly property bool folderDedupAvailable: Settings.driveFolderShortcutMode === "follow"
    readonly property bool showUrlFormats: Settings.driveFolderShortcutMode === "as_url"
                                           || Settings.driveFileShortcutMode === "as_url"
    readonly property bool fileShortcutActive: Settings.fileDedupMode === "shortcut"
    readonly property bool folderShortcutActive: root.folderDedupAvailable
                                                && Settings.folderDedupMode === "shortcut"
    readonly property bool showFileShortcutKind: Settings.isWindows && root.fileShortcutActive
    readonly property bool showFolderShortcutKind: Settings.isWindows && root.folderShortcutActive
    property string settingsTransferMessage: ""

    function effectiveShortcutKind(kind) {
        if (Settings.isWindows && !Settings.symlinkAvailable && kind === "symlink_fallback")
            return "lnk"
        return kind
    }

    component SectionLabel: Text {
        color: Theme.colors.foreground
        font.family: Theme.fontFamily
        font.pixelSize: Theme.typography.h2
        font.weight: Theme.typography.weightSemibold
    }

    component FieldLabel: Text {
        color: Theme.colors.foreground
        font.family: Theme.fontFamily
        font.pixelSize: Theme.typography.sm
        font.weight: Theme.typography.weightMedium
    }

    component FieldHint: Text {
        Layout.minimumWidth: 0
        color: Theme.colors.mutedForeground
        font.family: Theme.fontFamily
        font.pixelSize: Theme.typography.xs
        wrapMode: Text.WordWrap
        lineHeight: 1.25
    }

    function applyFolder() {
        var stored = Settings.setDownloadDir(folderField.text)
        if (stored) {
            folderField.text = Settings.downloadDir
            folderField.invalid = false
        } else {
            folderField.invalid = true
        }
    }

    Flickable {
        id: flick
        anchors.fill: parent
        clip: true
        contentWidth: width
        contentHeight: contentColumn.implicitHeight + 48
        boundsBehavior: Flickable.StopAtBounds
        maximumFlickVelocity: 4200
        flickDeceleration: 2400
        ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

        WheelHandler {
            target: null
            acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
            onWheel: function(event) {
                var maxY = Math.max(0, flick.contentHeight - flick.height)
                if (maxY <= 0)
                    return
                var delta = event.pixelDelta.y !== 0
                            ? event.pixelDelta.y * 1.4
                            : event.angleDelta.y * 0.9
                flick.contentY = Math.max(0, Math.min(maxY, flick.contentY - delta))
                event.accepted = true
            }
        }

        ColumnLayout {
            id: contentColumn
            x: 24
            y: 24
            width: flick.width - 48
            spacing: 16

            RowLayout {
                Layout.fillWidth: true
                spacing: 12

                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    spacing: 2

                    Text {
                        text: "Settings"
                        color: Theme.colors.foreground
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.typography.display
                        font.weight: Theme.typography.weightSemibold
                    }
                    Text {
                        text: "Default Download Settings"
                        color: Theme.colors.mutedForeground
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.typography.sm
                    }
                }
                AppButton {
                    variant: "outline"
                    size: "sm"
                    iconName: "download"
                    text: "Export settings"
                    onClicked: exportSettingsDialog.open()
                }
                AppButton {
                    variant: "outline"
                    size: "sm"
                    iconName: "arrow-up"
                    text: "Import settings"
                    onClicked: importSettingsDialog.open()
                }
                AppButton {
                    objectName: "resetAllSettingsButton"
                    variant: "outline"
                    size: "sm"
                    iconName: "refresh"
                    text: "Reset all to defaults"
                    onClicked: {
                        Settings.resetAllSettings()
                        Theme.setTheme(Theme.defaultThemeId)
                        Theme.setMode("system")
                        Theme.setDensity("comfortable")
                    }
                    ToolTip.visible: hovered
                    ToolTip.text: "Reset all settings to application defaults"
                }
            }

            Text {
                visible: root.settingsTransferMessage !== ""
                Layout.fillWidth: true
                text: root.settingsTransferMessage
                color: Theme.colors.mutedForeground
                font.family: Theme.fontFamily
                font.pixelSize: Theme.typography.xs
                wrapMode: Text.WordWrap
            }

            // ------------------------------------------------------ Downloads
            AppCard {
                Layout.fillWidth: true
                implicitHeight: downloadColumn.implicitHeight + 32
                padding: 16

                ColumnLayout {
                    id: downloadColumn
                    anchors.fill: parent
                    spacing: 14

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 12

                        AppIcon {
                            name: "download"
                            size: 18
                            color: Theme.colors.mutedForeground
                        }
                        SectionLabel { text: "Default Download Settings" }
                        Item { Layout.fillWidth: true }
                    }

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 6

                        Item {
                            Layout.fillWidth: true
                            implicitHeight: 28
                            property bool checked: Settings.confirmExitRunningDownloads
                            RowLayout {
                                anchors.fill: parent
                                spacing: 9
                                Rectangle {
                                    width: 20; height: 20; radius: Theme.radii.sm
                                    color: parent.parent.checked ? Theme.colors.primary : Theme.colors.background
                                    border.color: parent.parent.checked ? Theme.colors.primary : Theme.colors.border
                                    border.width: 1
                                    Text {
                                        anchors.centerIn: parent
                                        text: "✓"
                                        visible: parent.parent.parent.checked
                                        color: Theme.colors.primaryForeground
                                        font.pixelSize: 14
                                    }
                                }
                                Text {
                                    text: "Confirm when exiting while downloads are running"
                                    color: Theme.colors.foreground
                                    font.family: Theme.fontFamily
                                    font.pixelSize: Theme.typography.sm
                                }
                                Item { Layout.fillWidth: true }
                            }
                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                onClicked: Settings.setConfirmExitRunningDownloads(!parent.checked)
                            }
                        }
                        ColumnLayout {
                            visible: !Settings.confirmExitRunningDownloads
                            spacing: 2
                            RadioButton {
                                text: "Pause running downloads on exit"
                                checked: Settings.exitRunningDownloadAction === "pause"
                                onClicked: Settings.setExitRunningDownloadAction("pause")
                            }
                            RadioButton {
                                text: "Cancel running downloads on exit"
                                checked: Settings.exitRunningDownloadAction === "cancel"
                                onClicked: Settings.setExitRunningDownloadAction("cancel")
                            }
                        }

                        FieldLabel { text: "Download folder" }
                        FieldHint {
                            Layout.fillWidth: true
                            text: "Used as the default destination for new downloads. Each download can override it directly. (All settings on this page are defaults.)"
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            Layout.topMargin: 2
                            spacing: 8

                            AppTextField {
                                id: folderField
                                Layout.fillWidth: true
                                leadingIcon: "folder"
                                text: Settings.downloadDir
                                placeholderText: "Choose a folder"
                                onTextEdited: invalid = false
                                onAccepted: root.applyFolder()
                            }
                            AppButton {
                                variant: "outline"
                                iconName: "folder-open"
                                text: "Browse"
                                onClicked: folderDialog.open()
                            }
                            AppButton {
                                text: "Save"
                                iconName: "check"
                                enabled: folderField.text.trim() !== ""
                                         && folderField.text.trim() !== Settings.downloadDir
                                onClicked: root.applyFolder()
                            }
                        }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        height: 1
                        color: Theme.colors.border
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 12

                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            spacing: 3
                            FieldLabel { text: "Simultaneous downloads" }
                            FieldHint {
                                Layout.fillWidth: true
                                text: "Maximum number of files or folders downloaded at the same time (1-8)."
                            }
                        }
                        RowLayout {
                            spacing: 6

                            AppButton {
                                variant: "outline"
                                size: "sm"
                                iconName: "minus"
                                implicitWidth: 30
                                enabled: Settings.concurrency > Settings.minConcurrency
                                onClicked: Settings.setConcurrency(Settings.concurrency - 1)
                            }
                            Text {
                                Layout.preferredWidth: 28
                                horizontalAlignment: Text.AlignHCenter
                                text: String(Settings.concurrency)
                                color: Theme.colors.foreground
                                font.family: Theme.monoFontFamily
                                font.pixelSize: Theme.typography.body
                                font.weight: Theme.typography.weightSemibold
                            }
                            AppButton {
                                variant: "outline"
                                size: "sm"
                                iconName: "plus"
                                implicitWidth: 30
                                enabled: Settings.concurrency < Settings.maxConcurrency
                                onClicked: Settings.setConcurrency(Settings.concurrency + 1)
                            }
                        }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        height: 1
                        color: Theme.colors.border
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 12

                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            spacing: 3
                            FieldLabel { text: "Collision policy" }
                            FieldHint {
                                Layout.fillWidth: true
                                text: "What to do when a file with the same name already exists at the destination."
                            }
                        }
                        SegmentedControl {
                            options: [
                                { value: "rename", label: "Rename" },
                                { value: "overwrite", label: "Overwrite" },
                                { value: "skip", label: "Skip" }
                            ]
                            value: Settings.collisionPolicy
                            onSelected: function(selected) { Settings.setCollisionPolicy(selected) }
                        }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        height: 1
                        color: Theme.colors.border
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 12

                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            spacing: 3
                            FieldLabel { text: "Downloads page layout" }
                            FieldHint {
                                Layout.fillWidth: true
                                text: "Show Add Download at the top of the Downloads page, or split them into two separate pages in the sidebar."
                            }
                        }
                        SegmentedControl {
                            options: [
                                { value: "combined", label: "Combined" },
                                { value: "split", label: "Split" }
                            ]
                            value: Settings.splitDownloadsPage ? "split" : "combined"
                            onSelected: function(selected) {
                                Settings.setSplitDownloadsPage(selected === "split")
                            }
                        }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        height: 1
                        color: Theme.colors.border
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 12

                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            spacing: 3
                            FieldLabel { text: "Drive Folder Shortcuts" }
                            FieldHint {
                                Layout.fillWidth: true
                                text: "Choose how Google Drive folder shortcuts are handled: follow the target folder, save absolute Drive URL shortcut files, or ignore them."
                            }
                        }
                        SegmentedControl {
                            objectName: "driveFolderShortcutControl"
                            options: [
                                { value: "follow", label: "Follow" },
                                { value: "as_url", label: "As URL" },
                                { value: "ignore", label: "Ignore" }
                            ]
                            value: Settings.driveFolderShortcutMode
                            onSelected: function(selected) {
                                Settings.setDriveFolderShortcutMode(selected)
                            }
                        }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        height: 1
                        color: Theme.colors.border
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 12

                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            spacing: 3
                            FieldLabel { text: "Drive File Shortcuts" }
                            FieldHint {
                                Layout.fillWidth: true
                                text: "Choose how Google Drive file shortcuts are handled: follow the target file, save absolute Drive URL shortcut files, or ignore them."
                            }
                        }
                        SegmentedControl {
                            objectName: "driveFileShortcutControl"
                            options: [
                                { value: "follow", label: "Follow" },
                                { value: "as_url", label: "As URL" },
                                { value: "ignore", label: "Ignore" }
                            ]
                            value: Settings.driveFileShortcutMode
                            onSelected: function(selected) {
                                Settings.setDriveFileShortcutMode(selected)
                            }
                        }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        height: 1
                        color: Theme.colors.border
                        visible: root.showUrlFormats
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 12
                        visible: root.showUrlFormats

                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            spacing: 3
                            FieldLabel { text: "URL Shortcut Formats" }
                            FieldHint {
                                Layout.fillWidth: true
                                text: "Platform formats for Drive URL shortcuts. The current platform format is selected by default; keep at least one checked."
                            }
                        }
                        Flow {
                            Layout.preferredWidth: 360
                            Layout.minimumWidth: 0
                            spacing: 8
                            Repeater {
                                objectName: "settingsUrlShortcutFormatsRepeater"
                                model: Settings.urlShortcutFormatOptions
                                delegate: CheckBox {
                                    id: settingsFormatCheck
                                    property var formatOption: modelData
                                    objectName: "settingsUrlShortcutFormat_" + formatOption.value
                                    text: formatOption.label
                                    font.family: Theme.fontFamily
                                    font.pixelSize: Theme.typography.xs
                                    checked: Settings.urlShortcutFormats.indexOf(formatOption.value) >= 0
                                    contentItem: Text {
                                        leftPadding: settingsFormatCheck.indicator.width + settingsFormatCheck.spacing
                                        text: settingsFormatCheck.text
                                        font: settingsFormatCheck.font
                                        color: Theme.colors.foreground
                                        verticalAlignment: Text.AlignVCenter
                                    }
                                    onToggled: {
                                        Settings.setUrlShortcutFormat(formatOption.value, checked)
                                        checked = Qt.binding(function() {
                                            return Settings.urlShortcutFormats.indexOf(formatOption.value) >= 0
                                        })
                                    }
                                }
                            }
                        }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        height: 1
                        color: Theme.colors.border
                    }

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 6

                        FieldLabel { text: "File Deduplication" }
                        FieldHint {
                            Layout.fillWidth: true
                            text: "Repeated files are matched by content hash. The first copy downloads normally; later copies are copied, linked as a relative local shortcut, or hardlinked to it."
                        }
                        GridLayout {
                            Layout.fillWidth: true
                            Layout.topMargin: 2
                            columns: root.showFileShortcutKind
                                     && (settingsFileDedupCombo.implicitWidth + 12 + settingsFileShortcutKindCombo.implicitWidth) <= width
                                     ? 2 : 1
                            columnSpacing: 12
                            rowSpacing: 8

                            AppComboBox {
                                id: settingsFileDedupCombo
                                objectName: "fileDedupModeCombo"
                                Layout.fillWidth: true
                                Layout.preferredWidth: implicitWidth
                                Layout.minimumWidth: 160
                                model: Settings.fileDedupModeOptions
                                selectedValue: Settings.fileDedupMode
                                onValueActivated: function(value) { Settings.setFileDedupMode(value) }
                            }
                            AppComboBox {
                                id: settingsFileShortcutKindCombo
                                objectName: "fileDedupShortcutKindCombo"
                                visible: root.showFileShortcutKind
                                Layout.fillWidth: true
                                Layout.preferredWidth: implicitWidth
                                Layout.minimumWidth: 160
                                model: Settings.shortcutKindOptions
                                selectedValue: root.effectiveShortcutKind(Settings.fileDedupShortcutKind)
                                onPopupAboutToShow: Settings.refreshSymlinkAvailability()
                                onValueActivated: function(value) {
                                    Settings.setFileDedupShortcutKind(value)
                                }
                            }
                        }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        height: 1
                        color: Theme.colors.border
                        visible: root.folderDedupAvailable
                    }

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 6
                        visible: root.folderDedupAvailable

                        FieldLabel { text: "Folder Deduplication" }
                        FieldHint {
                            Layout.fillWidth: true
                            text: "Handle folders reached more than once through followed Drive Folder Shortcuts. File Deduplication + No Recursion keeps the first folder and does not recurse into duplicates."
                        }
                        GridLayout {
                            Layout.fillWidth: true
                            Layout.topMargin: 2
                            columns: root.showFolderShortcutKind
                                     && (settingsFolderDedupCombo.implicitWidth + 12 + settingsFolderShortcutKindCombo.implicitWidth) <= width
                                     ? 2 : 1
                            columnSpacing: 12
                            rowSpacing: 8

                            AppComboBox {
                                id: settingsFolderDedupCombo
                                objectName: "folderDedupModeCombo"
                                Layout.fillWidth: true
                                Layout.preferredWidth: implicitWidth
                                Layout.minimumWidth: 160
                                model: Settings.folderDedupModeOptions
                                selectedValue: Settings.folderDedupMode
                                onValueActivated: function(value) { Settings.setFolderDedupMode(value) }
                            }
                            AppComboBox {
                                id: settingsFolderShortcutKindCombo
                                objectName: "folderDedupShortcutKindCombo"
                                visible: root.showFolderShortcutKind
                                Layout.fillWidth: true
                                Layout.preferredWidth: implicitWidth
                                Layout.minimumWidth: 160
                                model: Settings.shortcutKindOptions
                                selectedValue: root.effectiveShortcutKind(Settings.folderDedupShortcutKind)
                                onPopupAboutToShow: Settings.refreshSymlinkAvailability()
                                onValueActivated: function(value) {
                                    Settings.setFolderDedupShortcutKind(value)
                                }
                            }
                        }
                    }
                }
            }

            // -------------------------------- Google Workspace File Export Formats
            AppCard {
                Layout.fillWidth: true
                implicitHeight: googleFilesColumn.implicitHeight + 32
                padding: 16

                ColumnLayout {
                    id: googleFilesColumn
                    anchors.fill: parent
                    spacing: 14

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 12

                        AppIcon {
                            name: "file"
                            size: 18
                            color: Theme.colors.mutedForeground
                        }
                        SectionLabel { text: "Google Workspace File Export Formats" }
                        Item { Layout.fillWidth: true }
                    }

                    FieldHint {
                        Layout.fillWidth: true
                        text: "Default export formats for Google Docs, Sheets, and Slides when downloaded through the Drive API."
                    }

                    GridLayout {
                        Layout.fillWidth: true
                        columns: 3
                        columnSpacing: 12
                        rowSpacing: 8

                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            Layout.minimumWidth: 160
                            spacing: 4
                            FieldLabel { text: "Google Docs" }
                            AppComboBox {
                                objectName: "gdocsExportCombo"
                                Layout.fillWidth: true
                                model: Settings.gdocsExportOptions
                                selectedValue: Settings.gdocsExportFormat
                                onValueActivated: function(value) { Settings.setGdocsExportFormat(value) }
                            }
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            Layout.minimumWidth: 160
                            spacing: 4
                            FieldLabel { text: "Google Sheets" }
                            AppComboBox {
                                objectName: "gsheetsExportCombo"
                                Layout.fillWidth: true
                                model: Settings.gsheetsExportOptions
                                selectedValue: Settings.gsheetsExportFormat
                                onValueActivated: function(value) { Settings.setGsheetsExportFormat(value) }
                            }
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            Layout.minimumWidth: 160
                            spacing: 4
                            FieldLabel { text: "Google Slides" }
                            AppComboBox {
                                objectName: "gslidesExportCombo"
                                Layout.fillWidth: true
                                model: Settings.gslidesExportOptions
                                selectedValue: Settings.gslidesExportFormat
                                onValueActivated: function(value) { Settings.setGslidesExportFormat(value) }
                            }
                        }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        height: 1
                        color: Theme.colors.border
                    }

                    Text {
                        visible: Settings.gdocsExportFormat !== "skip"
                        text: "Google Docs - Screenshot to PDF Fallback"
                        color: Theme.colors.foreground
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.typography.xs
                        font.weight: Theme.typography.weightSemibold
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 12
                        visible: Settings.gdocsExportFormat !== "skip"

                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            spacing: 3
                            FieldLabel { text: "Enable Browser-Backed Screenshot to PDF Fallback" }
                            FieldHint {
                                Layout.fillWidth: true
                                text: "Fallback for read-only Google Docs that block API export. Uses the bundled scrollgdoc.js renderer in QtWebEngine to capture pages into a PDF."
                            }
                        }
                        SegmentedControl {
                            objectName: "gdocsScreenshotFallbackControl"
                            options: [
                                { value: "off", label: "Off" },
                                { value: "on", label: "On" }
                            ]
                            value: Settings.gdocsScreenshotFallback ? "on" : "off"
                            onSelected: function(selected) {
                                Settings.setGdocsScreenshotFallback(selected === "on")
                            }
                        }
                    }

                    GridLayout {
                        Layout.fillWidth: true
                        visible: Settings.gdocsScreenshotFallback
                                 && Settings.gdocsExportFormat !== "skip"
                        columns: 2
                        columnSpacing: 16
                        rowSpacing: 8

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 10
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 2
                                FieldLabel { text: "Source quality" }
                                FieldHint {
                                    text: {
                                        var quality = Settings.gdocsScreenshotDpi
                                        var comp = Settings.gdocsScreenshotCompressionQuality
                                        var mult = (quality / 100.0) * (quality / 100.0)
                                        var dpi = 150 * quality / 100
                                        var pixels = (8.5 * dpi) * (11.0 * dpi)
                                        var q = Math.max(0.01, Math.min(1.0, comp / 100.0))
                                        var bpp = comp >= 99 ? 0.35 : (0.03 + 0.14 * q * q)
                                        var mb = (pixels * bpp) / (1024 * 1024)
                                        var multText = mult < 10 ? mult.toFixed(1) : String(Math.round(mult))
                                        var sizeText = mb < 1 ? (Math.round(mb * 1024) + " KB") : (mb.toFixed(1) + " MB")
                                        return quality + "% source quality (" + (quality * 5) + "% browser zoom). ~" + multText + "x pixel area (~" + sizeText + "/page est.)"
                                    }
                                }
                            }
                            RowLayout {
                                spacing: 6
                                AppButton {
                                    variant: "outline"
                                    size: "sm"
                                    iconName: "minus"
                                    implicitWidth: 30
                                    enabled: Settings.gdocsScreenshotDpi > 20
                                    onClicked: Settings.setGdocsScreenshotDpi(Math.max(20, Settings.gdocsScreenshotDpi - 10))
                                }
                                Text {
                                    Layout.preferredWidth: 44
                                    horizontalAlignment: Text.AlignHCenter
                                    text: Settings.gdocsScreenshotDpi + "%"
                                    color: Theme.colors.foreground
                                    font.family: Theme.monoFontFamily
                                    font.pixelSize: Theme.typography.sm
                                    font.weight: Theme.typography.weightSemibold
                                }
                                AppButton {
                                    variant: "outline"
                                    size: "sm"
                                    iconName: "plus"
                                    implicitWidth: 30
                                    enabled: Settings.gdocsScreenshotDpi < 200
                                    onClicked: Settings.setGdocsScreenshotDpi(Math.min(200, Settings.gdocsScreenshotDpi + 10))
                                }
                            }
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 10
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 2
                                FieldLabel { text: "Compression Quality" }
                                FieldHint { text: "Quality percent (100 = lossless PNG, lower = JPEG)." }
                            }
                            RowLayout {
                                spacing: 6
                                AppButton {
                                    variant: "outline"
                                    size: "sm"
                                    iconName: "minus"
                                    implicitWidth: 30
                                    enabled: Settings.gdocsScreenshotCompressionQuality > 1
                                    onClicked: Settings.setGdocsScreenshotCompression(Settings.gdocsScreenshotCompressionQuality - 5)
                                }
                                Text {
                                    Layout.preferredWidth: 44
                                    horizontalAlignment: Text.AlignHCenter
                                    text: Settings.gdocsScreenshotCompressionQuality + "%"
                                    color: Theme.colors.foreground
                                    font.family: Theme.monoFontFamily
                                    font.pixelSize: Theme.typography.sm
                                    font.weight: Theme.typography.weightSemibold
                                }
                                AppButton {
                                    variant: "outline"
                                    size: "sm"
                                    iconName: "plus"
                                    implicitWidth: 30
                                    enabled: Settings.gdocsScreenshotCompressionQuality < 100
                                    onClicked: Settings.setGdocsScreenshotCompression(Settings.gdocsScreenshotCompressionQuality + 5)
                                }
                            }
                        }
                    }
                }
            }

            // ----------------------------------------------------- Appearance
            AppCard {
                Layout.fillWidth: true
                implicitHeight: appearanceColumn.implicitHeight + 32
                padding: 16

                ColumnLayout {
                    id: appearanceColumn
                    anchors.fill: parent
                    spacing: 14

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 12

                        AppIcon {
                            name: "palette"
                            size: 18
                            color: Theme.colors.mutedForeground
                        }
                        SectionLabel { text: "Appearance" }
                        Item { Layout.fillWidth: true }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        height: 1
                        color: Theme.colors.border
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 12

                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            spacing: 3
                            FieldLabel { text: "Theme pack" }
                            FieldHint {
                                Layout.fillWidth: true
                                text: "Switch the design token palette and metrics across the entire app."
                            }
                        }
                        AppComboBox {
                            objectName: "themePackCombo"
                            labelRole: "name"
                            valueField: "id"
                            Layout.minimumWidth: 180
                            model: Theme.themes
                            selectedValue: Theme.themeId
                            onValueActivated: function(value) { Theme.setTheme(value) }
                        }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        height: 1
                        color: Theme.colors.border
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 12

                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            spacing: 3
                            FieldLabel { text: "Color mode" }
                            FieldHint {
                                Layout.fillWidth: true
                                text: "System follows the Windows light/dark setting automatically."
                            }
                        }
                        SegmentedControl {
                            options: [
                                { value: "light", label: "Light", icon: "sun" },
                                { value: "dark", label: "Dark", icon: "moon" },
                                { value: "system", label: "System", icon: "monitor" }
                            ]
                            value: Theme.mode
                            onSelected: function(selected) { Theme.setMode(selected) }
                        }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        height: 1
                        color: Theme.colors.border
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 12

                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            spacing: 3
                            FieldLabel { text: "Density" }
                            FieldHint {
                                Layout.fillWidth: true
                                text: "Comfortable controls are easy to hit; compact fits more rows on screen."
                            }
                        }
                        SegmentedControl {
                            options: [
                                { value: "comfortable", label: "Comfortable" },
                                { value: "compact", label: "Compact" }
                            ]
                            value: Theme.density
                            onSelected: function(selected) { Theme.setDensity(selected) }
                        }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        height: 1
                        color: Theme.colors.border
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 12

                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            spacing: 3
                            FieldLabel { text: "Hardware acceleration (GPU)" }
                            FieldHint {
                                Layout.fillWidth: true
                                text: "Use GPU acceleration when available for QtWebEngine and UI rendering. Falls back to CPU automatically if no GPU is accessible or after a startup crash. Restart required to apply."
                            }
                        }
                        SegmentedControl {
                            objectName: "hardwareAccelerationControl"
                            options: [
                                { value: "off", label: "Off" },
                                { value: "on", label: "On" }
                            ]
                            value: Settings.hardwareAcceleration ? "on" : "off"
                            onSelected: function(selected) {
                                Settings.setHardwareAcceleration(selected === "on")
                            }
                        }
                    }
                }
            }

            // ---------------------------------------------- Storage & security
            AppCard {
                Layout.fillWidth: true
                implicitHeight: storageColumn.implicitHeight + 32
                padding: 16

                ColumnLayout {
                    id: storageColumn
                    anchors.fill: parent
                    spacing: 14

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 12

                        AppIcon {
                            name: "hard-drive"
                            size: 18
                            color: Theme.colors.mutedForeground
                        }
                        SectionLabel { text: "Storage & security" }
                        Item { Layout.fillWidth: true }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 12

                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            spacing: 3
                            FieldLabel { text: "Credential backend" }
                            FieldHint {
                                Layout.fillWidth: true
                                text: "Where Google master tokens are kept. Tokens are never written to settings, metadata files, or logs."
                            }
                        }
                        AppBadge {
                            text: Accounts.credentialBackendLabel
                            tone: "success"
                        }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        height: 1
                        color: Theme.colors.border
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 12

                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            spacing: 3
                            FieldLabel { text: "App data folder" }
                            FieldHint {
                                Layout.fillWidth: true
                                text: Settings.appHome
                                elide: Text.ElideMiddle
                                wrapMode: Text.NoWrap
                            }
                        }
                        AppButton {
                            variant: "outline"
                            size: "sm"
                            iconName: "folder-open"
                            text: "Open"
                            onClicked: Settings.openAppHome()
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 12

                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            spacing: 3
                            FieldLabel { text: "Diagnostic logs" }
                            FieldHint {
                                Layout.fillWidth: true
                                text: Settings.logFile
                                elide: Text.ElideMiddle
                                wrapMode: Text.NoWrap
                            }
                        }
                        AppButton {
                            variant: "outline"
                            size: "sm"
                            iconName: "folder-open"
                            text: "Open"
                            onClicked: Settings.openLogsFolder()
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 12

                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            spacing: 3
                            FieldLabel { text: "Account metadata" }
                            FieldHint {
                                Layout.fillWidth: true
                                text: "accounts.json contains only non-secret fields (e-mail, display name, avatar URL, Android device ID, token status and timestamps). Legacy plaintext config.json files are ignored and never read."
                            }
                        }
                    }
                }
            }

            // ------------------------------------------------------------ About
            AppCard {
                Layout.fillWidth: true
                implicitHeight: aboutRow.implicitHeight + 32
                padding: 16

                RowLayout {
                    id: aboutRow
                    anchors.fill: parent
                    spacing: 12

                    Image {
                        Layout.preferredWidth: 36
                        Layout.preferredHeight: 36
                        source: Theme.resolvedMode === "dark"
                                ? "../assets/icons/app-dark.svg"
                                : "../assets/icons/app-light.svg"
                        sourceSize.width: 72
                        sourceSize.height: 72
                        fillMode: Image.PreserveAspectFit
                    }
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 2

                        Text {
                            text: "RQrive " + App.version
                            color: Theme.colors.foreground
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.typography.body
                            font.weight: Theme.typography.weightSemibold
                        }
                        Text {
                            text: "Powerful Google Drive Downloader - Python | QML | gpsoauth | keyring - Not affiliated with Google or other parties"
                            color: Theme.colors.mutedForeground
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.typography.xs
                        }
                    }
                    AppButton {
                        variant: "outline"
                        size: "sm"
                        iconName: "external-link"
                        text: "GitHub"
                        onClicked: App.openExternal("https://github.com/y-samy/RQrive")
                    }
                }
            }

            Item { Layout.fillWidth: true; Layout.preferredHeight: 8 }
        }
    }

    FolderDialog {
        id: folderDialog
        title: "Choose default download folder"
        onAccepted: {
            var path = selectedFolder.toString()
            if (path.indexOf("file:///") === 0) path = path.substring(8)
            folderField.text = decodeURIComponent(path)
            folderField.invalid = false
        }
    }

    FileDialog {
        id: exportSettingsDialog
        title: "Export RQrive settings"
        fileMode: FileDialog.SaveFile
        nameFilters: ["RQrive settings (*.json)"]
        defaultSuffix: "json"
        onAccepted: {
            var ok = Settings.exportSettings(selectedFile.toString())
            root.settingsTransferMessage = ok ? "Settings exported." : "Could not export settings."
        }
    }

    FileDialog {
        id: importSettingsDialog
        title: "Import RQrive settings"
        fileMode: FileDialog.OpenFile
        nameFilters: ["RQrive settings (*.json)", "JSON files (*.json)"]
        onAccepted: {
            var ok = Settings.importSettings(selectedFile.toString())
            root.settingsTransferMessage = ok ? "Settings imported." : "Could not import settings. Check that the file is valid RQrive JSON."
        }
    }

    Connections {
        target: Settings
        function onSettingsImported() { Theme.reloadSettings() }
        function onDownloadDirChanged() {
            folderField.text = Settings.downloadDir
            folderField.invalid = false
        }
    }
}
