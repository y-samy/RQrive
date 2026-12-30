import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Popup {
    id: root
    property string title: ""
    property string description: ""
    property bool showCloseButton: true
    default property alias body: bodyArea.data

    modal: true
    focus: true
    closePolicy: Popup.CloseOnEscape
    anchors.centerIn: Overlay.overlay
    width: Math.min(560, Overlay.overlay ? Overlay.overlay.width - 48 : 560)
    padding: 24
    topPadding: 20
    bottomPadding: 20
    implicitHeight: layout.implicitHeight + topPadding + bottomPadding

    Overlay.modal: Rectangle { color: Theme.colors.overlay }

    enter: Transition { NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Theme.animationsEnabled ? 120 : 0 } }
    exit: Transition { NumberAnimation { property: "opacity"; from: 1; to: 0; duration: Theme.animationsEnabled ? 90 : 0 } }

    background: Rectangle {
        radius: Theme.radii.xl
        color: Theme.colors.popover
        border.width: Theme.borders.width
        border.color: Theme.colors.border
    }

    contentItem: ColumnLayout {
        id: layout
        spacing: 14
        width: root.availableWidth

        RowLayout {
            Layout.fillWidth: true
            spacing: 12

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 4

                Text {
                    Layout.fillWidth: true
                    visible: root.title !== ""
                    text: root.title
                    color: Theme.colors.popoverForeground
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.typography.h2
                    font.weight: Theme.typography.weightSemibold
                    elide: Text.ElideRight
                }
                Text {
                    Layout.fillWidth: true
                    visible: root.description !== ""
                    text: root.description
                    color: Theme.colors.mutedForeground
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.typography.sm
                    wrapMode: Text.WordWrap
                    lineHeight: 1.25
                }
            }

            AppButton {
                visible: root.showCloseButton
                variant: "ghost"
                size: "sm"
                iconName: "x"
                Layout.alignment: Qt.AlignTop
                onClicked: root.close()
            }
        }

        ColumnLayout {
            id: bodyArea
            Layout.fillWidth: true
            spacing: 12
        }
    }
}
