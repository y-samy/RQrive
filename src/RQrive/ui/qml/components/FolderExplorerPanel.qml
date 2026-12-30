import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Inline folder/file explorer with clean breadcrumb folder navigation.
Rectangle {
    id: root
    property var preview: ({})
    property var entries: []
    property string currentFolder: ""
    property var selected: ({})
    property int selectedCount: 0
    property int maxListHeight: 260
    property string searchText: ""

    signal confirmed(var paths)
    signal closed()

    readonly property var breadcrumbs: {
        var crumbs = [{ label: (preview && preview.root && preview.root.name) ? String(preview.root.name) : "Root", path: "" }]
        if (!currentFolder) return crumbs
        var parts = currentFolder.split("/")
        var accum = ""
        for (var i = 0; i < parts.length; i++) {
            if (!parts[i]) continue
            accum = accum ? (accum + "/" + parts[i]) : parts[i]
            crumbs.push({ label: parts[i], path: accum })
        }
        return crumbs
    }

    readonly property var visibleEntries: {
        var out = []
        var targetParent = currentFolder || ""
        var matcher = null
        if (searchText.length > 0) {
            try { matcher = new RegExp(searchText, "i") }
            catch (err) { return out }
        }
        for (var i = 0; i < entries.length; i++) {
            var entry = entries[i]
            var parent = entry.parentPath ? String(entry.parentPath) : ""
            var matches = !matcher || matcher.test(String(entry.name || "") + " " + String(entry.path || ""))
            if (parent === targetParent && matches)
                out.push(entry)
        }
        out.sort(function(a, b) {
            var fa = a.isFolder === true ? 0 : 1
            var fb = b.isFolder === true ? 0 : 1
            if (fa !== fb) return fa - fb
            return String(a.name || a.path || "").toLowerCase().localeCompare(
                String(b.name || b.path || "").toLowerCase()
            )
        })
        return out
    }

    readonly property int selectableTotal: {
        var count = 0
        for (var i = 0; i < entries.length; i++) {
            if (isSelectableFile(entries[i])) count++
        }
        return count
    }

    readonly property bool allSelected: selectableTotal > 0 && selectedCount === selectableTotal
    readonly property int visibleSelectionState: {
        var total = 0
        var selectedVisible = 0
        var paths = visibleSelectablePaths()
        for (var i = 0; i < paths.length; i++) {
            total++
            if (root.selected[paths[i]] === true) selectedVisible++
        }
        return total > 0 && selectedVisible === total ? 2 : (selectedVisible > 0 ? 1 : 0)
    }

    implicitHeight: contentColumn.implicitHeight + 20
    radius: Theme.radii.md
    color: Theme.colors.background
    border.width: Theme.borders.width
    border.color: Theme.colors.border
    clip: true

    function isSelectableFile(entry) {
        return entry && entry.isFolder !== true && entry.isSelectable !== false && entry.isGoogleNative !== true
    }

    function loadPreview(result, initialPaths, keepFolder) {
        var previousFolder = root.currentFolder
        root.preview = result || {}
        root.entries = (root.preview && root.preview.entries) || []
        root.currentFolder = ""
        if (keepFolder && root.folderExists(previousFolder))
            root.currentFolder = previousFolder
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

    function folderExists(folderPath) {
        if (!folderPath) return true
        for (var i = 0; i < root.entries.length; i++) {
            var entry = root.entries[i]
            if (entry.isFolder === true && String(entry.path || "") === String(folderPath))
                return true
        }
        return false
    }

    function navigateUp() {
        if (!root.currentFolder) return
        var idx = root.currentFolder.lastIndexOf("/")
        root.currentFolder = idx >= 0 ? root.currentFolder.substring(0, idx) : ""
    }

    function recountSelection() {
        var count = 0
        for (var key in root.selected) {
            if (root.selected[key] === true) count++
        }
        root.selectedCount = count
    }

    function selectedPathList() {
        var paths = []
        for (var key in root.selected) {
            if (root.selected[key] === true) paths.push(String(key))
        }
        paths.sort()
        return paths
    }

    function toggleFile(entry) {
        if (!isSelectableFile(entry)) return
        var next = Object.assign({}, root.selected)
        var key = String(entry.path)
        if (next[key] === true) delete next[key]
        else next[key] = true
        root.selected = next
        root.recountSelection()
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

    function toggleAll() {
        if (root.allSelected) {
            root.selected = {}
            root.selectedCount = 0
            return
        }
        var map = {}
        var count = 0
        for (var i = 0; i < entries.length; i++) {
            if (isSelectableFile(entries[i])) {
                map[String(entries[i].path)] = true
                count++
            }
        }
        root.selected = map
        root.selectedCount = count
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
                    if (isSelectableFile(child) && childPath.indexOf(prefix) === 0) paths[childPath] = true
                }
            } else if (isSelectableFile(entry)) {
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

    function emitSelected() {
        root.confirmed(root.selectedPathList())
    }

    function folderChildCount(folderPath) {
        return folderCounts(folderPath).total
    }

    function folderSelectedCount(folderPath) {
        return folderCounts(folderPath).selected
    }

    ColumnLayout {
        id: contentColumn
        anchors.fill: parent
        anchors.margins: 10
        spacing: 8

        // Breadcrumb bar
        RowLayout {
            Layout.fillWidth: true
            spacing: 6

            AppButton {
                variant: "outline"
                size: "sm"
                iconName: "arrow-up"
                enabled: root.currentFolder !== ""
                implicitWidth: 28
                onClicked: root.navigateUp()
                ToolTip.visible: hovered
                ToolTip.text: "Up one folder"
            }

            Flickable {
                Layout.fillWidth: true
                Layout.preferredHeight: 28
                clip: true
                contentWidth: crumbRow.implicitWidth
                contentHeight: height
                boundsBehavior: Flickable.StopAtBounds

                Row {
                    id: crumbRow
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 2

                    Repeater {
                        model: root.breadcrumbs

                        delegate: Row {
                            required property var modelData
                            required property int index
                            spacing: 2

                            Text {
                                visible: index > 0
                                text: "/"
                                color: Theme.colors.mutedForeground
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.typography.xs
                                anchors.verticalCenter: parent.verticalCenter
                            }
                            Rectangle {
                                height: 24
                                width: crumbText.implicitWidth + 12
                                radius: Theme.radii.sm
                                color: crumbHover.hovered ? Theme.colors.accent : "transparent"

                                Text {
                                    id: crumbText
                                    anchors.centerIn: parent
                                    text: modelData.label
                                    color: index === root.breadcrumbs.length - 1
                                           ? Theme.colors.foreground
                                           : Theme.colors.mutedForeground
                                    font.family: Theme.fontFamily
                                    font.pixelSize: Theme.typography.xs
                                    font.weight: index === root.breadcrumbs.length - 1
                                                 ? Theme.typography.weightSemibold
                                                 : Theme.typography.weightMedium
                                }

                                HoverHandler {
                                    id: crumbHover
                                    cursorShape: Qt.PointingHandCursor
                                }
                                TapHandler {
                                    onTapped: root.currentFolder = modelData.path
                                }
                            }
                        }
                    }
                }
            }

            AppBadge {
                text: root.selectedCount + " / " + root.selectableTotal + " selected"
                tone: root.selectedCount > 0 ? "primary" : "neutral"
            }
            AppButton {
                variant: "ghost"
                size: "sm"
                iconName: "x"
                implicitWidth: 28
                onClicked: root.closed()
                ToolTip.visible: hovered
                ToolTip.text: "Close explorer"
            }
        }

        Rectangle {
            Layout.fillWidth: true
            height: 1
            color: Theme.colors.border
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 6
            AppTextField {
                id: searchField
                Layout.fillWidth: true
                implicitHeight: 32
                leadingIcon: "search"
                placeholderText: "Search (regex)"
                text: root.searchText
                onTextEdited: root.searchText = text
            }
            AppButton {
                variant: root.visibleSelectionState === 2 ? "outline" : "primary"
                size: "sm"
                iconName: root.visibleSelectionState === 2 ? "list-x"
                          : (root.visibleSelectionState === 1 ? "minus" : "list")
                text: root.visibleSelectionState === 2 ? "Deselect visible" : "Select visible"
                enabled: root.visibleEntries.length > 0
                onClicked: root.selectVisible(root.visibleSelectionState !== 2)
            }
        }

        // Folder / file list for current folder
        ListView {
            id: entryList
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            Layout.maximumWidth: parent ? parent.width : 0
            implicitHeight: Math.min(root.maxListHeight, Math.max(40, contentHeight))
            Layout.preferredHeight: implicitHeight
            clip: true
            spacing: 2
            visible: root.visibleEntries.length > 0
            model: root.visibleEntries
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

            delegate: Rectangle {
                id: rowItem
                required property var modelData
                readonly property bool isFolder: modelData.isFolder === true
                readonly property bool isNative: modelData.isGoogleNative === true
                readonly property bool isLink: modelData.isLink === true
                readonly property bool selectable: root.isSelectableFile(modelData)
                readonly property bool folderBoxEnabled: isFolder
                                                        && root.folderChildCount(modelData.path) > 0
                readonly property bool boxEnabled: isFolder ? folderBoxEnabled : selectable
                readonly property bool checked: isFolder
                                                 ? root.folderChecked(modelData.path)
                                                 : (selectable
                                                    && root.selected[String(modelData.path)] === true)
                readonly property bool partial: isFolder
                                                && root.folderPartial(modelData.path)

                width: entryList.width
                height: 34
                radius: Theme.radii.sm
                color: "transparent"
                opacity: isNative ? 0.55 : 1.0

                Rectangle {
                    anchors.fill: parent
                    radius: parent.radius
                    color: Theme.colors.accent
                    opacity: rowMouse.containsMouse && (rowItem.isFolder || rowItem.selectable) ? 1.0 : 0.0
                    Behavior on opacity { NumberAnimation { duration: Theme.animationsEnabled ? 80 : 0 } }
                }

                MouseArea {
                    id: rowMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: (rowItem.isFolder || rowItem.selectable)
                                 ? Qt.PointingHandCursor : Qt.ArrowCursor
                    onClicked: {
                        if (rowItem.isFolder)
                            root.currentFolder = String(rowItem.modelData.path)
                        else
                            root.toggleFile(rowItem.modelData)
                    }
                }

                RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: 8
                    anchors.rightMargin: 8
                    spacing: 8

                    Rectangle {
                        id: selectBox
                        width: 15
                        height: 15
                        radius: 4
                        color: (rowItem.checked || rowItem.partial) && rowItem.boxEnabled
                               ? Theme.colors.primary : "transparent"
                        border.width: 1
                        border.color: rowItem.boxEnabled
                                    ? ((rowItem.checked || rowItem.partial)
                                       ? Theme.colors.primary : Theme.colors.input)
                                    : Theme.colors.border
                        opacity: rowItem.boxEnabled ? 1.0 : 0.45

                        AppIcon {
                            anchors.centerIn: parent
                            visible: (rowItem.checked || rowItem.partial) && rowItem.boxEnabled
                            name: rowItem.partial ? "minus" : "check"
                            size: 10
                            color: Theme.colors.primaryForeground
                        }

                        MouseArea {
                            id: selectMouse
                            anchors.fill: parent
                            anchors.margins: -4
                            hoverEnabled: true
                            enabled: rowItem.boxEnabled
                            cursorShape: rowItem.boxEnabled
                                         ? Qt.PointingHandCursor : Qt.ArrowCursor
                            onClicked: {
                                if (rowItem.isFolder)
                                    root.toggleFolder(String(rowItem.modelData.path))
                                else
                                    root.toggleFile(rowItem.modelData)
                            }
                            ToolTip.visible: containsMouse
                            ToolTip.text: rowItem.isFolder
                                          ? (rowItem.checked
                                             ? "Clear selection in this folder"
                                             : "Select all files in this folder")
                                          : (rowItem.checked ? "Deselect file" : "Select file")
                        }
                    }

                    MimeIcon {
                        isFolder: rowItem.isFolder
                        mimeType: String(rowItem.modelData.mimeType || "")
                        size: 15
                        color: rowItem.isFolder ? Theme.colors.primary : Theme.colors.mutedForeground
                    }

                    Text {
                        Layout.fillWidth: true
                        text: String(rowItem.modelData.name || rowItem.modelData.path || "")
                        color: rowItem.isNative ? Theme.colors.mutedForeground : Theme.colors.foreground
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.typography.sm
                        font.weight: rowItem.isFolder ? Theme.typography.weightMedium : Theme.typography.weightNormal
                        elide: Text.ElideRight
                    }

                    Text {
                        visible: rowItem.isFolder
                        text: root.folderSelectedCount(rowItem.modelData.path) + "/" + root.folderChildCount(rowItem.modelData.path)
                        color: Theme.colors.mutedForeground
                        font.family: Theme.monoFontFamily
                        font.pixelSize: Theme.typography.xs
                    }

                    Text {
                        visible: !rowItem.isFolder && (rowItem.isLink || !!rowItem.modelData.sizeText)
                        text: rowItem.isLink ? "Shortcut (.url)" : String(rowItem.modelData.sizeText || "")
                        color: Theme.colors.mutedForeground
                        font.family: Theme.monoFontFamily
                        font.pixelSize: Theme.typography.xs
                    }

                    AppBadge {
                        visible: rowItem.isNative
                        text: String(rowItem.modelData.nativeLabel || "Not downloadable")
                        tone: "neutral"
                    }

                    AppIcon {
                        visible: rowItem.isFolder
                        name: "chevron-right"
                        size: 14
                        color: Theme.colors.mutedForeground
                    }
                }
            }
        }

        Text {
            visible: root.visibleEntries.length === 0
            Layout.fillWidth: true
            horizontalAlignment: Text.AlignHCenter
            padding: 12
            text: root.searchText.length > 0 ? "No files match this regex." : "This folder is empty."
            color: Theme.colors.mutedForeground
            font.family: Theme.fontFamily
            font.pixelSize: Theme.typography.xs
        }

        // Warnings from traversal
        ColumnLayout {
            Layout.fillWidth: true
            visible: !!(root.preview && root.preview.warnings && root.preview.warnings.length > 0)
            spacing: 2

            Repeater {
                model: (root.preview && root.preview.warnings) || []
                delegate: Text {
                    required property var modelData
                    Layout.fillWidth: true
                    text: String(modelData)
                    color: Theme.colors.warning
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.typography.xs
                    wrapMode: Text.WordWrap
                }
            }
        }

        // Action row
        RowLayout {
            Layout.fillWidth: true
            spacing: 8

            AppButton {
                variant: "outline"
                size: "sm"
                iconName: root.allSelected ? "list-x" : (root.selectedCount > 0 ? "minus" : "list")
                text: root.allSelected ? "Clear selection" : "Select all"
                onClicked: root.toggleAll()
            }
            Item { Layout.fillWidth: true }
            AppButton {
                variant: "outline"
                size: "sm"
                text: "Cancel"
                onClicked: root.closed()
            }
            AppButton {
                size: "sm"
                iconName: "check"
                text: "Use selection"
                enabled: root.selectedCount > 0
                onClicked: root.emitSelected()
            }
        }
    }
}
