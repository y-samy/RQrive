import QtQuick
import QtQuick.Effects

Item {
    id: root
    property string name: ""
    property color color: Theme.colors.foreground
    property int size: 18

    implicitWidth: size
    implicitHeight: size

    Image {
        id: iconImage
        anchors.fill: parent
        source: root.name ? "../assets/icons/" + root.name + ".svg" : ""
        sourceSize.width: root.size * 2
        sourceSize.height: root.size * 2
        fillMode: Image.PreserveAspectFit
        smooth: true
        layer.enabled: root.name !== ""
        layer.effect: MultiEffect {
            colorization: 1.0
            colorizationColor: root.color
        }
    }
}
