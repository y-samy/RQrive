import QtQuick
import QtQuick.Layouts

AppCard {
    id: root
    padding: 12
    implicitHeight: statsColumn.implicitHeight + padding * 2

    component StatLine: RowLayout {
        property string label: ""
        property string value: "0"
        property string hint: ""
        property string iconName: "activity"
        property string tone: "neutral"

        readonly property color toneColor: {
            switch (tone) {
            case "info": return Theme.colors.info
            case "success": return Theme.colors.success
            case "warning": return Theme.colors.warning
            case "danger": return Theme.colors.destructive
            default: return Theme.colors.mutedForeground
            }
        }

        Layout.fillWidth: true
        spacing: 10

        AppIcon {
            name: iconName
            size: 16
            color: toneColor
        }
        Text {
            text: label
            color: Theme.colors.foreground
            font.family: Theme.fontFamily
            font.pixelSize: Theme.typography.sm
            font.weight: Theme.typography.weightMedium
            Layout.preferredWidth: 88
        }
        Text {
            Layout.fillWidth: true
            text: hint
            color: Theme.colors.mutedForeground
            font.family: Theme.fontFamily
            font.pixelSize: Theme.typography.xs
            elide: Text.ElideRight
        }
        Text {
            text: value
            color: Theme.colors.foreground
            font.family: Theme.monoFontFamily
            font.pixelSize: Theme.typography.body
            font.weight: Theme.typography.weightSemibold
            horizontalAlignment: Text.AlignRight
        }
    }

    ColumnLayout {
        id: statsColumn
        anchors.fill: parent
        spacing: 6

        StatLine {
            label: "Active"
            value: String(Downloads.activeCount)
            hint: {
                if (Downloads.runningCount > 0 && Downloads.queuedCount > 0)
                    return Downloads.runningCount + " running, " + Downloads.queuedCount + " queued"
                if (Downloads.queuedCount > 0)
                    return Downloads.queuedCount + " queued"
                return Downloads.runningCount + " running now"
            }
            iconName: "activity"
            tone: "info"
        }
        Rectangle {
            Layout.fillWidth: true
            height: 1
            color: Theme.colors.border
        }
        StatLine {
            label: "Completed"
            value: String(Downloads.completedCount)
            hint: Downloads.completedItemsCount > 0
                  ? Downloads.completedItemsCount + (Downloads.completedItemsCount === 1 ? " file finished" : " files finished")
                  : "Finished transfers"
            iconName: "check"
            tone: "success"
        }
        Rectangle {
            Layout.fillWidth: true
            height: 1
            color: Theme.colors.border
        }
        StatLine {
            label: "Paused"
            value: String(Downloads.pausedCount)
            hint: Downloads.pausedItemsCount > 0
                  ? Downloads.pausedItemsCount + (Downloads.pausedItemsCount === 1 ? " item paused" : " items paused")
                  : "Resume any time"
            iconName: "pause"
            tone: "warning"
        }
        Rectangle {
            Layout.fillWidth: true
            height: 1
            color: Theme.colors.border
        }
        StatLine {
            label: "Failed"
            value: String(Downloads.failedCount)
            hint: Downloads.failedItemsCount > 0
                  ? Downloads.failedItemsCount + (Downloads.failedItemsCount === 1 ? " item failed" : " items failed")
                  : "Retry from the queue"
            iconName: "alert-triangle"
            tone: "danger"
        }
        Rectangle {
            Layout.fillWidth: true
            height: 1
            color: Theme.colors.border
        }
        StatLine {
            label: "Canceled"
            value: String(Downloads.canceledCount)
            hint: Downloads.canceledItemsCount > 0
                  ? Downloads.canceledItemsCount + (Downloads.canceledItemsCount === 1 ? " item canceled" : " items canceled")
                  : "Canceled transfers"
            iconName: "x"
            tone: "neutral"
        }
    }
}
