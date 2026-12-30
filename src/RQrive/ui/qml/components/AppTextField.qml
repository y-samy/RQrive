import QtQuick
import QtQuick.Controls

TextField {
    id: root
    property string leadingIcon: ""
    property bool invalid: false

    implicitHeight: Theme.metrics.controlHeight
    leftPadding: leadingIcon !== "" ? 34 : 12
    rightPadding: 12
    color: Theme.colors.foreground
    placeholderTextColor: Theme.colors.mutedForeground
    selectionColor: Theme.colors.primary
    selectedTextColor: Theme.colors.primaryForeground
    font.family: Theme.fontFamily
    font.pixelSize: Theme.typography.body
    selectByMouse: true
    verticalAlignment: TextInput.AlignVCenter
    focusPolicy: Qt.StrongFocus
    opacity: enabled ? 1.0 : 0.55

    component StyledMenuItem: MenuItem {
        id: styledItem
        implicitHeight: 32
        padding: 0
        hoverEnabled: true
        contentItem: Text {
            leftPadding: 10
            rightPadding: 10
            verticalAlignment: Text.AlignVCenter
            text: styledItem.text
            font.family: Theme.fontFamily
            font.pixelSize: Theme.typography.sm
            color: !styledItem.enabled
                   ? Theme.colors.mutedForeground
                   : (styledItem.highlighted ? Theme.colors.accentForeground : Theme.colors.popoverForeground)
            opacity: styledItem.enabled ? 1.0 : 0.42
        }
        background: Rectangle {
            radius: Theme.radii.sm
            color: styledItem.enabled && styledItem.highlighted ? Theme.colors.accent : "transparent"
        }
    }

    // Theme the right-click Cut/Copy/Paste/Select All context menu.
    TapHandler {
        acceptedButtons: Qt.RightButton
        onTapped: function(eventPoint) {
            root.forceActiveFocus()
            contextMenu.popup(eventPoint.position.x, eventPoint.position.y)
        }
    }

    Menu {
        id: contextMenu
        padding: 5
        enter: Transition {
            NumberAnimation {
                property: "opacity"
                from: 0.0
                to: 1.0
                duration: Theme.animationsEnabled ? 110 : 0
            }
        }
        exit: Transition {
            NumberAnimation {
                property: "opacity"
                from: 1.0
                to: 0.0
                duration: Theme.animationsEnabled ? 80 : 0
            }
        }
        background: Rectangle {
            implicitWidth: 168
            color: Theme.colors.popover
            border.width: Theme.borders.width
            border.color: Theme.colors.border
            radius: Theme.radii.lg
        }
        StyledMenuItem {
            text: "Undo"
            enabled: root.canUndo
            onTriggered: root.undo()
        }
        StyledMenuItem {
            text: "Redo"
            enabled: root.canRedo
            onTriggered: root.redo()
        }
        MenuSeparator {
            padding: 0
            topPadding: 4
            bottomPadding: 4
            contentItem: Rectangle {
                implicitHeight: 1
                color: Theme.colors.border
            }
        }
        StyledMenuItem {
            text: "Cut"
            enabled: root.selectedText.length > 0 && !root.readOnly
            onTriggered: root.cut()
        }
        StyledMenuItem {
            text: "Copy"
            enabled: root.selectedText.length > 0
            onTriggered: root.copy()
        }
        StyledMenuItem {
            text: "Paste"
            enabled: !root.readOnly && root.canPaste
            onTriggered: root.paste()
        }
        MenuSeparator {
            padding: 0
            topPadding: 4
            bottomPadding: 4
            contentItem: Rectangle {
                implicitHeight: 1
                color: Theme.colors.border
            }
        }
        StyledMenuItem {
            text: "Select all"
            enabled: root.length > 0
            onTriggered: root.selectAll()
        }
    }

    background: Rectangle {
        radius: Theme.radii.md
        color: Theme.colors.background
        border.width: root.activeFocus ? Theme.borders.focus : Theme.borders.width
        border.color: root.invalid
                      ? Theme.colors.destructive
                      : (root.activeFocus ? Theme.colors.ring : Theme.colors.input)
        Behavior on border.color { ColorAnimation { duration: Theme.animationsEnabled ? 100 : 0 } }

        AppIcon {
            visible: root.leadingIcon !== ""
            name: root.leadingIcon
            size: 16
            color: Theme.colors.mutedForeground
            x: 11
            anchors.verticalCenter: parent.verticalCenter
        }
    }
}
