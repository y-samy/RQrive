import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "../components"

Item {
    id: root
    Layout.fillWidth: true
    Layout.fillHeight: true

    property var selectedIds: ({})
    readonly property int selectedCount: {
        var count = 0
        for (var key in root.selectedIds) {
            if (root.selectedIds[key] === true) count++
        }
        return count
    }

    function selectedIdList() {
        var ids = []
        for (var key in root.selectedIds) {
            if (root.selectedIds[key] === true) ids.push(String(key))
        }
        ids.sort()
        return ids
    }

    function toggleSelection(jobId) {
        var id = String(jobId || "")
        if (!id) return
        var next = Object.assign({}, root.selectedIds)
        if (next[id] === true) delete next[id]
        else next[id] = true
        root.selectedIds = next
    }

    function removeSelection(jobId) {
        var id = String(jobId || "")
        if (!id || root.selectedIds[id] !== true) return
        var next = Object.assign({}, root.selectedIds)
        delete next[id]
        root.selectedIds = next
    }

    function clearSelection() {
        root.selectedIds = ({})
    }

    function pruneSelection() {
        var current = root.selectedIds
        var next = {}
        var changed = false
        for (var id in current) {
            if (current[id] === true && Downloads.hasJob(id)) next[id] = true
            else changed = true
        }
        if (changed) root.selectedIds = next
    }

    function pauseSelection() {
        Downloads.pauseSelected(root.selectedIdList())
        root.pruneSelection()
    }

    function cancelSelection() {
        Downloads.cancelSelected(root.selectedIdList())
        root.pruneSelection()
    }

    function clearDoneSelection() {
        Downloads.clearFinishedSelected(root.selectedIdList())
        root.pruneSelection()
    }

    Connections {
        target: Downloads
        function onJobRemoved(jobId) {
            root.removeSelection(jobId)
        }
    }

    Flickable {
        id: pageFlick
        anchors.fill: parent
        clip: true
        contentWidth: width
        contentHeight: Math.max(height, pageColumn.implicitHeight + 48)
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

        ColumnLayout {
            id: pageColumn
            x: 24
            y: 24
            width: Math.max(0, pageFlick.width - 48)
            spacing: 14

        RowLayout {
            Layout.fillWidth: true
            spacing: 12

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 2

                Text {
                    text: "Downloads"
                    color: Theme.colors.foreground
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.typography.display
                    font.weight: Theme.typography.weightSemibold
                }
                Text {
                    text: "Queue, monitor and manage your Google Drive transfers."
                    color: Theme.colors.mutedForeground
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.typography.sm
                }
            }
            AppButton {
                visible: Downloads.hasFinished
                variant: "outline"
                iconName: "list-x"
                text: "Clear finished"
                onClicked: {
                    Downloads.clearFinished()
                    root.pruneSelection()
                }
            }
        }

        // ---- New Download section header + panel ----
        // Visible only in merged mode (splitDownloadsPage = false)
        Text {
            id: newDownloadHeader
            objectName: "newDownloadHeader"
            Layout.fillWidth: true
            visible: !Settings.splitDownloadsPage
            text: "New Download"
            color: Theme.colors.foreground
            font.family: Theme.fontFamily
            font.pixelSize: Theme.typography.sm
            font.weight: Theme.typography.weightMedium
            Layout.margins: 0
        }

        AddDownloadPanel {
            Layout.fillWidth: true
            visible: !Settings.splitDownloadsPage
            Layout.margins: 0
        }

        // ---- Downloads Queue section header ----
        // Groups the stats and queue in merged mode; hidden when split.
        Text {
            id: downloadsQueueHeader
            objectName: "downloadsQueueHeader"
            Layout.fillWidth: true
            visible: !Settings.splitDownloadsPage
            text: "Downloads Queue"
            color: Theme.colors.foreground
            font.family: Theme.fontFamily
            font.pixelSize: Theme.typography.sm
            font.weight: Theme.typography.weightMedium
            Layout.margins: 0
        }

        StatsPanel {
            Layout.fillWidth: true
        }

        AppCard {
            Layout.fillWidth: true
            Layout.minimumHeight: 220
            Layout.preferredHeight: 280
            padding: 0
            visible: Downloads.totalCount === 0

            EmptyState {
                anchors.fill: parent
                iconName: "download"
                title: "No downloads yet"
                description: Settings.splitDownloadsPage
                             ? "Open the Add Download page to paste a Google Drive file or folder link."
                             : "Paste a Google Drive file or folder link above to start. Choose the account and destination for each transfer, then pause, resume or retry at any time."
            }
        }

        RowLayout {
            Layout.fillWidth: true
            visible: root.selectedCount > 0 && Downloads.totalCount > 0
            spacing: 8

            AppBadge {
                text: root.selectedCount + " selected"
                tone: "primary"
            }
            AppButton {
                variant: "outline"
                size: "sm"
                iconName: "pause"
                text: "Pause selected"
                onClicked: root.pauseSelection()
            }
            AppButton {
                variant: "outline"
                size: "sm"
                iconName: "x"
                text: "Cancel selected"
                onClicked: root.cancelSelection()
            }
            AppButton {
                variant: "outline"
                size: "sm"
                iconName: "list-x"
                text: "Clear done"
                onClicked: root.clearDoneSelection()
            }
            Item { Layout.fillWidth: true }
            AppButton {
                variant: "ghost"
                size: "sm"
                text: "Clear selection"
                onClicked: root.clearSelection()
            }
        }

        ListView {
            id: jobList
            Layout.fillWidth: true
            Layout.preferredHeight: contentHeight
            visible: Downloads.totalCount > 0
            interactive: false
            clip: false
            spacing: 10
            model: DownloadsModel
            boundsBehavior: Flickable.StopAtBounds

            delegate: JobRow {
                width: jobList.width
                job: model
                selected: root.selectedIds[String(job.id)] === true
                onSelectionToggled: function(jobId) { root.toggleSelection(jobId) }
                onExploreRequested: function(jobId) { jobExplorer.openForJob(jobId) }
            }
        }
        }
    }

    ExplorerDialog {
        id: jobExplorer
    }
}