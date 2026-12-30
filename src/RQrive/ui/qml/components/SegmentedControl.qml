import QtQuick

Rectangle {
    id: root
    property var options: []
    property string value: ""
    property bool expand: false
    signal selected(string value)

    implicitHeight: Theme.metrics.controlHeight
    implicitWidth: segmentRow.implicitWidth + 8
    radius: Theme.radii.md
    color: Theme.colors.muted
    border.width: Theme.borders.width
    border.color: Theme.colors.border

    Row {
        id: segmentRow
        anchors.centerIn: parent
        width: root.expand ? Math.max(0, root.width - 8) : implicitWidth
        spacing: 2

        Repeater {
            model: root.options

            delegate: Rectangle {
                id: segment
                required property var modelData
                required property int index
                readonly property string segValue: typeof modelData === "object" ? String(modelData.value) : String(modelData)
                readonly property string segLabel: typeof modelData === "object" ? String(modelData.label) : String(modelData)
                readonly property bool active: segValue === root.value
                readonly property bool hovered: hoverHandler.hovered
                readonly property int optionCount: Math.max(1, root.options ? root.options.length : 1)
                readonly property real baseWidth: Math.max(innerRow.implicitWidth, metricsText.implicitWidth + (segIcon.visible ? 20 : 0)) + 20

                // Reserve width for semibold text so switching active segment
                // never shifts neighboring options.
                width: root.expand
                       ? Math.max(0, (segmentRow.width - (optionCount - 1) * segmentRow.spacing) / optionCount)
                       : baseWidth
                height: Theme.metrics.controlHeight - 8
                radius: Theme.radii.sm
                color: active ? Theme.colors.background : "transparent"
                border.width: Theme.borders.width
                border.color: active ? Theme.colors.border : "transparent"

                Rectangle {
                    anchors.fill: parent
                    radius: parent.radius
                    color: Theme.colors.foreground
                    opacity: !segment.active && segment.hovered ? 0.08 : 0.0
                    Behavior on opacity { NumberAnimation { duration: Theme.animationsEnabled ? 100 : 0 } }
                }

                Text {
                    id: metricsText
                    visible: false
                    text: segment.segLabel
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.typography.xs
                    font.weight: Theme.typography.weightSemibold
                }

                Row {
                    id: innerRow
                    anchors.centerIn: parent
                    spacing: 6

                    AppIcon {
                        id: segIcon
                        visible: typeof segment.modelData === "object"
                                 && segment.modelData
                                 && segment.modelData.icon !== undefined
                                 && segment.modelData.icon !== ""
                        name: visible ? segment.modelData.icon : ""
                        size: 14
                        color: segment.active ? Theme.colors.foreground : Theme.colors.mutedForeground
                        anchors.verticalCenter: parent.verticalCenter
                    }
                    Text {
                        text: segment.segLabel
                        color: segment.active ? Theme.colors.foreground : Theme.colors.mutedForeground
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.typography.xs
                        font.weight: segment.active
                                     ? Theme.typography.weightSemibold
                                     : Theme.typography.weightMedium
                        anchors.verticalCenter: parent.verticalCenter
                    }
                }

                HoverHandler {
                    id: hoverHandler
                    cursorShape: Qt.PointingHandCursor
                }

                TapHandler {
                    onTapped: root.selected(segment.segValue)
                }
            }
        }
    }
}
