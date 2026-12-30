import QtQuick
import QtQuick.Layouts

Rectangle {
    id: root
    property string iconName: ""
    property string label: ""
    property bool active: false
    property string badgeText: ""
    property string badgeTone: active ? "primary" : "neutral"
    signal clicked()

    implicitHeight: 38
    radius: Theme.radii.md
    color: active ? Theme.colors.sidebarAccent : "transparent"

    Rectangle {
        anchors.fill: parent
        radius: parent.radius
        color: Theme.colors.sidebarForeground
        opacity: !root.active && navHover.hovered ? 0.06 : 0.0
        Behavior on opacity { NumberAnimation { duration: Theme.animationsEnabled ? 100 : 0 } }
    }

    RowLayout {
        anchors.fill: parent
        anchors.leftMargin: 10
        anchors.rightMargin: 10
        spacing: 10

        AppIcon {
            name: root.iconName
            size: 17
            color: root.active ? Theme.colors.sidebarAccentForeground : Theme.colors.mutedForeground
        }
        Text {
            Layout.fillWidth: true
            text: root.label
            color: root.active ? Theme.colors.sidebarAccentForeground : Theme.colors.sidebarForeground
            font.family: Theme.fontFamily
            font.pixelSize: Theme.typography.sm
            font.weight: root.active ? Theme.typography.weightSemibold : Theme.typography.weightMedium
            elide: Text.ElideRight
        }
        AppBadge {
            visible: root.badgeText !== ""
            text: root.badgeText
            tone: root.badgeTone
        }
    }

    HoverHandler {
        id: navHover
        cursorShape: Qt.PointingHandCursor
    }

    TapHandler {
        onTapped: root.clicked()
    }
}
