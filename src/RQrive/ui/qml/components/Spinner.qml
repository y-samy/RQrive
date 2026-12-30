import QtQuick

Item {
    id: root
    property color color: Theme.colors.primary
    property int size: 20
    property bool running: true

    implicitWidth: size
    implicitHeight: size
    visible: running
    transformOrigin: Item.Center

    Canvas {
        id: canvas
        anchors.fill: parent
        onPaint: {
            var ctx = getContext("2d")
            ctx.reset()
            ctx.strokeStyle = root.color
            ctx.lineWidth = 2.2
            ctx.lineCap = "round"
            ctx.beginPath()
            ctx.arc(width / 2, height / 2, width / 2 - 2, 0, Math.PI * 1.5)
            ctx.stroke()
        }
        Connections {
            target: root
            function onColorChanged() { canvas.requestPaint() }
            function onSizeChanged() { canvas.requestPaint() }
        }
    }

    RotationAnimator on rotation {
        from: 0
        to: 360
        duration: 800
        loops: Animation.Infinite
        running: root.running && root.visible && Theme.animationsEnabled
    }
}
