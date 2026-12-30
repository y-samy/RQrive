import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "../components"

// Folder/file explorer used both before a download (pick which files to fetch)
// and while a download is active (review resolved contents and exclude
// pending files).  Non-traditional Google files are shown grayed out because
// they have no binary representation to download.
AppDialog {
    id: root
    title: "Explore contents"
    description: "Review the files resolved from this Google Drive link."

    signal confirmed(var paths)

    property bool selectionMode: false
    property string jobId: ""
    property var preview: ({})
    property var entries: []
    property var selected: ({})
    property int selectedCount: 0
    property string modeError: ""
    property string searchText: ""

    width: Math.min(760, Overlay.overlay ? Overlay.overlay.width - 48 : 760)
    showCloseButton: true

    readonly property bool allSelected: root.selectionMode
                                        && root.selectedCount === selectableCount()
    readonly property string rootLabel: {
        var info = root.preview && root.preview.root ? root.preview.root : null
        if (!info) return root.jobId ? "Download contents" : ""
        return String(info.name || "") + (info.isFolder ? " (folder)" : "")
    }

    function isSelectableEntry(entry) {
        return entry && entry.isSelectable !== false && entry.isGoogleNative !== true
    }

    function isSelectableFile(entry) {
        return isSelectableEntry(entry) && entry.isFolder !== true
    }

    function selectableCount() {
        var count = 0
        for (var i = 0; i < root.entries.length; i++) {
            if (isSelectableFile(root.entries[i])) count++
        }
        return count
    }

    readonly property int selectionState: selectedCount === 0 ? 0
                                         : (selectedCount === selectableCount() ? 2 : 1)
    readonly property int visibleSelectionState: {
        var paths = visibleSelectablePaths()
        var selectedVisible = 0
        for (var i = 0; i < paths.length; i++) {
            if (root.selected[paths[i]] === true) selectedVisible++
        }
        return paths.length > 0 && selectedVisible === paths.length
               ? 2 : (selectedVisible > 0 ? 1 : 0)
    }
    readonly property var visibleEntries: {
        if (!root.searchText) return root.entries
        var matcher
        try { matcher = new RegExp(root.searchText, "i") }
        catch (err) { return [] }
        var out = []
        for (var i = 0; i < root.entries.length; i++) {
            var entry = root.entries[i]
            if (matcher.test(String(entry.name || "") + " " + String(entry.path || ""))) out.push(entry)
        }
        return out
    }

    function recountSelection() {
        var count = 0
        for (var key in root.selected) {
            if (root.selected[key] === true) count++
        }
        root.selectedCount = count
    }

    function folderCounts(folderPath) {
        var prefix = String(folderPath) + "/"
        var total = 0
        var selected = 0
        for (var i = 0; i < root.entries.length; i++) {
            var entry = root.entries[i]
            if (!isSelectableFile(entry)) continue
            var path = String(entry.path || "")
            if (path.indexOf(prefix) !== 0) continue
            total++
            if (root.selected[path] === true) selected++
        }
        return { total: total, selected: selected }
    }

    function folderChecked(folderPath) {
        var counts = folderCounts(folderPath)
        return counts.total > 0 && counts.selected === counts.total
    }

    function folderPartial(folderPath) {
        var counts = folderCounts(folderPath)
        return counts.selected > 0 && counts.selected < counts.total
    }

    function entrySelectable(entry) {
        if (!entry) return false
        if (!root.selectionMode)
            return root.toggleableInJob(entry)
        if (!root.isSelectableEntry(entry)) return false
        if (entry.isFolder === true)
            return folderCounts(entry.path).total > 0
        return true
    }

    function toggleFolder(folderPath) {
        var prefix = String(folderPath) + "/"
        var next = Object.assign({}, root.selected)
        var selectAll = !folderChecked(folderPath)
        var changed = false
        for (var i = 0; i < root.entries.length; i++) {
            var entry = root.entries[i]
            if (!isSelectableFile(entry)) continue
            var path = String(entry.path || "")
            if (path.indexOf(prefix) !== 0) continue
            if (selectAll) {
                if (next[path] !== true) {
                    next[path] = true
                    changed = true
                }
            } else if (next[path] === true) {
                delete next[path]
                changed = true
            }
        }
        if (!changed) return
        root.selected = next
        root.recountSelection()
    }

    function resetSelection(initialPaths) {
        var map = {}
        var paths = (root.preview && root.preview.selectablePaths) || []
        var allowed = {}
        for (var i = 0; i < paths.length; i++) allowed[String(paths[i])] = true
        var chosen = initialPaths && initialPaths.length !== undefined ? initialPaths : paths
        var count = 0
        for (var j = 0; j < chosen.length; j++) {
            var key = String(chosen[j])
            if (allowed[key] === true) {
                map[key] = true
                count++
            }
        }
        root.selected = map
        root.selectedCount = count
    }

    function openPreview(result, initialPaths) {
        root.preview = result || {}
        root.entries = (root.preview && root.preview.entries) || []
        root.jobId = ""
        root.modeError = ""
        root.selectionMode = true
        root.resetSelection(initialPaths)
        root.open()
    }

    function includedInJob(entry) {
        var status = String(entry.status || "")
        return status !== "skipped" && status !== "canceled"
            && status !== "unsupported" && status !== "done"
            && status !== "downloading"
    }

    function toggleableInJob(entry) {
        var status = String(entry.status || "")
        if (status === "done" || status === "downloading") return false
        if (entry.isUnsupported === true || status === "unsupported") return false
        if (entry.isGoogleNative === true && !String(entry.exportMimeType || "")) return false
        return true
    }

    function checkedFor(entry) {
        if (root.selectionMode) return root.selected[entry.path] === true
        return root.includedInJob(entry)
    }

    function loadJobEntries() {
        root.entries = Downloads.jobItems(root.jobId) || []
        root.modeError = root.entries.length === 0
                        ? "This download has no resolved files yet." : ""
    }

    function openForJob(id) {
        root.jobId = id
        root.preview = {}
        root.selectionMode = false
        root.selected = {}
        root.selectedCount = 0
        root.modeError = ""
        root.loadJobEntries()
        root.open()
    }

    function toggleEntry(entry) {
        if (!entry) return
        if (root.selectionMode) {
            if (!root.isSelectableEntry(entry)) return
            if (entry.isFolder === true) {
                root.toggleFolder(entry.path)
                return
            }
            var next = Object.assign({}, root.selected)
            if (next[entry.path] === true) delete next[entry.path]
            else next[entry.path] = true
            root.selected = next
            root.recountSelection()
            return
        }
        if (!root.jobId || !root.toggleableInJob(entry)) return
        var include = !root.includedInJob(entry)
        Downloads.setJobItemIncluded(root.jobId, entry.path || entry.relativePath, include)
        root.loadJobEntries()
    }

    function toggleAll() {
        if (!root.selectionMode) return
        if (root.allSelected) {
            root.selected = {}
            root.selectedCount = 0
            return
        }
        root.resetSelection()
    }

    function visibleSelectablePaths() {
        var paths = {}
        for (var i = 0; i < root.visibleEntries.length; i++) {
            var entry = root.visibleEntries[i]
            if (entry.isFolder === true) {
                var prefix = String(entry.path) + "/"
                for (var j = 0; j < root.entries.length; j++) {
                    var child = root.entries[j]
                    var childPath = String(child.path || "")
                    if (root.isSelectableFile(child) && childPath.indexOf(prefix) === 0) paths[childPath] = true
                }
            } else if (root.isSelectableFile(entry)) {
                paths[String(entry.path)] = true
            }
        }
        return Object.keys(paths)
    }

    function selectVisible(select) {
        var next = Object.assign({}, root.selected)
        var paths = root.visibleSelectablePaths()
        for (var i = 0; i < paths.length; i++) {
            if (select) next[paths[i]] = true
            else delete next[paths[i]]
        }
        root.selected = next
        root.recountSelection()
    }

    function confirmSelection() {
        var paths = []
        for (var key in root.selected) {
            if (root.selected[key] === true) paths.push(key)
        }
        paths.sort()
        root.confirmed(paths)
        root.close()
    }

    ColumnLayout {
        Layout.fillWidth: true
        spacing: 8

        RowLayout {
            Layout.fillWidth: true
            spacing: 8

            MimeIcon {
                isFolder: root.preview && root.preview.root
                          ? root.preview.root.isFolder === true : true
                mimeType: root.preview && root.preview.root
                          ? String(root.preview.root.mimeType || "") : ""
                size: 16
                color: Theme.colors.mutedForeground
            }
            Text {
                Layout.fillWidth: true
                text: root.rootLabel
                color: Theme.colors.foreground
                font.family: Theme.fontFamily
                font.pixelSize: Theme.typography.sm
                font.weight: Theme.typography.weightSemibold
                elide: Text.ElideRight
            }
            AppBadge {
                visible: root.selectionMode
                text: root.selectedCount + " of " + root.selectableCount() + " selected"
                tone: root.selectedCount > 0 ? "primary" : "neutral"
            }
            AppBadge {
                visible: (root.preview && root.preview.nativeCount || 0) > 0
                text: (root.preview ? root.preview.nativeCount : 0) + " non-traditional"
                tone: "neutral"
            }
            AppBadge {
                visible: (root.preview && root.preview.linkCount || 0) > 0
                text: (root.preview ? root.preview.linkCount : 0) + " shortcuts"
                tone: "info"
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 6
            AppTextField {
                Layout.fillWidth: true
                implicitHeight: 32
                leadingIcon: "search"
                placeholderText: "Search (regex)"
                text: root.searchText
                onTextEdited: root.searchText = text
            }
            AppButton {
                visible: root.selectionMode
                variant: root.visibleSelectionState === 2 ? "outline" : "primary"
                size: "sm"
                iconName: root.visibleSelectionState === 2 ? "list-x"
                          : (root.visibleSelectionState === 1 ? "minus" : "list")
                text: root.visibleSelectionState === 2 ? "Deselect visible" : "Select visible"
                enabled: root.visibleEntries.length > 0
                onClicked: root.selectVisible(root.visibleSelectionState !== 2)
            }
        }

        Rectangle {
            Layout.fillWidth: true
            visible: root.entries.length > 0
            implicitHeight: listShell.implicitHeight
            radius: Theme.radii.md
            color: Theme.colors.background
            border.width: Theme.borders.width
            border.color: Theme.colors.border
            clip: true

            ListView {
                id: listShell
                width: parent.width
                implicitHeight: Math.min(360, Math.max(120, contentHeight))
                height: implicitHeight
                clip: true
                spacing: 2
                model: root.visibleEntries
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

                delegate: Rectangle {
                    id: entryRow
                    required property var modelData
                    required property int index

                    readonly property var entry: modelData
                    readonly property bool isFolder: entry.isFolder === true
                    readonly property bool isNative: entry.isGoogleNative === true
                    readonly property bool isLink: entry.isLink === true
                    readonly property bool selectable: root.entrySelectable(entry)
                    readonly property bool checked: {
                        if (root.selectionMode) {
                            if (isFolder) return root.folderChecked(entry.path)
                            return root.isSelectableEntry(entry)
                                   && root.checkedFor(entry)
                        }
                        return root.checkedFor(entry)
                    }
                    readonly property bool partial: root.selectionMode
                                                    && isFolder
                                                    && root.folderPartial(entry.path)

                    width: listShell.width
                    height: 38
                    color: mouse.containsMouse && selectable
                           ? Theme.colors.accent : "transparent"
                    opacity: isNative || entry.isUnsupported === true ? 0.55 : 1.0

                    RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: 10 + Math.min(Number(entry.depth || 0), 8) * 14
                        anchors.rightMargin: 10
                        spacing: 8

                        Rectangle {
                            width: 16
                            height: 16
                            radius: 4
                            color: (entryRow.checked || entryRow.partial) && entryRow.selectable
                                   ? Theme.colors.primary : "transparent"
                            border.width: 1
                            border.color: entryRow.selectable
                                        ? ((entryRow.checked || entryRow.partial)
                                           ? Theme.colors.primary : Theme.colors.input)
                                        : Theme.colors.border
                            opacity: entryRow.selectable ? 1.0 : 0.5

                            AppIcon {
                                anchors.centerIn: parent
                                visible: (entryRow.checked || entryRow.partial) && entryRow.selectable
                                name: entryRow.partial ? "minus" : "check"
                                size: 11
                                color: Theme.colors.primaryForeground
                            }
                        }

                        MimeIcon {
                            isFolder: entryRow.isFolder
                            mimeType: String(entryRow.entry.mimeType || "")
                            size: 16
                            color: entryRow.isNative
                                   ? Theme.colors.mutedForeground
                                   : Theme.colors.mutedForeground
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 0

                            Text {
                                Layout.fillWidth: true
                                text: entryRow.entry.name || entryRow.entry.path || ""
                                color: entryRow.isNative
                                       ? Theme.colors.mutedForeground
                                       : Theme.colors.foreground
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.typography.sm
                                font.weight: entryRow.isFolder
                                             ? Theme.typography.weightSemibold
                                             : Theme.typography.weightNormal
                                elide: Text.ElideRight
                            }
                            Text {
                                Layout.fillWidth: true
                                visible: text !== ""
                                text: {
                                    var parts = []
                                    if (entryRow.entry.parentPath)
                                        parts.push(String(entryRow.entry.parentPath))
                                    if (entryRow.isNative)
                                        parts.push(String(entryRow.entry.nativeLabel || "Non-traditional Google file"))
                                    else if (entryRow.isLink)
                                        parts.push("Shortcut (.url)")
                                    else if (entryRow.entry.sizeText)
                                        parts.push(String(entryRow.entry.sizeText))
                                    if (entryRow.entry.error && !entryRow.isNative)
                                        parts.push(String(entryRow.entry.error))
                                    return parts.join("  -  ")
                                }
                                color: Theme.colors.mutedForeground
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.typography.xs
                                elide: Text.ElideRight
                            }
                        }
                        AppBadge {
                            visible: entryRow.isNative
                            text: String(entryRow.entry.nativeLabel || "Not downloadable")
                            tone: "neutral"
                        }
                        AppBadge {
                            visible: entryRow.isFolder
                            text: "Folder"
                            tone: "neutral"
                        }
                        AppBadge {
                            visible: !root.selectionMode && entryRow.entry.status
                                     && entryRow.entry.status !== "folder"
                                     && !entryRow.isNative
                            text: {
                                var status = String(entryRow.entry.status || "")
                                if (status === "done") return "Done"
                                if (status === "downloading") return "Downloading"
                                if (status === "failed") return "Failed"
                                if (status === "skipped") return "Excluded"
                                if (status === "canceled") return "Canceled"
                                if (status === "pending") return "Pending"
                                return status
                            }
                            tone: entryRow.entry.status === "failed" ? "danger"
                                  : (entryRow.entry.status === "done" ? "success" : "neutral")
                        }
                    }

                    MouseArea {
                        id: mouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: entryRow.selectable ? Qt.PointingHandCursor : Qt.ArrowCursor
                        onClicked: root.toggleEntry(entryRow.entry)
                    }
                }
            }
        }

        Rectangle {
            Layout.fillWidth: true
            visible: root.visibleEntries.length === 0
            implicitHeight: emptyExplorer.implicitHeight + 32
            radius: Theme.radii.md
            color: Theme.colors.muted

            ColumnLayout {
                id: emptyExplorer
                anchors.centerIn: parent
                spacing: 4
                width: parent.width - 32
                Text {
                    Layout.fillWidth: true
                    horizontalAlignment: Text.AlignHCenter
                    text: root.searchText !== "" && root.entries.length > 0
                          ? "No files match this regex."
                          : (root.modeError !== "" ? root.modeError : "Nothing to show yet.")
                    color: Theme.colors.mutedForeground
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.typography.sm
                    wrapMode: Text.WordWrap
                }
            }
        }

        ColumnLayout {
            Layout.fillWidth: true
            visible: !!(root.preview && root.preview.warnings && root.preview.warnings.length > 0)
            spacing: 4

            Repeater {
                model: (root.preview && root.preview.warnings) || []

                delegate: RowLayout {
                    required property var modelData
                    Layout.fillWidth: true
                    spacing: 6

                    AppIcon {
                        name: "info"
                        size: 14
                        color: Theme.colors.warning
                        Layout.alignment: Qt.AlignTop
                    }
                    Text {
                        Layout.fillWidth: true
                        text: String(modelData)
                        color: Theme.colors.warning
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.typography.xs
                        wrapMode: Text.WordWrap
                    }
                }
            }
        }

        Text {
            Layout.fillWidth: true
            visible: root.selectionMode
            text: "Non-traditional Google files (Docs, Sheets, Slides, Colab notebooks, etc.) cannot be downloaded as binary files and appear grayed out. They are skipped instead of failing the download."
            color: Theme.colors.mutedForeground
            font.family: Theme.fontFamily
            font.pixelSize: Theme.typography.xs
            wrapMode: Text.WordWrap
            lineHeight: 1.25
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 8

            AppButton {
                visible: root.selectionMode
                variant: "outline"
                size: "sm"
                iconName: root.selectionState === 2 ? "list-x"
                          : (root.selectionState === 1 ? "minus" : "list")
                text: root.selectionState === 2 ? "Clear selection" : "Select all"
                onClicked: root.toggleAll()
            }
            Item { Layout.fillWidth: true }
            AppButton {
                variant: "outline"
                text: root.selectionMode ? "Cancel" : "Close"
                onClicked: root.close()
            }
            AppButton {
                visible: root.selectionMode
                text: "Use selection"
                iconName: "check"
                enabled: root.selectedCount > 0
                onClicked: root.confirmSelection()
            }
        }
    }
}
