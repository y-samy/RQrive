import QtQuick
import QtQuick.Controls

Item {
    id: root
    property string iconName: "download"
    property string title: ""
    property string description: ""
    property string actionText: ""
    signal actionClicked()

    implicitHeight: column.implicitHeight + 64
    height: implicitHeight

    Column {
        id: column
        anchors.centerIn: parent
        width: Math.min(440, parent.width - 32)
        spacing: 12

        Rectangle {
            width: 56
            height: 56
            radius: 16
            color: Theme.colors.muted
            anchors.horizontalCenter: parent.horizontalCenter

            AppIcon {
                anchors.centerIn: parent
                name: root.iconName
                size: 26
                color: Theme.colors.mutedForeground
            }
        }
        Text {
            width: parent.width
            horizontalAlignment: Text.AlignHCenter
            text: root.title
            color: Theme.colors.foreground
            font.family: Theme.fontFamily
            font.pixelSize: Theme.typography.h2
            font.weight: Theme.typography.weightSemibold
            wrapMode: Text.WordWrap
        }
        Text {
            width: parent.width
            visible: root.description !== ""
            horizontalAlignment: Text.AlignHCenter
            text: root.description
            color: Theme.colors.mutedForeground
            font.family: Theme.fontFamily
            font.pixelSize: Theme.typography.sm
            wrapMode: Text.WordWrap
            lineHeight: 1.3
        }
        Item { width: 1; height: 4 }
        AppButton {
            visible: root.actionText !== ""
            anchors.horizontalCenter: parent.horizontalCenter
            text: root.actionText
            iconName: "plus"
            onClicked: root.actionClicked()
        }
    }
}
