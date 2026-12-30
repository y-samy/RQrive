import QtQuick

Rectangle {
    id: root
    property string text: ""
    property string tone: "neutral"
    property bool dot: false

    readonly property color toneColor: {
        switch (tone) {
        case "info": return Theme.colors.info
        case "success": return Theme.colors.success
        case "warning": return Theme.colors.warning
        case "danger": return Theme.colors.destructive
        case "primary": return Theme.colors.primary
        default: return Theme.colors.mutedForeground
        }
    }

    implicitWidth: badgeRow.implicitWidth + 16
    implicitHeight: 22
    radius: Theme.radii.full
    color: tone === "neutral"
           ? Theme.colors.muted
           : Qt.rgba(toneColor.r, toneColor.g, toneColor.b, 0.14)
    border.width: 1
    border.color: tone === "neutral"
                  ? Theme.colors.border
                  : Qt.rgba(toneColor.r, toneColor.g, toneColor.b, 0.35)

    Row {
        id: badgeRow
        anchors.centerIn: parent
        spacing: 5

        Rectangle {
            visible: root.dot
            width: 6
            height: 6
            radius: 3
            color: root.toneColor
            anchors.verticalCenter: parent.verticalCenter
        }
        Text {
            text: root.text
            color: root.tone === "neutral" ? Theme.colors.mutedForeground : root.toneColor
            font.family: Theme.fontFamily
            font.pixelSize: Theme.typography.xs
            font.weight: Theme.typography.weightMedium
            anchors.verticalCenter: parent.verticalCenter
        }
    }
}
