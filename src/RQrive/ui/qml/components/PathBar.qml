import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Destination folder path bar with integrated up and browse icon buttons.
Rectangle {
    id: root
    property alias text: field.text
    property alias placeholderText: field.placeholderText
    property bool invalid: false
    property bool upEnabled: true
    readonly property bool editing: field.activeFocus

    signal textEdited()
    signal accepted()
    signal upRequested()
    signal browseRequested()

    implicitHeight: Theme.metrics.controlHeight
    radius: Theme.radii.md
    color: Theme.colors.background
    border.width: editing ? Theme.borders.focus : Theme.borders.width
    border.color: invalid
                  ? Theme.colors.destructive
                  : (editing ? Theme.colors.ring : Theme.colors.input)
    Behavior on border.color { ColorAnimation { duration: Theme.animationsEnabled ? 100 : 0 } }

    function focusField() {
        field.forceActiveFocus()
    }

    RowLayout {
        anchors.fill: parent
        anchors.leftMargin: 10
        anchors.rightMargin: 4
        anchors.topMargin: 3
        anchors.bottomMargin: 3
        spacing: 4

        AppIcon {
            name: "folder"
            size: 16
            color: Theme.colors.mutedForeground
        }

        TextField {
            id: field
            Layout.fillWidth: true
            Layout.fillHeight: true
            leftPadding: 0
            rightPadding: 2
            topPadding: 0
            bottomPadding: 0
            color: Theme.colors.foreground
            placeholderTextColor: Theme.colors.mutedForeground
            selectionColor: Theme.colors.primary
            selectedTextColor: Theme.colors.primaryForeground
            font.family: Theme.fontFamily
            font.pixelSize: Theme.typography.body
            selectByMouse: true
            verticalAlignment: TextInput.AlignVCenter
            focusPolicy: Qt.StrongFocus
            background: Rectangle { color: "transparent" }
            onTextEdited: root.textEdited()
            onAccepted: root.accepted()
        }

        AppButton {
            variant: "ghost"
            size: "sm"
            iconName: "arrow-up"
            implicitWidth: 28
            implicitHeight: 28
            enabled: root.upEnabled
            onClicked: root.upRequested()
            Accessible.name: "Up one folder"
            ToolTip.visible: hovered
            ToolTip.text: "Up one folder"
        }

        AppButton {
            variant: "ghost"
            size: "sm"
            iconName: "folder-open"
            implicitWidth: 28
            implicitHeight: 28
            onClicked: root.browseRequested()
            Accessible.name: "Browse for folder"
            ToolTip.visible: hovered
            ToolTip.text: "Browse for folder"
        }
    }
}
