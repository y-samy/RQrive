import QtQuick

Rectangle {
    id: root
    property string name: ""
    property string email: ""
    property real hue: 220
    property int size: 36
    property string initials: ""

    function computeInitials() {
        var source = (initials || name || "").trim()
        if (!source) source = (email || "").trim()
        if (!source) return "?"
        var parts = source.replace(/[_\.]/g, " ").split(/\s+/).filter(function(part) { return part.length > 0 })
        if (parts.length >= 2)
            return (parts[0].charAt(0) + parts[1].charAt(0)).toUpperCase()
        var local = source.split("@")[0]
        return local.substring(0, 2).toUpperCase() || "?"
    }

    width: size
    height: size
    radius: width / 2
    color: Qt.hsla(((hue % 360) + 360) % 360 / 360, 0.52, 0.42, 1)

    Text {
        anchors.centerIn: parent
        text: root.computeInitials()
        color: "#ffffff"
        font.family: Theme.fontFamily
        font.pixelSize: Math.max(10, Math.round(root.size * 0.38))
        font.weight: Theme.typography.weightSemibold
    }
}
