// A non-trivial Qt Quick app for a Nuke window, built from plain QtQuick only.
//
// An untouched Nuke ships no QML module folders: QtQuick.Controls, QtQuick.Layouts and Popup
// do not exist there (importing them fails with "module is not installed"), while ``import
// QtQuick`` works. So every control here is made from Rectangle, MouseArea, TextInput and
// friends, the way a pipeline QML app has to be in such a host. ``component`` needs Qt 5.15,
// the Qt of the oldest Nuke supported.
//
// `bridge` is a Python QObject, see scripts/qml_host.py. State is exposed through properties
// and objectNames so tests can read and write it without pictures.
import QtQuick

Rectangle {
    id: root
    objectName: "demoRoot"
    color: "#2b2b2b"
    implicitWidth: 420
    implicitHeight: 560

    property string status: "idle"
    property var dropped: []

    // For tests: close the options popup without clicking.
    function closeAllPopups() { optionsPopup.visible = false }

    component Slide: Item {
        id: slide
        property real from: 0
        property real to: 100
        property real value: 25
        property real stepSize: 1
        implicitHeight: 26
        function setFrom(x) {
            var t = Math.max(0, Math.min(1, x / width))
            var v = from + (to - from) * t
            value = Math.round(v / stepSize) * stepSize
        }
        Rectangle { width: parent.width; height: 4; radius: 2; color: "#666"; anchors.verticalCenter: parent.verticalCenter }
        Rectangle {
            id: handle
            objectName: "handle"
            width: 16; height: 16; radius: 8; color: "#4aa3ff"
            anchors.verticalCenter: parent.verticalCenter
            x: (slide.width - width) * (slide.value - slide.from) / (slide.to - slide.from)
        }
        MouseArea {
            anchors.fill: parent
            onPressed: function(m) { slide.setFrom(m.x) }
            onPositionChanged: function(m) { if (pressed) slide.setFrom(m.x) }
        }
    }

    component Btn: Rectangle {
        id: btn
        property alias text: label.text
        signal clicked()
        width: 110; height: 34; radius: 3
        color: !enabled ? "#444" : (area.pressed ? "#2d6aa8" : "#3c7fc4")
        opacity: enabled ? 1.0 : 0.5
        Text { id: label; anchors.centerIn: parent; color: "white" }
        MouseArea { id: area; anchors.fill: parent; enabled: btn.enabled; onClicked: btn.clicked() }
    }

    Connections {
        target: bridge
        function onHostValueChanged() {
            if (Math.abs(amountSlider.value - bridge.hostValue) > 0.001)
                amountSlider.value = bridge.hostValue
        }
    }

    Column {
        anchors.fill: parent
        anchors.margins: 8
        spacing: 6

        Row {
            id: tabs
            objectName: "tabs"
            property int currentIndex: 0
            spacing: 2
            Repeater {
                model: ["Controls", "Nodes", "Log"]
                delegate: Rectangle {
                    objectName: "tab" + modelData
                    width: 100; height: 28
                    color: tabs.currentIndex === index ? "#4a4a4a" : "#333"
                    Text { anchors.centerIn: parent; text: modelData; color: "white" }
                    MouseArea { anchors.fill: parent; onClicked: tabs.currentIndex = index }
                }
            }
        }

        // ---- page 1: ordinary controls
        Column {
            visible: tabs.currentIndex === 0
            spacing: 8
            width: parent.width

            Row {
                spacing: 8
                Text { text: "Amount"; color: "white"; width: 60; anchors.verticalCenter: parent.verticalCenter }
                Slide {
                    id: amountSlider
                    objectName: "amountSlider"
                    width: 250
                    value: 25
                    onValueChanged: bridge.setAmount(value)
                }
                Text {
                    objectName: "amountLabel"
                    text: Math.round(amountSlider.value)
                    color: "white"
                    anchors.verticalCenter: parent.verticalCenter
                }
            }

            Row {
                spacing: 8
                Text { text: "Name"; color: "white"; width: 60; anchors.verticalCenter: parent.verticalCenter }
                Rectangle {
                    width: 250; height: 30; color: "#1e1e1e"; border.color: "#888"
                    TextInput {
                        id: nameField
                        objectName: "nameField"
                        anchors.fill: parent; anchors.margins: 5
                        color: "white"; selectByMouse: true
                        Text {
                            visible: nameField.text.length === 0 && !nameField.activeFocus
                            text: "node name"; color: "#777"
                        }
                    }
                }
            }

            Row {
                spacing: 12
                Rectangle {
                    id: enabledCheck
                    objectName: "enabledCheck"
                    property bool checked: true
                    width: 24; height: 24; color: "#1e1e1e"; border.color: "#888"
                    Text { anchors.centerIn: parent; text: "x"; color: "white"; visible: enabledCheck.checked }
                    MouseArea { anchors.fill: parent; onClicked: enabledCheck.checked = !enabledCheck.checked }
                }
                Text { text: "Enabled"; color: "white"; anchors.verticalCenter: parent.verticalCenter }
                Btn {
                    id: modeButton
                    objectName: "modeButton"
                    property var modes: ["Box", "Sphere", "Torus"]
                    property int index: 0
                    text: modes[index]
                    onClicked: index = (index + 1) % modes.length
                }
            }

            Btn {
                id: createButton
                objectName: "createButton"
                text: "Create node"
                enabled: nameField.text.length > 0 && enabledCheck.checked
                onClicked: {
                    bridge.createNode(nameField.text, modeButton.text)
                    root.status = "created " + nameField.text
                }
            }

            Btn {
                objectName: "optionsButton"
                text: "Options..."
                onClicked: optionsPopup.visible = true
            }

            Text { objectName: "statusLabel"; text: root.status; color: "#9cdcfe" }
        }

        // ---- page 2: a model-driven list with drag and drop
        Row {
            visible: tabs.currentIndex === 1
            spacing: 8
            width: parent.width
            height: 360

            ListView {
                id: nodeList
                objectName: "nodeList"
                width: 220; height: parent.height
                clip: true
                cacheBuffer: 4000  // keep a row alive while it is dragged out of the list
                interactive: false  // a Flickable would steal the press before a row drag starts
                model: bridge.nodeNames
                delegate: Rectangle {
                    id: row
                    objectName: "row_" + modelData
                    width: nodeList.width
                    height: 32
                    color: dragArea.pressed ? "#555" : "#3c3c3c"
                    property string nodeName: modelData
                    Drag.active: dragArea.drag.active
                    Drag.source: row
                    Drag.hotSpot.x: width / 2
                    Drag.hotSpot.y: height / 2
                    Text { anchors.centerIn: parent; text: modelData; color: "white" }
                    MouseArea {
                        id: dragArea
                        anchors.fill: parent
                        drag.target: row
                        drag.axis: Drag.XAndYAxis
                        onReleased: row.Drag.drop()
                    }
                }
            }

            Rectangle {
                id: dropZone
                objectName: "dropZone"
                width: 140; height: parent.height
                color: dropArea.containsDrag ? "#264f78" : "#1e1e1e"
                border.color: "#888"
                Text { anchors.top: parent.top; text: "Drop here"; color: "white" }
                DropArea {
                    id: dropArea
                    objectName: "dropArea"
                    anchors.fill: parent
                    onDropped: function(drop) {
                        var name = drop.source ? drop.source.nodeName
                                               : (drop.hasText ? drop.text : "")
                        if (name !== "") {
                            root.dropped = root.dropped.concat([name])
                            bridge.noteDrop(name)
                            root.status = "dropped " + name
                        }
                    }
                }
                Text {
                    objectName: "droppedLabel"
                    anchors.centerIn: parent
                    text: root.dropped.join(",")
                    color: "#ce9178"
                    wrapMode: Text.Wrap
                    width: parent.width - 8
                }
            }
        }

        // ---- page 3: a long scrollable list
        ListView {
            visible: tabs.currentIndex === 2
            objectName: "logList"
            width: parent.width; height: 360
            clip: true
            model: 80
            delegate: Text {
                objectName: "log_" + index
                height: 24
                text: "log line " + index
                color: "white"
            }
        }
    }

    // A modal "popup" made from plain items (QtQuick.Controls' Popup does not exist here).
    Item {
        id: optionsPopup
        objectName: "optionsPopup"
        anchors.fill: parent
        visible: false
        z: 100
        MouseArea { anchors.fill: parent }  // modal: swallows clicks outside the box
        Rectangle { anchors.fill: parent; color: "#80000000" }
        Rectangle {
            width: 240; height: 120; anchors.centerIn: parent
            color: "#3a3a3a"; border.color: "#888"
            Column {
                anchors.fill: parent; anchors.margins: 10; spacing: 10
                Row {
                    spacing: 10
                    Rectangle {
                        id: verboseCheck
                        objectName: "verboseCheck"
                        property bool checked: false
                        width: 24; height: 24; color: "#1e1e1e"; border.color: "#888"
                        Text { anchors.centerIn: parent; text: "x"; color: "white"; visible: verboseCheck.checked }
                        MouseArea { anchors.fill: parent; onClicked: verboseCheck.checked = !verboseCheck.checked }
                    }
                    Text { text: "Verbose"; color: "white"; anchors.verticalCenter: parent.verticalCenter }
                }
                Btn { objectName: "closeOptions"; text: "Close"; onClicked: optionsPopup.visible = false }
            }
        }
    }
}
