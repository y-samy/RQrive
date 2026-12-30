import QtQuick

Item {
    id: root
    property real value: 0
    property bool indeterminate: false
    property color barColor: Theme.colors.primary

    implicitHeight: 6
    height: 6

    Rectangle {
        id: track
        anchors.fill: parent
        radius: height / 2
        color: Theme.colors.muted
        clip: true

        Rectangle {
            visible: !root.indeterminate
            height: parent.height
            radius: height / 2
            color: root.barColor
            width: Math.max(0, Math.min(1, root.value)) * track.width
            Behavior on width { NumberAnimation { duration: Theme.animationsEnabled ? 120 : 0; easing.type: Easing.OutCubic } }
        }

        Rectangle {
            id: runner
            visible: root.indeterminate
            height: parent.height
            width: Math.max(36, track.width * 0.3)
            radius: height / 2
            color: root.barColor

            NumberAnimation on x {
                running: root.indeterminate && root.visible && Theme.animationsEnabled
                loops: Animation.Infinite
                from: -runner.width
                to: track.width
                duration: 1100
                easing.type: Easing.InOutQuad
            }
        }
    }
}
