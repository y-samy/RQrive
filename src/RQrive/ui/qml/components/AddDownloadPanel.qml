import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs
import "../components"

AppCard {
    id: root
    property bool fullPage: false
    property bool submitting: false
    property string localError: ""
    readonly property string sourceValidationError: Downloads.validateDriveInput(sourceField.text)
    readonly property bool sourceValid: root.sourceValidationError === ""
    property string driveFolderShortcutMode: Settings.driveFolderShortcutMode
    property string driveFileShortcutMode: Settings.driveFileShortcutMode
    property var urlShortcutFormats: Settings.urlShortcutFormats
    property string fileDedupMode: Settings.fileDedupMode
    property string fileDedupShortcutKind: Settings.fileDedupShortcutKind
    property string folderDedupMode: Settings.folderDedupMode
    property string folderDedupShortcutKind: Settings.folderDedupShortcutKind
    property string gdocsExportFormat: Settings.gdocsExportFormat
    property string gsheetsExportFormat: Settings.gsheetsExportFormat
    property string gslidesExportFormat: Settings.gslidesExportFormat
    property bool gdocsScreenshotFallback: Settings.gdocsScreenshotFallback
    property int gdocsScreenshotDpi: Settings.gdocsScreenshotDpi
    property int gdocsScreenshotCompressionQuality: Settings.gdocsScreenshotCompressionQuality
    property bool useSelection: false
    property var selectedPaths: []
    property var previewResult: ({})
    property bool explorerOpen: false
    property bool optionsExpanded: root.fullPage
    property var exploreInitialPaths: null
    property bool exploreKeepFolder: false
    property bool previewRefreshPending: false
    property bool previewRequested: false

    readonly property bool hasAccount: accountCombo.selectedValue !== ""
    readonly property var accountOptions: Accounts.accountOptions
    readonly property var policyOptions: [
        { value: "rename", label: "Rename (keep both)" },
        { value: "overwrite", label: "Overwrite" },
        { value: "skip", label: "Skip" }
    ]
    readonly property var fileDedupOptions: Settings.fileDedupModeOptions
    readonly property var folderDedupOptions: Settings.folderDedupModeOptions
    readonly property var shortcutKindOptions: Settings.shortcutKindOptions
    readonly property var urlShortcutFormatOptions: Settings.urlShortcutFormatOptions
    component OptionLabel: Text {
        Layout.minimumWidth: implicitWidth
        color: Theme.colors.mutedForeground
        font.family: Theme.fontFamily
        font.pixelSize: Theme.typography.xs
        font.weight: Theme.typography.weightMedium
    }

    readonly property bool folderDedupAvailable: root.driveFolderShortcutMode === "follow"
    readonly property bool showUrlFormats: root.driveFolderShortcutMode === "as_url"
                                           || root.driveFileShortcutMode === "as_url"
    readonly property bool fileShortcutActive: root.fileDedupMode === "shortcut"
    readonly property bool folderShortcutActive: root.folderDedupAvailable
                                                && root.folderDedupMode === "shortcut"
    readonly property bool showFileShortcutKind: Settings.isWindows && root.fileShortcutActive
    readonly property bool showFolderShortcutKind: Settings.isWindows && root.folderShortcutActive

    function effectiveShortcutKind(kind) {
        if (Settings.isWindows && !Settings.symlinkAvailable && kind === "symlink_fallback")
            return "lnk"
        return kind
    }
    readonly property bool canNavigateDestinationUp: {
        var raw = destinationBar.text.trim()
        if (!raw) return false
        var normalized = raw.replace(/[\\/]+$/, "")
        var lastSep = Math.max(normalized.lastIndexOf("\\"), normalized.lastIndexOf("/"))
        return lastSep > 0
    }

    readonly property bool optionsModified: {
        var destChanged = destinationBar.text.trim() !== String(Settings.downloadDir || "").trim()
        var policyChanged = policyCombo.selectedValue !== "" && policyCombo.selectedValue !== Settings.collisionPolicy
        var folderScChanged = root.driveFolderShortcutMode !== Settings.driveFolderShortcutMode
        var fileScChanged = root.driveFileShortcutMode !== Settings.driveFileShortcutMode
        var fileDedupChanged = root.fileDedupMode !== Settings.fileDedupMode
        var fileKindChanged = root.fileDedupShortcutKind !== Settings.fileDedupShortcutKind
        var folderDedupChanged = root.folderDedupMode !== Settings.folderDedupMode
        var folderKindChanged = root.folderDedupShortcutKind !== Settings.folderDedupShortcutKind
        var gdocsChanged = root.gdocsExportFormat !== Settings.gdocsExportFormat
        var gsheetsChanged = root.gsheetsExportFormat !== Settings.gsheetsExportFormat
        var gslidesChanged = root.gslidesExportFormat !== Settings.gslidesExportFormat
        var scFbChanged = root.gdocsScreenshotFallback !== Settings.gdocsScreenshotFallback
        var scDpiChanged = root.gdocsScreenshotDpi !== Settings.gdocsScreenshotDpi
        var scCompChanged = root.gdocsScreenshotCompressionQuality !== Settings.gdocsScreenshotCompressionQuality
        return destChanged || policyChanged || folderScChanged || fileScChanged
               || fileDedupChanged || fileKindChanged || folderDedupChanged || folderKindChanged
               || gdocsChanged || gsheetsChanged || gslidesChanged
               || scFbChanged || scDpiChanged || scCompChanged
    }

    function applyCurrentAsDefaults() {
        var dest = destinationBar.text.trim()
        if (dest)
            Settings.setDownloadDir(dest)
        if (policyCombo.selectedValue)
            Settings.setCollisionPolicy(policyCombo.selectedValue)
        Settings.setDriveFolderShortcutMode(root.driveFolderShortcutMode)
        Settings.setDriveFileShortcutMode(root.driveFileShortcutMode)
        Settings.setFileDedupMode(root.fileDedupMode)
        Settings.setFileDedupShortcutKind(root.fileDedupShortcutKind)
        Settings.setFolderDedupMode(root.folderDedupMode)
        Settings.setFolderDedupShortcutKind(root.folderDedupShortcutKind)
        Settings.setUrlShortcutFormats(root.urlShortcutFormats)
        Settings.setGdocsExportFormat(root.gdocsExportFormat)
        Settings.setGsheetsExportFormat(root.gsheetsExportFormat)
        Settings.setGslidesExportFormat(root.gslidesExportFormat)
        Settings.setGdocsScreenshotFallback(root.gdocsScreenshotFallback)
        Settings.setGdocsScreenshotDpi(root.gdocsScreenshotDpi)
        Settings.setGdocsScreenshotCompressionQuality(root.gdocsScreenshotCompressionQuality)
    }

    function revertOptionsToDefaults() {
        destinationBar.text = Settings.downloadDir
        destinationBar.invalid = false
        policyCombo.selectedValue = Settings.collisionPolicy
        policyCombo.syncIndex()
        root.driveFolderShortcutMode = Settings.driveFolderShortcutMode
        root.driveFileShortcutMode = Settings.driveFileShortcutMode
        root.urlShortcutFormats = Settings.urlShortcutFormats
        root.fileDedupMode = Settings.fileDedupMode
        root.fileDedupShortcutKind = Settings.fileDedupShortcutKind
        root.folderDedupMode = Settings.folderDedupMode
        root.folderDedupShortcutKind = Settings.folderDedupShortcutKind
        root.gdocsExportFormat = Settings.gdocsExportFormat
        root.gsheetsExportFormat = Settings.gsheetsExportFormat
        root.gslidesExportFormat = Settings.gslidesExportFormat
        root.gdocsScreenshotFallback = Settings.gdocsScreenshotFallback
        root.gdocsScreenshotDpi = Settings.gdocsScreenshotDpi
        root.gdocsScreenshotCompressionQuality = Settings.gdocsScreenshotCompressionQuality
        fileDedupCombo.syncIndex()
        fileShortcutKindCombo.syncIndex()
        folderDedupCombo.syncIndex()
        folderShortcutKindCombo.syncIndex()
        gdocsCombo.syncIndex()
        gsheetsCombo.syncIndex()
        gslidesCombo.syncIndex()
        root.refreshPreviewForOptions()
    }

    padding: 14
    implicitHeight: formColumn.implicitHeight + padding * 2

    function invalidatePreview() {
        root.useSelection = false
        root.selectedPaths = []
        root.previewResult = ({})
        root.explorerOpen = false
        root.exploreInitialPaths = null
        root.exploreKeepFolder = false
        root.previewRefreshPending = false
        root.previewRequested = false
    }

    function startPreview(initialPaths, keepFolder) {
        if (!sourceField.text.trim() || !accountCombo.selectedValue) return false
        root.exploreInitialPaths = initialPaths
        root.exploreKeepFolder = keepFolder === true
        root.previewRequested = true
        if (Downloads.previewBusy) {
            root.previewRefreshPending = true
            return false
        }
        root.previewRefreshPending = false
        return Downloads.previewDownloadConfigured(
            sourceField.text,
            accountCombo.selectedValue,
            root.driveFolderShortcutMode,
            root.driveFileShortcutMode,
            root.urlShortcutFormats,
            root.fileDedupMode,
            root.fileDedupShortcutKind,
            root.folderDedupMode,
            root.folderDedupShortcutKind
        )
    }

    function refreshPreviewForOptions() {
        root.localError = ""
        if ((root.explorerOpen || root.previewRequested)
                && sourceField.text.trim() !== "" && accountCombo.selectedValue) {
            var paths = root.explorerOpen
                        ? inlineExplorer.selectedPathList()
                        : (root.useSelection ? root.selectedPaths : root.exploreInitialPaths)
            root.startPreview(paths, root.explorerOpen)
            return
        }
        root.invalidatePreview()
    }

    function syncAccountOptions(preferDefault) {
        var options = Accounts.accountOptions
        var current = accountCombo.selectedValue
        var hasCurrent = false
        var hasPreferred = false
        var preferred = Accounts.defaultAccountId
        for (var i = 0; i < options.length; i++) {
            if (options[i].value === current) hasCurrent = true
            if (options[i].value === preferred) hasPreferred = true
        }
        var next = current
        if (preferDefault && hasPreferred)
            next = preferred
        else if (!hasCurrent)
            next = hasPreferred ? preferred : (options.length > 0 ? options[0].value : "")
        accountCombo.selectedValue = next
        accountCombo.syncIndex()
    }

    function syncDefaults() {
        root.driveFolderShortcutMode = Settings.driveFolderShortcutMode
        root.driveFileShortcutMode = Settings.driveFileShortcutMode
        root.urlShortcutFormats = Settings.urlShortcutFormats
        root.fileDedupMode = Settings.fileDedupMode
        root.fileDedupShortcutKind = Settings.fileDedupShortcutKind
        root.folderDedupMode = Settings.folderDedupMode
        root.folderDedupShortcutKind = Settings.folderDedupShortcutKind
        if (!destinationBar.text) destinationBar.text = Settings.downloadDir
        root.syncAccountOptions(true)
        policyCombo.selectedValue = Settings.collisionPolicy
        policyCombo.syncIndex()
        fileDedupCombo.syncIndex()
        fileShortcutKindCombo.syncIndex()
        folderDedupCombo.syncIndex()
        folderShortcutKindCombo.syncIndex()
    }

    function navigateDestinationUp() {
        var raw = destinationBar.text.trim()
        if (!raw) return
        var normalized = raw.replace(/[\\/]+$/, "")
        var lastSep = Math.max(normalized.lastIndexOf("\\"), normalized.lastIndexOf("/"))
        if (lastSep <= 0) return
        var parent = normalized.substring(0, lastSep)
        // Keep drive root slash on Windows (e.g. "C:\")
        if (/^[A-Za-z]:$/.test(parent)) parent += "\\"
        destinationBar.text = parent
        destinationBar.invalid = false
        root.localError = ""
    }

    function explore() {
        root.localError = ""
        if (!root.sourceValid) {
            root.localError = root.sourceValidationError
            sourceField.invalid = true
            return
        }
        if (!accountCombo.selectedValue) {
            root.localError = "Add a Google account before exploring."
            return
        }
        var initial = root.explorerOpen
                      ? inlineExplorer.selectedPathList()
                      : (root.useSelection ? root.selectedPaths : null)
        root.startPreview(initial, root.explorerOpen)
    }

    function submit() {
        root.localError = ""
        if (!root.sourceValid) {
            root.localError = root.sourceValidationError
            sourceField.invalid = true
            sourceField.forceActiveFocus()
            return
        }
        if (!accountCombo.selectedValue) {
            root.localError = "Add a Google account before downloading."
            return
        }
        if (!destinationBar.text.trim()) {
            root.localError = "Choose a destination folder."
            destinationBar.invalid = true
            destinationBar.focusField()
            return
        }
        if (root.useSelection && root.selectedPaths.length === 0) {
            root.localError = "Select at least one file, or choose all files."
            return
        }
        root.submitting = true
        var ok = Downloads.addDownloadWithGoogleOptions(
            sourceField.text,
            accountCombo.selectedValue,
            destinationBar.text,
            policyCombo.selectedValue,
            root.driveFolderShortcutMode,
            root.driveFileShortcutMode,
            root.urlShortcutFormats,
            root.fileDedupMode,
            root.fileDedupShortcutKind,
            root.folderDedupMode,
            root.folderDedupShortcutKind,
            root.useSelection,
            root.selectedPaths,
            {
                gdocs_export_format: root.gdocsExportFormat,
                gsheets_export_format: root.gsheetsExportFormat,
                gslides_export_format: root.gslidesExportFormat,
                gdocs_screenshot_fallback: root.gdocsScreenshotFallback,
                gdocs_screenshot_dpi: root.gdocsScreenshotDpi,
                gdocs_screenshot_compression_quality: root.gdocsScreenshotCompressionQuality
            }
        )
        root.submitting = false
        if (!ok) {
            root.localError = Downloads.lastError || "Could not add the download."
            return
        }
        root.localError = ""
        sourceField.text = ""
        root.invalidatePreview()
    }

    Component.onCompleted: syncDefaults()

    Connections {
        target: Accounts
        function onAccountsChanged() {
            var previous = accountCombo.selectedValue
            root.syncAccountOptions(false)
            if (accountCombo.selectedValue !== previous)
                root.refreshPreviewForOptions()
        }
        function onDefaultAccountChanged() {
            var previous = accountCombo.selectedValue
            root.syncAccountOptions(true)
            if (accountCombo.selectedValue !== previous)
                root.refreshPreviewForOptions()
        }
    }

    Connections {
        target: Settings
        function onDownloadDirChanged() {
            destinationBar.text = Settings.downloadDir
        }
        function onCollisionPolicyChanged() {
            policyCombo.selectedValue = Settings.collisionPolicy
            policyCombo.syncIndex()
        }
        function onDriveFolderShortcutModeChanged() {
            root.driveFolderShortcutMode = Settings.driveFolderShortcutMode
        }
        function onDriveFileShortcutModeChanged() {
            root.driveFileShortcutMode = Settings.driveFileShortcutMode
        }
        function onUrlShortcutFormatsChanged() {
            root.urlShortcutFormats = Settings.urlShortcutFormats
        }
        function onFileDedupModeChanged() {
            root.fileDedupMode = Settings.fileDedupMode
            fileDedupCombo.syncIndex()
        }
        function onFileDedupShortcutKindChanged() {
            root.fileDedupShortcutKind = Settings.fileDedupShortcutKind
            fileShortcutKindCombo.syncIndex()
        }
        function onFolderDedupModeChanged() {
            root.folderDedupMode = Settings.folderDedupMode
            folderDedupCombo.syncIndex()
        }
        function onFolderDedupShortcutKindChanged() {
            root.folderDedupShortcutKind = Settings.folderDedupShortcutKind
            folderShortcutKindCombo.syncIndex()
        }
    }

    Connections {
        target: Downloads
        function onPreviewReady(result) {
            if (!root.visible || !root.previewRequested) return
            var initial = root.exploreInitialPaths
            var keepFolder = root.exploreKeepFolder
            var pending = root.previewRefreshPending
            root.exploreInitialPaths = null
            root.exploreKeepFolder = false
            root.previewRefreshPending = false
            root.previewRequested = false
            root.previewResult = result
            inlineExplorer.loadPreview(result, initial, keepFolder)
            root.explorerOpen = true
            if (pending) {
                root.startPreview(inlineExplorer.selectedPathList(), true)
            }
        }
        function onPreviewFailed(message) {
            if (!root.visible || !root.previewRequested) return
            root.exploreInitialPaths = null
            root.exploreKeepFolder = false
            root.previewRefreshPending = false
            root.previewRequested = false
            root.localError = message || "Could not explore this link."
        }
    }

    FolderDialog {
        id: folderDialog
        title: "Choose download folder"
        onAccepted: {
            var path = selectedFolder.toString()
            if (path.indexOf("file:///") === 0) path = path.substring(8)
            destinationBar.text = decodeURIComponent(path)
            destinationBar.invalid = false
            root.localError = ""
        }
    }

    ColumnLayout {
        id: formColumn
        anchors.fill: parent
        spacing: 10

        // Row 1: link + account + actions
        RowLayout {
            Layout.fillWidth: true
            spacing: 8

            AppTextField {
                id: sourceField
                objectName: "sourceField"
                Layout.fillWidth: true
                leadingIcon: "link"
                placeholderText: "Paste a Google Drive link or file ID..."
                onTextEdited: {
                    root.localError = ""
                    invalid = false
                    root.invalidatePreview()
                }
                onAccepted: root.submit()
            }
            AppComboBox {
                id: accountCombo
                objectName: "accountCombo"
                Layout.preferredWidth: 200
                model: root.accountOptions
                selectedValue: ""
                onValueActivated: function(value) {
                    selectedValue = value
                    root.refreshPreviewForOptions()
                }
            }
            AppButton {
                variant: "outline"
                iconName: "folder-open"
                text: Downloads.previewBusy ? "Inspecting..." : "Inspect"
                enabled: !root.submitting && !Downloads.previewBusy
                         && root.sourceValid && root.hasAccount
                onClicked: root.explore()
                ToolTip.visible: hovered
                ToolTip.text: "Inspect file details or browse a folder and choose files"
            }
            AppButton {
                text: "Download"
                iconName: "download"
                enabled: !root.submitting && Accounts.hasAccounts
                         && root.sourceValid
                onClicked: root.submit()
                ToolTip.visible: hovered
                               && (!Accounts.hasAccounts || !root.sourceValid)
                ToolTip.text: !Accounts.hasAccounts
                              ? "Add a Google account first"
                              : "Paste a valid Google Drive link or file ID"
            }
        }

        // Row 2: destination folder path bar with integrated up and browse icons
        PathBar {
            id: destinationBar
            Layout.fillWidth: true
            text: Settings.downloadDir
            placeholderText: "C:\\Users\\you\\Downloads"
            upEnabled: root.canNavigateDestinationUp
            onTextEdited: {
                root.localError = ""
                invalid = false
            }
            onUpRequested: root.navigateDestinationUp()
            onBrowseRequested: folderDialog.open()
        }

        // Accordion toggle for extra options in merged mode.
        Rectangle {
            objectName: "downloaderOptionsToggle"
            Layout.fillWidth: true
            visible: !root.fullPage
            implicitHeight: 34
            radius: Theme.radii.md
            color: optionsToggleHover.hovered ? Theme.colors.accent : "transparent"
            border.width: Theme.borders.width
            border.color: Theme.colors.border

            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 10
                anchors.rightMargin: 10
                spacing: 8

                AppIcon {
                    name: root.optionsExpanded ? "chevron-down" : "chevron-right"
                    size: 14
                    color: Theme.colors.mutedForeground
                }
                Text {
                    text: "Downloader Options"
                    color: Theme.colors.foreground
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.typography.xs
                    font.weight: Theme.typography.weightMedium
                }
                AppBadge {
                    visible: root.optionsModified
                    text: "Modified"
                    tone: "primary"
                }
                Item { Layout.fillWidth: true }
                Text {
                    text: root.optionsExpanded ? "Hide" : "Show"
                    color: Theme.colors.mutedForeground
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.typography.xs
                }
            }

            HoverHandler {
                id: optionsToggleHover
                cursorShape: Qt.PointingHandCursor
            }
            TapHandler {
                onTapped: root.optionsExpanded = !root.optionsExpanded
            }
        }

        // Row 3: options
        ColumnLayout {
            id: downloaderOptionsContent
            objectName: "downloaderOptionsContent"
            Layout.fillWidth: true
            visible: root.fullPage || root.optionsExpanded
            spacing: 10

            GridLayout {
                id: shortcutOptionsGrid
                Layout.fillWidth: true
                columns: 3
                columnSpacing: 12
                rowSpacing: 8

                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    Layout.minimumWidth: 150
                    spacing: 4
                    OptionLabel { id: policyLabel; text: "Collisions" }
                    AppComboBox {
                        id: policyCombo
                        Layout.fillWidth: true
                        Layout.minimumWidth: 140
                        model: root.policyOptions
                        selectedValue: Settings.collisionPolicy
                        onValueActivated: function(value) { selectedValue = value }
                    }
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    Layout.minimumWidth: 190
                    spacing: 4
                    OptionLabel { text: "Drive Folder Shortcuts" }
                    SegmentedControl {
                        objectName: "driveFolderShortcutControl"
                        Layout.fillWidth: true
                        expand: true
                        options: [
                            { value: "follow", label: "Follow" },
                            { value: "as_url", label: "As URL" },
                            { value: "ignore", label: "Ignore" }
                        ]
                        value: root.driveFolderShortcutMode
                        onSelected: function(selected) {
                            root.driveFolderShortcutMode = selected
                            root.refreshPreviewForOptions()
                        }
                    }
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    Layout.minimumWidth: 190
                    spacing: 4
                    OptionLabel { text: "Drive File Shortcuts" }
                    SegmentedControl {
                        objectName: "driveFileShortcutControl"
                        Layout.fillWidth: true
                        expand: true
                        options: [
                            { value: "follow", label: "Follow" },
                            { value: "as_url", label: "As URL" },
                            { value: "ignore", label: "Ignore" }
                        ]
                        value: root.driveFileShortcutMode
                        onSelected: function(selected) {
                            root.driveFileShortcutMode = selected
                            root.refreshPreviewForOptions()
                        }
                    }
                }
            }

            GridLayout {
                id: dedupOptionsGrid
                Layout.fillWidth: true
                columns: (root.folderDedupAvailable
                          && !root.showFileShortcutKind
                          && !root.showFolderShortcutKind) ? 2 : 1
                columnSpacing: 12
                rowSpacing: 8

                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    Layout.minimumWidth: 200
                    spacing: 4
                    OptionLabel { id: fileDedupLabel; text: "File Deduplication" }
                    GridLayout {
                        Layout.fillWidth: true
                        columns: root.showFileShortcutKind
                                 && (fileDedupCombo.implicitWidth + 8 + fileShortcutKindCombo.implicitWidth) <= width
                                 ? 2 : 1
                        columnSpacing: 8
                        rowSpacing: 8

                        AppComboBox {
                            id: fileDedupCombo
                            objectName: "fileDedupCombo"
                            Layout.fillWidth: true
                            Layout.preferredWidth: implicitWidth
                            Layout.minimumWidth: 120
                            model: root.fileDedupOptions
                            selectedValue: root.fileDedupMode
                            onValueActivated: function(value) {
                                root.fileDedupMode = value
                                root.refreshPreviewForOptions()
                            }
                        }

                        AppComboBox {
                            id: fileShortcutKindCombo
                            objectName: "fileDedupShortcutKindCombo"
                            visible: root.showFileShortcutKind
                            Layout.fillWidth: true
                            Layout.preferredWidth: implicitWidth
                            Layout.minimumWidth: 130
                            model: root.shortcutKindOptions
                            selectedValue: root.effectiveShortcutKind(root.fileDedupShortcutKind)
                            onPopupAboutToShow: Settings.refreshSymlinkAvailability()
                            onValueActivated: function(value) {
                                root.fileDedupShortcutKind = value
                                root.refreshPreviewForOptions()
                            }
                        }
                    }
                }

                ColumnLayout {
                    visible: root.folderDedupAvailable
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    Layout.minimumWidth: 200
                    spacing: 4
                    OptionLabel { id: folderDedupLabel; text: "Folder Deduplication" }
                    GridLayout {
                        Layout.fillWidth: true
                        columns: root.showFolderShortcutKind
                                 && (folderDedupCombo.implicitWidth + 8 + folderShortcutKindCombo.implicitWidth) <= width
                                 ? 2 : 1
                        columnSpacing: 8
                        rowSpacing: 8

                        AppComboBox {
                            id: folderDedupCombo
                            objectName: "folderDedupCombo"
                            Layout.fillWidth: true
                            Layout.preferredWidth: implicitWidth
                            Layout.minimumWidth: 150
                            model: root.folderDedupOptions
                            selectedValue: root.folderDedupMode
                            onValueActivated: function(value) {
                                root.folderDedupMode = value
                                root.refreshPreviewForOptions()
                            }
                        }

                        AppComboBox {
                            id: folderShortcutKindCombo
                            objectName: "folderDedupShortcutKindCombo"
                            visible: root.showFolderShortcutKind
                            Layout.fillWidth: true
                            Layout.preferredWidth: implicitWidth
                            Layout.minimumWidth: 130
                            model: root.shortcutKindOptions
                            selectedValue: root.effectiveShortcutKind(root.folderDedupShortcutKind)
                            onPopupAboutToShow: Settings.refreshSymlinkAvailability()
                            onValueActivated: function(value) {
                                root.folderDedupShortcutKind = value
                                root.refreshPreviewForOptions()
                            }
                        }
                    }
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 3
                visible: root.showUrlFormats

                Text {
                    text: "URL Shortcut Formats"
                    color: Theme.colors.mutedForeground
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.typography.xs
                    font.weight: Theme.typography.weightMedium
                }

                Flow {
                    Layout.fillWidth: true
                    spacing: 10

                    Repeater {
                        objectName: "addUrlShortcutFormatsRepeater"
                        model: root.urlShortcutFormatOptions
                        delegate: CheckBox {
                            id: urlFormatCheck
                            property var formatOption: modelData
                            objectName: "urlShortcutFormat_" + formatOption.value
                            text: formatOption.label
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.typography.xs
                            checked: root.urlShortcutFormats.indexOf(formatOption.value) >= 0
                            contentItem: Text {
                                leftPadding: urlFormatCheck.indicator.width + urlFormatCheck.spacing
                                text: urlFormatCheck.text
                                font: urlFormatCheck.font
                                color: Theme.colors.foreground
                                verticalAlignment: Text.AlignVCenter
                            }
                            onToggled: {
                                Settings.setUrlShortcutFormat(formatOption.value, checked)
                                root.urlShortcutFormats = Settings.urlShortcutFormats
                                checked = Qt.binding(function() {
                                    return root.urlShortcutFormats.indexOf(formatOption.value) >= 0
                                })
                                root.refreshPreviewForOptions()
                            }
                        }
                    }
                }

                Text {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    text: "Drive URL shortcuts use the absolute Drive URL; keep at least one format checked."
                    color: Theme.colors.mutedForeground
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.typography.xs
                    elide: Text.ElideRight
                }
            }
            Rectangle {
                Layout.fillWidth: true
                height: 1
                color: Theme.colors.border
            }

            // ---- Google Workspace File Export Formats sub-section ----
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 8

                Text {
                    text: "Google Workspace File Export Formats"
                    color: Theme.colors.foreground
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.typography.xs
                    font.weight: Theme.typography.weightSemibold
                }

                GridLayout {
                    Layout.fillWidth: true
                    columns: 3
                    columnSpacing: 12
                    rowSpacing: 8

                    ColumnLayout {
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        Layout.minimumWidth: 140
                        spacing: 4
                        OptionLabel { text: "Google Docs" }
                        AppComboBox {
                            id: gdocsCombo
                            objectName: "addGdocsExportCombo"
                            Layout.fillWidth: true
                            model: Settings.gdocsExportOptions
                            selectedValue: root.gdocsExportFormat
                            onValueActivated: function(value) { root.gdocsExportFormat = value }
                        }
                    }
                    ColumnLayout {
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        Layout.minimumWidth: 140
                        spacing: 4
                        OptionLabel { text: "Google Sheets" }
                        AppComboBox {
                            id: gsheetsCombo
                            objectName: "addGsheetsExportCombo"
                            Layout.fillWidth: true
                            model: Settings.gsheetsExportOptions
                            selectedValue: root.gsheetsExportFormat
                            onValueActivated: function(value) { root.gsheetsExportFormat = value }
                        }
                    }
                    ColumnLayout {
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        Layout.minimumWidth: 140
                        spacing: 4
                        OptionLabel { text: "Google Slides" }
                        AppComboBox {
                            id: gslidesCombo
                            objectName: "addGslidesExportCombo"
                            Layout.fillWidth: true
                            model: Settings.gslidesExportOptions
                            selectedValue: root.gslidesExportFormat
                            onValueActivated: function(value) { root.gslidesExportFormat = value }
                        }
                    }
                }
            }

            Rectangle {
                Layout.fillWidth: true
                height: 1
                color: Theme.colors.border
                visible: root.gdocsExportFormat !== "skip"
            }

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 8
                visible: root.gdocsExportFormat !== "skip"

                Text {
                    text: "Google Docs - Screenshot to PDF Fallback"
                    color: Theme.colors.foreground
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.typography.xs
                    font.weight: Theme.typography.weightSemibold
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 12

                    ColumnLayout {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        spacing: 3
                        OptionLabel { text: "Enable Browser-Backed Screenshot to PDF Fallback" }
                        Text {
                            Layout.fillWidth: true
                            text: "Fallback for read-only Google Docs that block API export. Uses the bundled scrollgdoc.js renderer in QtWebEngine to capture pages into a PDF."
                            color: Theme.colors.mutedForeground
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.typography.xs
                            wrapMode: Text.WordWrap
                        }
                    }
                    SegmentedControl {
                        objectName: "addGdocsScreenshotFallbackControl"
                        options: [
                            { value: "off", label: "Off" },
                            { value: "on", label: "On" }
                        ]
                        value: root.gdocsScreenshotFallback ? "on" : "off"
                        onSelected: function(selected) {
                            root.gdocsScreenshotFallback = selected === "on"
                        }
                    }
                }

                GridLayout {
                    Layout.fillWidth: true
                    visible: root.gdocsScreenshotFallback
                             && root.gdocsExportFormat !== "skip"
                    columns: 2
                    columnSpacing: 16
                    rowSpacing: 8

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 10
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 2
                            OptionLabel { text: "Source quality" }
                            Text {
                                Layout.fillWidth: true
                                color: Theme.colors.mutedForeground
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.typography.xs
                                wrapMode: Text.WordWrap
                                text: {
                                    var quality = root.gdocsScreenshotDpi
                                    var comp = root.gdocsScreenshotCompressionQuality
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
                                enabled: root.gdocsScreenshotDpi > 20
                                onClicked: root.gdocsScreenshotDpi = Math.max(20, root.gdocsScreenshotDpi - 10)
                            }
                            Text {
                                Layout.preferredWidth: 44
                                horizontalAlignment: Text.AlignHCenter
                                text: root.gdocsScreenshotDpi + "%"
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
                                enabled: root.gdocsScreenshotDpi < 200
                                onClicked: root.gdocsScreenshotDpi = Math.min(200, root.gdocsScreenshotDpi + 10)
                            }
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 10
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 2
                            OptionLabel { text: "Compression Quality" }
                            Text {
                                Layout.fillWidth: true
                                text: "Quality percent (100 = lossless PNG, lower = JPEG)."
                                color: Theme.colors.mutedForeground
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.typography.xs
                                wrapMode: Text.WordWrap
                            }
                        }
                        RowLayout {
                            spacing: 6
                            AppButton {
                                variant: "outline"
                                size: "sm"
                                iconName: "minus"
                                implicitWidth: 30
                                enabled: root.gdocsScreenshotCompressionQuality > 1
                                onClicked: root.gdocsScreenshotCompressionQuality = Math.max(1, root.gdocsScreenshotCompressionQuality - 5)
                            }
                            Text {
                                Layout.preferredWidth: 44
                                horizontalAlignment: Text.AlignHCenter
                                text: root.gdocsScreenshotCompressionQuality + "%"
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
                                enabled: root.gdocsScreenshotCompressionQuality < 100
                                onClicked: root.gdocsScreenshotCompressionQuality = Math.min(100, root.gdocsScreenshotCompressionQuality + 5)
                            }
                        }
                    }
                }

                Item { Layout.fillWidth: true }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 8

                Item { Layout.fillWidth: true }
                AppButton {
                    objectName: "revertDownloadOptionsButton"
                    variant: "ghost"
                    size: "sm"
                    iconName: "refresh"
                    text: "Revert changes"
                    enabled: root.optionsModified
                    onClicked: root.revertOptionsToDefaults()
                    ToolTip.visible: hovered
                    ToolTip.text: "Revert download options back to your saved defaults"
                }
                AppButton {
                    objectName: "setDownloadDefaultsButton"
                    variant: "outline"
                    size: "sm"
                    iconName: "check"
                    text: "Set as default"
                    enabled: root.optionsModified
                    onClicked: root.applyCurrentAsDefaults()
                    ToolTip.visible: hovered
                    ToolTip.text: "Save these options as the default for all future downloads"
                }
            }
        }

        // Selection summary bar
        Rectangle {
            Layout.fillWidth: true
            visible: root.useSelection && !root.explorerOpen
            implicitHeight: selectionRow.implicitHeight + 12
            radius: Theme.radii.md
            color: Theme.colors.muted
            border.width: Theme.borders.width
            border.color: Theme.colors.border

            RowLayout {
                id: selectionRow
                anchors.fill: parent
                anchors.margins: 6
                spacing: 8

                AppIcon {
                    name: "check"
                    size: 14
                    color: Theme.colors.primary
                }
                Text {
                    Layout.fillWidth: true
                    text: "Selected " + root.selectedPaths.length + " file(s) from the explored folder"
                    color: Theme.colors.foreground
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.typography.xs
                }
                AppButton {
                    variant: "ghost"
                    size: "sm"
                    text: "Change"
                    onClicked: root.explorerOpen = true
                }
                AppButton {
                    variant: "ghost"
                    size: "sm"
                    text: "All files"
                    onClicked: root.invalidatePreview()
                }
            }
        }

        // Inline folder explorer
        FolderExplorerPanel {
            id: inlineExplorer
            Layout.fillWidth: true
            visible: root.explorerOpen && root.previewResult
                     && root.previewResult.root && root.previewResult.root.isFolder === true
            maxListHeight: root.fullPage ? 420 : 220
            onConfirmed: function(paths) {
                root.selectedPaths = paths
                root.useSelection = true
                root.explorerOpen = false
                root.localError = ""
            }
            onClosed: root.explorerOpen = false
        }

        AppCard {
            Layout.fillWidth: true
            visible: root.explorerOpen && root.previewResult
                     && root.previewResult.root && root.previewResult.root.isFolder !== true
            padding: 12
            implicitHeight: fileInspectDetails.implicitHeight + padding * 2
            ColumnLayout {
                id: fileInspectDetails
                anchors.fill: parent
                spacing: 8
                RowLayout {
                    Layout.fillWidth: true
                    MimeIcon {
                        mimeType: String(root.previewResult.root
                                         ? root.previewResult.root.mimeType || "" : "")
                        size: 16
                        color: Theme.colors.primary
                    }
                    Text {
                        Layout.fillWidth: true
                        text: String(root.previewResult.root
                                     ? root.previewResult.root.name || "File details"
                                     : "File details")
                        color: Theme.colors.foreground
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.typography.sm
                        font.weight: Theme.typography.weightSemibold
                        elide: Text.ElideRight
                    }
                    AppButton {
                        variant: "ghost"
                        size: "sm"
                        iconName: "x"
                        onClicked: root.explorerOpen = false
                        ToolTip.visible: hovered
                        ToolTip.text: "Close inspection"
                    }
                }
                Text {
                    Layout.fillWidth: true
                    text: {
                        var info = root.previewResult.root || {}
                        var details = info.details || {}
                        var lines = ["Type: " + String(info.mimeType || "Unknown"),
                                     "Size: " + String(info.sizeText || "Unknown")]
                        if (details.owners && details.owners.length > 0) {
                            var ownerNames = []
                            for (var i = 0; i < details.owners.length; i++)
                                ownerNames.push(String(details.owners[i].displayName || details.owners[i].emailAddress || ""))
                            lines.push("Owner: " + ownerNames.join(", "))
                        }
                        if (details.createdTime) lines.push("Created: " + String(details.createdTime))
                        if (details.modifiedTime) lines.push("Modified: " + String(details.modifiedTime))
                        if (details.description) lines.push("Description: " + String(details.description))
                        if (details.shared === true) lines.push("Shared: Yes")
                        if (details.webViewLink) lines.push("Drive link: " + String(details.webViewLink))
                        return lines.join("\n")
                    }
                    color: Theme.colors.mutedForeground
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.typography.xs
                    wrapMode: Text.WordWrap
                }
                Repeater {
                    model: (root.previewResult.root && root.previewResult.root.details
                            && root.previewResult.root.details.permissions) || []
                    delegate: Text {
                        required property var modelData
                        Layout.fillWidth: true
                        text: {
                            var who = modelData.emailAddress || modelData.displayName
                                       || modelData.domain || modelData.type || "Permission"
                            return String(who) + " — " + String(modelData.role || "access")
                        }
                        color: Theme.colors.foreground
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.typography.xs
                        wrapMode: Text.WordWrap
                    }
                }
                Text {
                    Layout.fillWidth: true
                    visible: !(root.previewResult.root && root.previewResult.root.details
                               && root.previewResult.root.details.permissions
                               && root.previewResult.root.details.permissions.length > 0)
                    text: "No permission entries were returned for this file."
                    color: Theme.colors.mutedForeground
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.typography.xs
                }
            }
        }

        // Error bar
        Rectangle {
            Layout.fillWidth: true
            visible: root.localError !== ""
            implicitHeight: errorRow.implicitHeight + 12
            radius: Theme.radii.md
            color: Qt.rgba(Theme.colors.destructive.r, Theme.colors.destructive.g,
                           Theme.colors.destructive.b, 0.12)
            border.width: 1
            border.color: Qt.rgba(Theme.colors.destructive.r, Theme.colors.destructive.g,
                                  Theme.colors.destructive.b, 0.4)

            RowLayout {
                id: errorRow
                anchors.fill: parent
                anchors.margins: 6
                spacing: 8

                AppIcon {
                    name: "alert-circle"
                    size: 15
                    color: Theme.colors.destructive
                }
                Text {
                    Layout.fillWidth: true
                    text: root.localError
                    color: Theme.colors.destructive
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.typography.xs
                    wrapMode: Text.WordWrap
                }
            }
        }
    }
}
