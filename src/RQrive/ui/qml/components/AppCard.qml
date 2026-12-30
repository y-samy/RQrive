import QtQuick

Rectangle {
    id: root
    property int padding: Theme.metrics.padding
    default property alias content: contentArea.data

    color: Theme.colors.card
    radius: Theme.radii.lg
    border.width: Theme.borders.width
    border.color: Theme.colors.border
    Behavior on color { ColorAnimation { duration: Theme.animationsEnabled ? 180 : 0; easing.type: Easing.InOutQuad } }
    Behavior on border.color { ColorAnimation { duration: Theme.animationsEnabled ? 180 : 0; easing.type: Easing.InOutQuad } }

    Item {
        id: contentArea
        anchors.fill: parent
        anchors.margins: root.padding
    }
}
