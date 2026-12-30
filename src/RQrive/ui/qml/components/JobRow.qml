import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Rectangle {
    id: root
    property var job: ({})
    property bool selected: false
    property bool treeExpanded: false
    property var treeItems: []
    property var treeRows: []
    property var treeSelected: ({})
    property int treeSelectedCount: 0
    property bool treeSelectionHasPausedOrCanceled: false
    property var collapsedFolders: ({})
    property int treeMaxRowWidth: 0
    property string treeSearchText: ""
    signal exploreRequested(string jobId)
    signal selectionToggled(string jobId)

    readonly property bool isFolderJob: String(job.kind || "") === "folder" || (job.itemCount || 0) > 1
    readonly property bool canExploreTree: String(job.kind || "") === "folder"
                                           && (job.resolved === true || (job.itemCount || 0) > 0)
    readonly property bool canResumeNow: root.treeSelectedCount > 0
                                          && root.treeSelectedCount <= Math.max(1, Downloads.concurrency)
                                          && root.treeSelectionHasPausedOrCanceled

    readonly property bool rootCanceled: String(job.status || "") === "canceled"
    readonly property int treeSelectionState: {
        var eligible = 0
        for (var i = 0; i < root.treeItems.length; i++) {
            if (root.isItemToggleable(root.treeItems[i])) eligible++
        }
        if (eligible > 0 && root.treeSelectedCount === eligible) return 2
        return root.treeSelectedCount > 0 ? 1 : 0
    }
    readonly property var treeVisibleRows: {
        if (!root.treeSearchText) return root.treeRows
        var matcher
        try { matcher = new RegExp(root.treeSearchText, "i") }
        catch (err) { return [] }
        var rows = []
        for (var i = 0; i < root.treeRows.length; i++) {
            var row = root.treeRows[i]
            if (matcher.test(String(row.name || "") + " " + String(row.path || ""))) rows.push(row)
        }
        return rows
    }
    readonly property int treeVisibleSelectionState: {
        var paths = root.visibleTreeSelectablePaths()
        var selectedVisible = 0
        for (var i = 0; i < paths.length; i++) {
            if (root.treeSelected[paths[i]] === true) selectedVisible++
        }
        return paths.length > 0 && selectedVisible === paths.length
               ? 2 : (selectedVisible > 0 ? 1 : 0)
    }

    function isItemToggleable(item) {
        if (!item) return false
        var st = String(item.status || "")
        if (root.rootCanceled) return st === "canceled" || st === "paused" || st === "failed"
        if (st === "done") return false
        if (item.isUnsupported === true || st === "unsupported") return false
        if (item.isGoogleNative === true && !String(item.exportMimeType || "")) return false
        return true
    }

    function refreshTree() {
        if (!root.treeExpanded || !root.job || !root.job.id) {
            root.treeItems = []
            root.treeRows = []
            return
        }
        var items = Downloads.jobItems(root.job.id) || []
        root.treeItems = items
        var rows = []
        var seenFolders = {}
        var maxLen = 0
        for (var i = 0; i < items.length; i++) {
            var it = items[i]
            var rel = String(it.path || it.relativePath || it.name || "")
            var parts = rel.split("/")
            var parentHidden = false
            for (var p = 0; p < parts.length - 1; p++) {
                var folderPath = parts.slice(0, p + 1).join("/")
                if (!seenFolders[folderPath]) {
                    seenFolders[folderPath] = true
                    if (!parentHidden) {
                        rows.push({
                            isFolder: true,
                            path: folderPath,
                            name: parts[p],
                            depth: p,
                            status: "folder",
                            sizeText: "",
                            progressText: "",
                            toggleable: true,
                            item: null
                        })
                        var fWidth = p * 18 + parts[p].length * 7 + 160
                        if (fWidth > maxLen) maxLen = fWidth
                    }
                }
                if (root.collapsedFolders[folderPath] === true) {
                    parentHidden = true
                }
            }
            if (!parentHidden) {
                var fname = String(it.name || parts[parts.length - 1] || rel)
                var depth = Math.max(0, parts.length - 1)
                rows.push({
                    isFolder: false,
                    path: rel,
                    name: fname,
                    depth: depth,
                    status: String(it.status || "pending"),
                    mimeType: String(it.mimeType || ""),
                    sizeText: String(it.sizeText || "-"),
                    progressText: String(it.progressText || ((it.downloadedText || "0 B") + " / " + (it.sizeText || "-"))),
                    toggleable: root.isItemToggleable(it),
                    item: it
                })
                var rWidth = depth * 18 + fname.length * 7 + 340
                if (rWidth > maxLen) maxLen = rWidth
            }
        }
        root.treeRows = rows
        root.treeMaxRowWidth = maxLen
        // Drop selections for paths no longer toggleable.
        var nextSel = {}
        var count = 0
        for (var k = 0; k < items.length; k++) {
            var itPath = String(items[k].path || items[k].relativePath || "")
            if (root.treeSelected[itPath] === true && root.isItemToggleable(items[k])) {
                nextSel[itPath] = true
                count += 1
            }
        }
        root.treeSelected = nextSel
        root.treeSelectedCount = count
        root.recomputeTreeSelectionState()
    }

    function recomputeTreeSelectionState() {
        var count = 0
        var hasPausedOrCanceled = false
        for (var i = 0; i < root.treeItems.length; i++) {
            var it = root.treeItems[i]
            var p = String(it.path || it.relativePath || "")
            if (root.treeSelected[p] === true) {
                count += 1
                var st = String(it.status || "")
                if (st === "paused" || st === "canceled") {
                    hasPausedOrCanceled = true
                }
            }
        }
        root.treeSelectedCount = count
        root.treeSelectionHasPausedOrCanceled = hasPausedOrCanceled
    }

    function toggleFolderCollapse(folderPath) {
        var next = Object.assign({}, root.collapsedFolders)
        if (next[folderPath] === true) delete next[folderPath]
        else next[folderPath] = true
        root.collapsedFolders = next
        root.refreshTree()
    }

    function toggleTreeItemSelection(path) {
        var next = Object.assign({}, root.treeSelected)
        if (next[path] === true) delete next[path]
        else next[path] = true
        root.treeSelected = next
        root.recomputeTreeSelectionState()
    }

    function toggleFolderSelection(folderPath) {
        var prefix = folderPath + "/"
        var targets = []
        var allSelected = true
        for (var i = 0; i < root.treeItems.length; i++) {
            var it = root.treeItems[i]
            var p = String(it.path || it.relativePath || "")
            if (p.indexOf(prefix) === 0 && root.isItemToggleable(it)) {
                targets.push(p)
                if (root.treeSelected[p] !== true) allSelected = false
            }
        }
        if (targets.length === 0) return
        var next = Object.assign({}, root.treeSelected)
        for (var j = 0; j < targets.length; j++) {
            if (allSelected) delete next[targets[j]]
            else next[targets[j]] = true
        }
        root.treeSelected = next
        root.recomputeTreeSelectionState()
    }

    function selectAllTreeItems() {
        var next = {}
        for (var i = 0; i < root.treeItems.length; i++) {
            var it = root.treeItems[i]
            if (root.isItemToggleable(it)) {
                var p = String(it.path || it.relativePath || "")
                next[p] = true
            }
        }
        root.treeSelected = next
        root.recomputeTreeSelectionState()
    }

    function clearTreeSelection() {
        root.treeSelected = ({})
        root.treeSelectedCount = 0
        root.treeSelectionHasPausedOrCanceled = false
    }

    function toggleTreeSelectionAll() {
        if (root.treeSelectionState === 2) root.clearTreeSelection()
        else root.selectAllTreeItems()
    }

    function selectVisibleTreeItems(select) {
        var next = Object.assign({}, root.treeSelected)
        var paths = root.visibleTreeSelectablePaths()
        for (var i = 0; i < paths.length; i++) {
            if (select) next[paths[i]] = true
            else delete next[paths[i]]
        }
        root.treeSelected = next
        root.recomputeTreeSelectionState()
    }

    function visibleTreeSelectablePaths() {
        var paths = {}
        for (var i = 0; i < root.treeVisibleRows.length; i++) {
            var row = root.treeVisibleRows[i]
            var prefix = String(row.path || "") + "/"
            for (var j = 0; j < root.treeItems.length; j++) {
                var item = root.treeItems[j]
                var path = String(item.path || item.relativePath || "")
                if (!root.isItemToggleable(item)) continue
                if (row.isFolder ? path.indexOf(prefix) !== 0 : path !== String(row.path)) continue
                paths[path] = true
            }
        }
        return Object.keys(paths)
    }

    function folderTreeSelectionState(folderPath) {
        var prefix = String(folderPath) + "/"
        var total = 0
        var selected = 0
        for (var i = 0; i < root.treeItems.length; i++) {
            var item = root.treeItems[i]
            var path = String(item.path || item.relativePath || "")
            if (path.indexOf(prefix) !== 0 || !root.isItemToggleable(item)) continue
            total++
            if (root.treeSelected[path] === true) selected++
        }
        return total > 0 && selected === total ? 2 : (selected > 0 ? 1 : 0)
    }

    function applyTreeSelectionResumeNow() {
        var paths = []
        for (var key in root.treeSelected) {
            if (root.treeSelected[key] === true) {
                paths.push(key)
            }
        }
        if (paths.length === 0) return
        if (Downloads.resumeJobItemsNow(root.job.id, paths)) {
            root.refreshTree()
        }
    }

    function applyTreeSelectionPause() {
        var paths = []
        for (var key in root.treeSelected) {
            if (root.treeSelected[key] === true) paths.push(key)
        }
        var changed = false
        for (var i = 0; i < paths.length; i++) {
            if (Downloads.pauseJobItem(root.job.id, paths[i])) {
                changed = true
            }
        }
        if (changed) {
            root.refreshTree()
        }
    }

    function applyTreeSelectionResume() {
        var paths = []
        for (var key in root.treeSelected) {
            if (root.treeSelected[key] === true) paths.push(key)
        }
        if (paths.length === 0) return
        if (Downloads.resumeJobItems(root.job.id, paths)) {
            root.refreshTree()
        }
    }

    function applyTreeSelectionCancel() {
        var paths = []
        for (var key in root.treeSelected) {
            if (root.treeSelected[key] === true) paths.push(key)
        }
        var changed = false
        for (var i = 0; i < paths.length; i++) {
            if (Downloads.cancelJobItem(root.job.id, paths[i])) {
                changed = true
            }
        }
        if (changed) {
            root.refreshTree()
        }
    }

    function treeStatusTone(status) {
        if (status === "done") return "success"
        if (status === "downloading") return "info"
        if (status === "failed") return "danger"
        if (status === "skipped" || status === "canceled" || status === "unsupported") return "neutral"
        return "warning"
    }

    onJobChanged: {
        if (root.treeExpanded && root.treeRows.length === 0) root.refreshTree()
    }

    onStatusChanged: {
        if (root.rootCanceled) {
            root.clearTreeSelection()
        }
        if (root.treeExpanded) {
            root.updateTreeLive()
            Qt.callLater(root.updateTreeLive)
        }
    }

    function updateTreeLive() {
        if (!root.treeExpanded || !root.job || !root.job.id || root.treeRows.length === 0) {
            return
        }
        var items = Downloads.jobItems(root.job.id) || []
        if (items.length !== root.treeItems.length) {
            root.refreshTree()
            return
        }
        var byPath = {}
        for (var i = 0; i < items.length; i++) {
            var it = items[i]
            byPath[String(it.path || it.relativePath || "")] = it
        }
        var changed = false
        var updated = root.treeRows.slice()
        for (var j = 0; j < updated.length; j++) {
            var row = updated[j]
            if (row.isFolder) continue
            var fresh = byPath[row.path]
            if (!fresh) continue
            var st = String(fresh.status || "pending")
            var pt = String(fresh.progressText || ((fresh.downloadedText || "0 B") + " / " + (fresh.sizeText || "-")))
            var tog = root.isItemToggleable(fresh)
            if (row.status !== st || row.progressText !== pt || row.toggleable !== tog) {
                updated[j] = Object.assign({}, row, {
                    status: st,
                    progressText: pt,
                    toggleable: tog,
                    item: fresh
                })
                changed = true
            }
        }
        if (changed) {
            root.treeItems = items
            root.treeRows = updated
            root.recomputeTreeSelectionState()
        }
    }

    // Throttled live updater for expanded tree rows so progress/status stay
    // fresh without rebuilding on every tick or hurting UI performance.
    Timer {
        id: treeLiveTimer
        interval: 350
        repeat: true
        running: root.treeExpanded && (root.job.isRunning === true || root.job.isActive === true)
        onTriggered: root.updateTreeLive()
    }

    readonly property string status: job.status || ""
    readonly property string tone: job.statusTone || "neutral"
    readonly property bool failed: status === "failed"
    readonly property color barColor: {
        if (status === "completed") return Theme.colors.success
        if (status === "failed") return Theme.colors.destructive
        if (status === "paused") return Theme.colors.warning
        if (status === "canceled") return Theme.colors.mutedForeground
        return Theme.colors.primary
    }

    function accountInitials(email) {
        if (!email) return "?"
        var local = String(email).split("@")[0]
        var parts = local.split(/[\._\-]/).filter(function(p) { return p.length > 0 })
        if (parts.length >= 2) return (parts[0].charAt(0) + parts[1].charAt(0)).toUpperCase()
        return local.substring(0, 2).toUpperCase()
    }

    function progressPercent() {
        if (status === "completed") return "100%"
        if (status === "queued" || status === "resolving") return "-"
        if (root.job.progress === undefined || root.job.progress < 0) return "..."
        return Math.round(root.job.progress * 100) + "%"
    }

    function countsSizeText() {
        var parts = []
        var activeTotal = root.job.activeItemCount !== undefined
                          ? root.job.activeItemCount
                          : Math.max(0, (root.job.itemCount || 0) - (root.job.canceledItems || 0))
        if (root.job.kind === "folder" && (root.job.itemCount || 0) > 0)
            parts.push((root.job.completedItems || 0) + "/" + activeTotal + " files")
        if (root.job.unsupportedItems > 0)
            parts.push(root.job.unsupportedItems + " non-traditional skipped")
        if (root.job.resolved && root.job.sizeKnown)
            parts.push((root.job.downloadedText || "0 bytes") + " / " + (root.job.totalText || "-"))
        return parts.join("  -  ")
    }

    function originalSummaryText() {
        var parts = []
        var total = root.job.itemCount || 0
        if (total > 0 && (root.job.kind === "folder" || (root.job.failedItems || 0) > 0 || (root.job.canceledItems || 0) > 0)) {
            var label = total + (total === 1 ? " original file" : " original files")
            var origSize = String(root.job.originalTotalText || "")
            if (root.job.resolved && origSize !== "" && origSize !== "-") {
                label += " (" + origSize + ")"
            }
            parts.push(label)
        }
        var failedCount = root.job.failedItems || 0
        if (failedCount > 0) {
            parts.push(failedCount + " failed")
        }
        return parts.join("  -  ")
    }

    function speedEtaText() {
        var parts = []
        if (status === "downloading" && root.job.speedBps > 0)
            parts.push(root.job.speedText)
        if (status === "downloading" && root.job.etaSeconds >= 0)
            parts.push("ETA " + root.job.etaText)
        return parts.join("  -  ")
    }

    function metaText() {
        var parts = []
        var c = root.countsSizeText()
        if (c !== "") parts.push(c)
        var s = root.speedEtaText()
        if (s !== "") parts.push(s)
        var o = root.originalSummaryText()
        if (o !== "") parts.push(o)
        return parts.join("  -  ")
    }

    implicitHeight: content.implicitHeight + 28
    height: implicitHeight
    color: root.selected ? Theme.colors.accent : Theme.colors.card
    radius: Theme.radii.lg
    border.width: Theme.borders.width
    border.color: root.selected
                  ? Theme.colors.primary
                  : (failed
                     ? Qt.rgba(Theme.colors.destructive.r, Theme.colors.destructive.g,
                               Theme.colors.destructive.b, 0.55)
                     : Theme.colors.border)

    ColumnLayout {
        id: content
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.margins: 14
        spacing: 10

        RowLayout {
            Layout.fillWidth: true
            spacing: 12

            Rectangle {
                id: selectBox
                Layout.alignment: Qt.AlignTop
                Layout.topMargin: 11
                Layout.preferredWidth: 18
                Layout.preferredHeight: 18
                radius: 4
                color: root.selected ? Theme.colors.primary : Theme.colors.background
                border.width: 1
                border.color: root.selected ? Theme.colors.primary : Theme.colors.input

                AppIcon {
                    anchors.centerIn: parent
                    visible: root.selected
                    name: "check"
                    size: 11
                    color: Theme.colors.primaryForeground
                }

                MouseArea {
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: root.selectionToggled(root.job.id)
                }
                Accessible.role: Accessible.CheckBox
                Accessible.name: root.selected ? "Deselect download" : "Select download"
            }

            Rectangle {
                Layout.preferredWidth: 40
                Layout.preferredHeight: 40
                Layout.alignment: Qt.AlignTop
                radius: Theme.radii.md
                color: Theme.colors.muted

                MimeIcon {
                    anchors.centerIn: parent
                    isFolder: String(root.job.kind || "") === "folder"
                    mimeType: String(root.job.mimeType || "")
                    size: 18
                    color: Theme.colors.mutedForeground
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 4

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8

                    Text {
                        Layout.fillWidth: true
                        text: root.job.title || "Preparing download..."
                        color: Theme.colors.foreground
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.typography.body
                        font.weight: Theme.typography.weightSemibold
                        elide: Text.ElideRight
                        maximumLineCount: 1
                    }
                    AppBadge {
                        text: root.job.statusLabel || ""
                        tone: root.tone
                        dot: root.job.isRunning === true
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 6

                    Avatar {
                        visible: !!root.job.accountEmail
                        size: 18
                        email: root.job.accountEmail || ""
                        initials: root.accountInitials(root.job.accountEmail)
                        hue: 220
                    }
                    Text {
                        visible: !!root.job.accountEmail
                        text: root.job.accountEmail || ""
                        color: Theme.colors.mutedForeground
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.typography.xs
                        elide: Text.ElideRight
                        Layout.maximumWidth: 200
                    }
                    Text {
                        Layout.fillWidth: true
                        text: root.job.destinationPath || root.job.destination || ""
                        color: Theme.colors.mutedForeground
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.typography.xs
                        elide: Text.ElideMiddle
                    }
                }
            }

            RowLayout {
                Layout.alignment: Qt.AlignTop
                spacing: 6

                AppButton {
                    objectName: "exploreJobButton"
                    visible: root.canExploreTree
                    variant: root.treeExpanded ? "primary" : "outline"
                    size: "sm"
                    iconName: root.treeExpanded ? "chevron-down" : "list"
                    text: root.treeExpanded ? "Hide files" : "Files"
                    onClicked: {
                        root.treeExpanded = !root.treeExpanded
                        root.refreshTree()
                    }
                    ToolTip.visible: hovered
                    ToolTip.text: root.treeExpanded
                                  ? "Collapse inline file tree"
                                  : "Expand file tree inside the queue to select or skip subitems"
                }
                AppButton {
                    visible: root.job.canResume === true
                    variant: "primary"
                    size: "sm"
                    iconName: "play"
                    implicitWidth: 32
                    onClicked: {
                        Downloads.resume(root.job.id)
                        if (root.treeExpanded) {
                            root.updateTreeLive()
                            Qt.callLater(root.updateTreeLive)
                        }
                    }
                    ToolTip.visible: hovered
                    ToolTip.text: "Resume"
                }
                AppButton {
                    visible: root.job.canPause === true
                    variant: "outline"
                    size: "sm"
                    iconName: "pause"
                    implicitWidth: 32
                    onClicked: {
                        Downloads.pause(root.job.id)
                        if (root.treeExpanded) {
                            root.updateTreeLive()
                            Qt.callLater(root.updateTreeLive)
                        }
                    }
                    ToolTip.visible: hovered
                    ToolTip.text: "Pause"
                }
                AppButton {
                    visible: root.job.canCancel === true
                    variant: "outline"
                    size: "sm"
                    iconName: "x"
                    implicitWidth: 32
                    onClicked: {
                        Downloads.cancel(root.job.id)
                        if (root.treeExpanded) {
                            root.updateTreeLive()
                            Qt.callLater(root.updateTreeLive)
                        }
                    }
                    ToolTip.visible: hovered
                    ToolTip.text: "Cancel"
                }
                AppButton {
                    visible: root.job.canRetry === true
                    variant: "outline"
                    size: "sm"
                    iconName: "refresh"
                    implicitWidth: 32
                    onClicked: {
                        Downloads.retry(root.job.id)
                        if (root.treeExpanded) {
                            root.updateTreeLive()
                            Qt.callLater(root.updateTreeLive)
                        }
                    }
                    ToolTip.visible: hovered
                    ToolTip.text: "Retry"
                }
                AppButton {
                    visible: root.job.canOpen === true
                    variant: "ghost"
                    size: "sm"
                    iconName: "folder-open"
                    implicitWidth: 32
                    onClicked: Downloads.openFolder(root.job.id)
                    ToolTip.visible: hovered
                    ToolTip.text: "Open folder"
                }
                AppButton {
                    visible: root.job.canRemove === true
                    variant: "ghost"
                    size: "sm"
                    iconName: "list-x"
                    implicitWidth: 32
                    onClicked: Downloads.removeJob(root.job.id)
                    ToolTip.visible: hovered
                    ToolTip.text: "Remove from list"
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 10

            AppProgressBar {
                Layout.fillWidth: true
                value: root.job.progress !== undefined && root.job.progress > 0 ? root.job.progress : 0
                indeterminate: root.job.isRunning === true
                               && (root.job.progress === undefined || root.job.progress < 0)
                barColor: root.barColor
            }
            Text {
                Layout.preferredWidth: 44
                horizontalAlignment: Text.AlignRight
                text: root.progressPercent()
                color: Theme.colors.mutedForeground
                font.family: Theme.monoFontFamily
                font.pixelSize: Theme.typography.xs
            }
        }

        ColumnLayout {
            Layout.fillWidth: true
            spacing: 2

            RowLayout {
                Layout.fillWidth: true
                spacing: 12

                Text {
                    id: detailTextLabel
                    Layout.fillWidth: true
                    Layout.minimumWidth: 60
                    text: root.job.detailText || ""
                    color: root.failed ? Theme.colors.destructive : Theme.colors.mutedForeground
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.typography.xs
                    elide: Text.ElideMiddle
                    maximumLineCount: 1

                    MouseArea {
                        id: detailHover
                        anchors.fill: parent
                        hoverEnabled: true
                        acceptedButtons: Qt.NoButton
                    }
                    ToolTip.visible: detailHover.containsMouse && detailTextLabel.text !== "" && detailTextLabel.truncated
                    ToolTip.text: detailTextLabel.text
                    ToolTip.delay: 250
                }
                Text {
                    id: speedEtaLabel
                    visible: text !== ""
                    Layout.fillWidth: false
                    text: root.speedEtaText()
                    color: Theme.colors.mutedForeground
                    font.family: Theme.monoFontFamily
                    font.pixelSize: Theme.typography.xs
                    horizontalAlignment: Text.AlignRight

                    MouseArea {
                        id: speedEtaHover
                        anchors.fill: parent
                        hoverEnabled: true
                        acceptedButtons: Qt.NoButton
                    }
                    ToolTip.visible: speedEtaHover.containsMouse && root.metaText() !== ""
                    ToolTip.text: root.metaText()
                    ToolTip.delay: 250
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 12
                visible: countsSizeLabel.text !== "" || originalSummaryLabel.text !== ""

                Text {
                    id: countsSizeLabel
                    visible: text !== ""
                    Layout.fillWidth: true
                    Layout.minimumWidth: 60
                    text: root.countsSizeText()
                    color: Theme.colors.mutedForeground
                    font.family: Theme.monoFontFamily
                    font.pixelSize: Theme.typography.xs
                    elide: Text.ElideRight
                    maximumLineCount: 1

                    MouseArea {
                        id: countsSizeHover
                        anchors.fill: parent
                        hoverEnabled: true
                        acceptedButtons: Qt.NoButton
                    }
                    ToolTip.visible: countsSizeHover.containsMouse && countsSizeLabel.text !== "" && countsSizeLabel.truncated
                    ToolTip.text: root.metaText()
                    ToolTip.delay: 250
                }

                Text {
                    id: originalSummaryLabel
                    visible: text !== ""
                    Layout.fillWidth: false
                    text: root.originalSummaryText()
                    color: (root.job.failedItems || 0) > 0
                           ? Theme.colors.destructive
                           : Theme.colors.mutedForeground
                    font.family: Theme.monoFontFamily
                    font.pixelSize: Theme.typography.xs
                    horizontalAlignment: Text.AlignRight
                    elide: Text.ElideRight
                    maximumLineCount: 1

                    MouseArea {
                        id: originalSummaryHover
                        anchors.fill: parent
                        hoverEnabled: true
                        acceptedButtons: Qt.NoButton
                    }
                    ToolTip.visible: originalSummaryHover.containsMouse && originalSummaryLabel.text !== ""
                    ToolTip.text: root.metaText()
                    ToolTip.delay: 250
                }
            }
        }

        // Inline expandable, vertically & horizontally scrollable subitem tree.
        // Controls stay pinned at the top outside the horizontal scroll area.
        Rectangle {
            id: treeContainer
            objectName: "jobInlineTree"
            visible: root.treeExpanded && root.canExploreTree
            Layout.fillWidth: true
            Layout.topMargin: 4
            implicitHeight: treeOuterCol.implicitHeight + 16
            radius: Theme.radii.md
            color: Theme.colors.background
            border.width: Theme.borders.width
            border.color: Theme.colors.border

            ColumnLayout {
                id: treeOuterCol
                anchors.fill: parent
                anchors.margins: 8
                spacing: 8

                // Pinned top action bar for selection management.
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 6

                    AppBadge {
                        text: root.treeSelectedCount + " selected"
                        tone: root.treeSelectedCount > 0 ? "primary" : "neutral"
                    }
                    AppButton {
                        variant: root.treeSelectionState === 2 ? "outline" : "primary"
                        size: "sm"
                        iconName: root.treeSelectionState === 2 ? "list-x"
                                  : (root.treeSelectionState === 1 ? "minus" : "list")
                        text: root.treeSelectionState === 2 ? "Deselect all" : "Select all"
                        enabled: root.treeItems.length > 0
                        onClicked: root.toggleTreeSelectionAll()
                        ToolTip.visible: hovered
                        ToolTip.text: root.treeSelectionState === 1
                                      ? "Some files selected; click to select all"
                                      : (root.treeSelectionState === 2
                                         ? "All eligible files selected; click to clear"
                                         : "Select all eligible files")
                    }
                    AppButton {
                        variant: "outline"
                        size: "sm"
                        iconName: "play"
                        text: "Resume"
                        enabled: root.treeSelectedCount > 0
                        onClicked: root.applyTreeSelectionResume()
                        ToolTip.visible: hovered
                        ToolTip.text: "Resume selected paused/canceled/failed subitems"
                    }
                    AppButton {
                        variant: "primary"
                        size: "sm"
                        iconName: "play"
                        text: "Resume Now"
                        enabled: root.canResumeNow
                        onClicked: root.applyTreeSelectionResumeNow()
                        ToolTip.visible: hovered
                        ToolTip.text: "Immediately download selected paused/canceled items (pauses active items if needed to fit within max parallel)"
                    }
                    AppButton {
                        variant: "outline"
                        size: "sm"
                        iconName: "pause"
                        text: "Pause"
                        enabled: !root.rootCanceled && root.treeSelectedCount > 0
                        onClicked: root.applyTreeSelectionPause()
                        ToolTip.visible: hovered
                        ToolTip.text: "Pause selected subitem(s) (keeps .part when downloading)"
                    }
                    AppButton {
                        variant: "outline"
                        size: "sm"
                        iconName: "list-x"
                        text: "Cancel"
                        enabled: !root.rootCanceled && root.treeSelectedCount > 0
                        onClicked: root.applyTreeSelectionCancel()
                        ToolTip.visible: hovered
                        ToolTip.text: "Cancel selected subitems"
                    }
                    Item { Layout.fillWidth: true }
                    AppButton {
                        variant: "ghost"
                        size: "sm"
                        iconName: "refresh"
                        text: "Refresh"
                        onClicked: root.refreshTree()
                        ToolTip.visible: hovered
                        ToolTip.text: "Refresh item statuses"
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 6
                    AppTextField {
                        Layout.fillWidth: true
                        implicitHeight: 30
                        leadingIcon: "search"
                        placeholderText: "Search files (regex)"
                        text: root.treeSearchText
                        onTextEdited: root.treeSearchText = text
                    }
                    AppButton {
                        variant: root.treeVisibleSelectionState === 2 ? "outline" : "primary"
                        size: "sm"
                        iconName: root.treeVisibleSelectionState === 2 ? "list-x"
                                  : (root.treeVisibleSelectionState === 1 ? "minus" : "list")
                        text: root.treeVisibleSelectionState === 2 ? "Deselect visible" : "Select visible"
                        enabled: root.treeVisibleRows.length > 0
                        onClicked: root.selectVisibleTreeItems(root.treeVisibleSelectionState !== 2)
                    }
                }

                // Virtualized vertically & horizontally scrollable tree list.
                // Only visible rows are instantiated, so large folders stay fast.
                ListView {
                    id: treeListView
                    Layout.fillWidth: true
                    Layout.preferredHeight: Math.min(280, Math.max(40, root.treeVisibleRows.length * 30))
                    clip: true
                    reuseItems: true
                    boundsBehavior: Flickable.StopAtBounds
                    flickableDirection: Flickable.HorizontalAndVerticalFlick
                    contentWidth: Math.max(width, root.treeMaxRowWidth)
                    model: root.treeVisibleRows
                    ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
                    ScrollBar.horizontal: ScrollBar { policy: ScrollBar.AsNeeded }

                    delegate: Rectangle {
                        required property var modelData
                        width: Math.max(treeListView.width, root.treeMaxRowWidth)
                        height: 28
                        radius: Theme.radii.sm
                        color: rowMouse.containsMouse
                               ? Theme.colors.accent
                               : "transparent"

                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: 6 + modelData.depth * 18
                            anchors.rightMargin: 8
                            spacing: 6

                            Rectangle {
                                visible: modelData.isFolder
                                width: 24
                                height: 24
                                radius: Theme.radii.sm
                                color: collapseHover.containsMouse ? Theme.colors.accent : "transparent"
                                AppIcon {
                                    anchors.centerIn: parent
                                    name: root.collapsedFolders[modelData.path] === true
                                          ? "chevron-right" : "chevron-down"
                                    size: 15
                                    color: Theme.colors.mutedForeground
                                }
                                HoverHandler { id: collapseHover }
                            }

                            Rectangle {
                                width: 15
                                height: 15
                                radius: 3
                                visible: modelData.isFolder || modelData.toggleable
                                color: (modelData.isFolder
                                        ? root.folderTreeSelectionState(modelData.path) > 0
                                        : root.treeSelected[modelData.path] === true)
                                       ? Theme.colors.primary : "transparent"
                                border.width: 1
                                border.color: (modelData.isFolder
                                               ? root.folderTreeSelectionState(modelData.path) > 0
                                               : root.treeSelected[modelData.path] === true)
                                              ? Theme.colors.primary : Theme.colors.input

                                AppIcon {
                                    anchors.centerIn: parent
                                    visible: modelData.isFolder
                                             ? root.folderTreeSelectionState(modelData.path) > 0
                                             : root.treeSelected[modelData.path] === true
                                    name: modelData.isFolder
                                          && root.folderTreeSelectionState(modelData.path) === 1
                                          ? "minus" : "check"
                                    size: 10
                                    color: Theme.colors.primaryForeground
                                }
                            }

                            MimeIcon {
                                isFolder: modelData.isFolder
                                mimeType: String(modelData.mimeType || "")
                                size: 14
                                color: modelData.isFolder
                                       ? Theme.colors.primary
                                       : Theme.colors.mutedForeground
                            }

                            Text {
                                text: modelData.name
                                color: modelData.toggleable || modelData.isFolder
                                       ? Theme.colors.foreground
                                       : Theme.colors.mutedForeground
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.typography.xs
                                font.weight: modelData.isFolder
                                             ? Theme.typography.weightMedium
                                             : Theme.typography.weightNormal
                            }

                            AppBadge {
                                visible: !modelData.isFolder
                                text: modelData.status
                                tone: root.treeStatusTone(modelData.status)
                            }

                            Text {
                                visible: !modelData.isFolder && String(modelData.progressText || "") !== ""
                                text: String(modelData.progressText || "")
                                color: Theme.colors.mutedForeground
                                font.family: Theme.monoFontFamily
                                font.pixelSize: Theme.typography.xs
                            }

                            Item { Layout.fillWidth: true }
                        }

                        MouseArea {
                            id: rowMouse
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            ToolTip.visible: containsMouse && !modelData.isFolder
                                             && String(modelData.localPath || "") !== ""
                            ToolTip.text: String(modelData.localPath || "")
                            onClicked: function(mouse) {
                                if (modelData.isFolder) {
                                    var arrowLeft = 6 + Number(modelData.depth || 0) * 18
                                    if (mouse.x >= arrowLeft && mouse.x <= arrowLeft + 24) {
                                        root.toggleFolderCollapse(modelData.path)
                                        return
                                    }
                                    root.toggleFolderSelection(modelData.path)
                                } else if (modelData.toggleable) {
                                    root.toggleTreeItemSelection(modelData.path)
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
