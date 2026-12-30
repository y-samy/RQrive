import QtQuick
import QtQuick.Controls
import QtQuick.Window

ComboBox {
    id: root
    property string labelRole: "label"
    property string valueField: "value"
    property string selectedValue: ""
    property bool invalid: false
    property int maxPopupHeight: 280
    signal valueActivated(string value)
    signal popupAboutToShow()

    readonly property string widestLabel: {
        if (!root.model) return ""
        var count = root.model.length !== undefined ? root.model.length : root.count
        var best = ""
        for (var i = 0; i < count; ++i) {
            var candidate = root.labelAt(i)
            if (candidate.length > best.length)
                best = candidate
        }
        return best
    }

    function labelAt(index) {
        if (!root.model || index < 0) return ""
        var item = root.model[index]
        if (item === undefined || item === null) return ""
        if (typeof item === "object") {
            if (root.labelRole && item[root.labelRole] !== undefined)
                return String(item[root.labelRole])
            return ""
        }
        return String(item)
    }

    function valueAt(index) {
        if (!root.model || index < 0) return ""
        var item = root.model[index]
        if (item === undefined || item === null) return ""
        if (typeof item === "object")
            return item[root.valueField] !== undefined ? String(item[root.valueField]) : ""
        return String(item)
    }

    function optionDisabled(index) {
        if (!root.model || index < 0) return false
        var item = root.model[index]
        return !!(item && typeof item === "object" && item.disabled === true)
    }

    function selectValue(value) {
        root.selectedValue = value
        root.syncIndex()
    }

    function syncIndex() {
        if (!root.model) { root.currentIndex = -1; return }
        var count = root.model.length !== undefined ? root.model.length : 0
        for (var i = 0; i < count; ++i) {
            if (valueAt(i) === root.selectedValue) {
                if (root.currentIndex !== i) root.currentIndex = i
                return
            }
        }
        if (count > 0 && root.currentIndex < 0) root.currentIndex = 0
    }

    Text {
        id: labelMeasure
        visible: false
        text: root.widestLabel
        font.family: Theme.fontFamily
        font.pixelSize: Theme.typography.body
    }

    implicitHeight: Theme.metrics.controlHeight
    // Size the control (and its popup) to the widest option so labels are not
    // elided whenever the surrounding layout has room.
    implicitWidth: Math.max(120, Math.ceil(labelMeasure.implicitWidth) + 52)
    font.family: Theme.fontFamily
    font.pixelSize: Theme.typography.body
    focusPolicy: Qt.StrongFocus
    hoverEnabled: true
    opacity: enabled ? 1.0 : 0.55
    Accessible.name: root.labelAt(root.currentIndex)
    ToolTip.visible: root.hovered && labelText.truncated && !comboPopup.visible
    ToolTip.text: root.labelAt(root.currentIndex)

    onModelChanged: Qt.callLater(syncIndex)
    onSelectedValueChanged: syncIndex()
    Component.onCompleted: syncIndex()
    onActivated: function(index) {
        if (root.optionDisabled(index)) {
            Qt.callLater(root.syncIndex)
            return
        }
        var value = root.valueAt(index)
        root.valueActivated(value)
    }

    background: Rectangle {
        radius: Theme.radii.md
        color: Theme.colors.background
        border.width: root.activeFocus ? Theme.borders.focus : Theme.borders.width
        border.color: root.invalid
                      ? Theme.colors.destructive
                      : (root.activeFocus ? Theme.colors.ring : Theme.colors.input)
        Behavior on border.color { ColorAnimation { duration: Theme.animationsEnabled ? 100 : 0 } }
    }

    contentItem: Text {
        id: labelText
        leftPadding: 12
        rightPadding: 32
        text: root.labelAt(root.currentIndex)
        color: root.enabled ? Theme.colors.foreground : Theme.colors.mutedForeground
        font.family: Theme.fontFamily
        font.pixelSize: Theme.typography.body
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }

    indicator: AppIcon {
        x: root.width - width - 10
        y: (root.height - height) / 2
        name: "chevron-down"
        size: 16
        color: Theme.colors.mutedForeground
    }

    delegate: ItemDelegate {
        id: optionItem
        required property var modelData
        required property int index
        readonly property bool isDisabled: root.optionDisabled(index)
        width: ListView.view ? ListView.view.width : root.width
        height: 34
        padding: 0
        enabled: !isDisabled
        hoverEnabled: true
        highlighted: root.highlightedIndex === index

        contentItem: Text {
            leftPadding: 10
            rightPadding: 10
            verticalAlignment: Text.AlignVCenter
            elide: Text.ElideRight
            text: root.labelRole && optionItem.modelData
                  && typeof optionItem.modelData === "object"
                  && optionItem.modelData[root.labelRole] !== undefined
                  ? String(optionItem.modelData[root.labelRole])
                  : String(optionItem.modelData)
            color: optionItem.isDisabled
                   ? Theme.colors.mutedForeground
                   : Theme.colors.popoverForeground
            opacity: optionItem.isDisabled ? 0.55 : 1.0
            font.family: Theme.fontFamily
            font.pixelSize: Theme.typography.sm
        }

        background: Rectangle {
            radius: Theme.radii.sm
            color: optionItem.hovered || optionItem.highlighted
                   ? Theme.colors.accent
                   : "transparent"
        }
    }

    function preparePopup() {
        var margin = 8
        var desired = Math.min(
            Math.max(1, root.count) * 34
            + Math.max(0, root.count - 1) * 2
            + 8,
            root.maxPopupHeight)
        var window = root.Window.window
        var windowHeight = window ? window.height : 0
        var windowWidth = window ? window.width : 0
        var sceneTop = root.mapToItem(null, 0, 0)
        var sceneBottom = root.mapToItem(null, 0, root.height)
        var below = windowHeight > 0 ? windowHeight - sceneBottom.y - margin : desired
        var above = windowHeight > 0 ? sceneTop.y - margin : desired
        // Menus flip above the control when there is not enough room below,
        // stay inside the window, and scroll only when the window is too short
        // to display every option at once.
        var openAbove = below < desired && above > below
        var available = openAbove ? above : below
        var height = desired
        if (windowHeight > 0)
            height = Math.max(36, Math.min(desired, available))
        comboPopup.y = openAbove ? -(height + 4) : root.height + 4
        comboPopup.height = height

        var needed = Math.max(root.width, Math.ceil(labelMeasure.implicitWidth) + 28)
        var width = needed
        if (windowWidth > 0)
            width = Math.min(width, Math.max(root.width, windowWidth - margin * 2))
        comboPopup.width = width
        var x = 0
        if (windowWidth > 0 && sceneTop.x + width > windowWidth - margin)
            x = -(sceneTop.x + width - (windowWidth - margin))
        if (windowWidth > 0 && sceneTop.x + x < margin)
            x = margin - sceneTop.x
        comboPopup.x = x
    }

    popup: Popup {
        id: comboPopup
        y: root.height + 4
        x: 0
        width: root.width
        height: Math.min(
                    Math.max(1, root.count) * 34
                    + Math.max(0, root.count - 1) * 2
                    + topPadding + bottomPadding,
                    root.maxPopupHeight)
        onAboutToShow: {
            root.preparePopup()
            root.popupAboutToShow()
        }
        onClosed: {
            Qt.callLater(function() {
                if (!comboPopup.visible && root.activeFocus)
                    root.focus = false
            })
        }
        padding: 4
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutsideParent

        contentItem: ListView {
            id: popupList
            clip: true
            width: comboPopup.availableWidth
            height: comboPopup.availableHeight
            model: root.popup.visible ? root.delegateModel : null
            currentIndex: root.highlightedIndex
            highlightMoveDuration: 0
            spacing: 2
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
        }

        background: Rectangle {
            color: Theme.colors.popover
            border.color: Theme.colors.border
            border.width: Theme.borders.width
            radius: Theme.radii.md
        }
    }
}
