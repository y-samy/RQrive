import QtQuick
import QtQuick.Controls

Button {
    id: root
    property string variant: "primary"
    property string iconName: ""
    property string size: "md"

    readonly property bool small: size === "sm"
    readonly property bool iconOnly: text === "" && iconName !== ""
    readonly property color bgColor: {
        switch (variant) {
        case "secondary": return Theme.colors.secondary
        case "outline": return "transparent"
        case "ghost": return "transparent"
        case "destructive": return Theme.colors.destructive
        case "success": return Theme.colors.success
        case "warning": return Theme.colors.warning
        default: return Theme.colors.primary
        }
    }
    readonly property color fgColor: {
        switch (variant) {
        case "secondary": return Theme.colors.secondaryForeground
        case "outline": return Theme.colors.foreground
        case "ghost": return Theme.colors.foreground
        case "destructive": return Theme.colors.destructiveForeground
        case "success": return Theme.colors.successForeground
        case "warning": return Theme.colors.warningForeground
        default: return Theme.colors.primaryForeground
        }
    }

    implicitHeight: small ? 30 : Theme.metrics.controlHeight
    implicitWidth: iconOnly
                   ? implicitHeight
                   : Math.max(implicitHeight, buttonRow.implicitWidth + (small ? 20 : 28))
    padding: 0
    hoverEnabled: true
    focusPolicy: Qt.StrongFocus
    opacity: enabled ? 1.0 : 0.45
    Accessible.name: text !== "" ? text : iconName

    font.family: Theme.fontFamily
    font.pixelSize: small ? Theme.typography.xs : Theme.typography.sm
    font.weight: Theme.typography.weightMedium

    background: Rectangle {
        radius: Theme.radii.md
        color: root.bgColor
        border.width: root.activeFocus
                      ? Theme.borders.focus
                      : ((root.variant === "outline" || root.variant === "secondary") ? Theme.borders.width : 0)
        border.color: root.activeFocus
                      ? Theme.colors.ring
                      : (root.variant === "outline" ? Theme.colors.border : "transparent")

        Rectangle {
            anchors.fill: parent
            radius: parent.radius
            color: Theme.colors.foreground
            opacity: root.enabled && root.hovered ? 0.07 : (root.enabled && root.pressed ? 0.12 : 0)
            Behavior on opacity { NumberAnimation { duration: Theme.animationsEnabled ? 90 : 0 } }
        }
    }

    contentItem: Item {
        Row {
            id: buttonRow
            anchors.centerIn: parent
            spacing: 6

            AppIcon {
                visible: root.iconName !== ""
                name: root.iconName
                size: root.small ? 14 : 16
                color: root.fgColor
                anchors.verticalCenter: parent.verticalCenter
            }
            Text {
                visible: root.text !== ""
                text: root.text
                color: root.fgColor
                font.family: Theme.fontFamily
                font.pixelSize: root.small ? Theme.typography.xs : Theme.typography.sm
                font.weight: Theme.typography.weightMedium
                anchors.verticalCenter: parent.verticalCenter
            }
        }
    }
}
