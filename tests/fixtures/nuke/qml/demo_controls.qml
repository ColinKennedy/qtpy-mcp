// A non-trivial Qt Quick app that lives in a Nuke window and uses QtQuick.Controls 2 (needs a QML import path: see tests/nuke/qml_modules.py).
//
// `bridge` is a Python QObject, see scripts/qml_host.py. State is exposed through
// properties and objectNames so tests can read and write it without pictures.
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Rectangle {
    id: root

    // For tests: close the popup without clicking, so a stuck modal never traps a later test.
    function closeAllPopups() { optionsPopup.close() }
    // For failure reports: what QML itself says about the popup.
    function popupState() {
        var parts = []
        function probe(label, read) {
            try { parts.push(label + "=" + read()) }
            catch (e) { parts.push(label + " THREW " + e) }
        }
        probe("visible", function() { return optionsPopup.visible })
        probe("opened", function() { return optionsPopup.opened })
        probe("contentChildren", function() { return optionsPopup.contentChildren.length })
        probe("contentItem", function() { return optionsPopup.contentItem })
        probe("contentItemChildren", function() { return optionsPopup.contentItem.children.length })
        probe("verboseCheck", function() { return verboseCheck })
        probe("verboseVisible", function() { return verboseCheck.visible })
        probe("verboseParent", function() { return verboseCheck.parent })
        probe("verboseWindow", function() { return verboseCheck.Window.window })
        return parts.join("; ")
    }
    objectName: "demoRoot"
    color: "#2b2b2b"
    implicitWidth: 420
    implicitHeight: 560

    property string status: "idle"
    property var dropped: []

    Connections {
        target: bridge
        function onHostValueChanged() {
            if (Math.abs(amountSlider.value - bridge.hostValue) > 0.001)
                amountSlider.value = bridge.hostValue
        }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 8
        spacing: 6

        TabBar {
            id: tabs
            objectName: "tabs"
            Layout.fillWidth: true
            TabButton { objectName: "tabControls"; text: "Controls" }
            TabButton { objectName: "tabNodes"; text: "Nodes" }
            TabButton { objectName: "tabLog"; text: "Log" }
        }

        StackLayout {
            currentIndex: tabs.currentIndex
            Layout.fillWidth: true
            Layout.fillHeight: true

            // ---- page 1: ordinary controls
            ColumnLayout {
                spacing: 8

                RowLayout {
                    Label { text: "Amount"; color: "white" }
                    Slider {
                        id: amountSlider
                        objectName: "amountSlider"
                        from: 0; to: 100; stepSize: 1; value: 25
                        Layout.fillWidth: true
                        onValueChanged: bridge.setAmount(value)
                    }
                    Label {
                        objectName: "amountLabel"
                        text: Math.round(amountSlider.value)
                        color: "white"
                    }
                }

                RowLayout {
                    Label { text: "Count"; color: "white" }
                    SpinBox { id: countSpin; objectName: "countSpin"; from: 0; to: 50; value: 3 }
                }

                RowLayout {
                    Label { text: "Name"; color: "white" }
                    TextField {
                        id: nameField
                        objectName: "nameField"
                        placeholderText: "node name"
                        Layout.fillWidth: true
                    }
                }

                RowLayout {
                    CheckBox { id: enabledCheck; objectName: "enabledCheck"; text: "Enabled"; checked: true }
                    Switch { id: wireSwitch; objectName: "wireSwitch"; text: "Wire" }
                }

                ComboBox {
                    id: modeCombo
                    objectName: "modeCombo"
                    model: ["Box", "Sphere", "Torus"]
                    Layout.fillWidth: true
                }

                Button {
                    id: createButton
                    objectName: "createButton"
                    text: "Create node"
                    enabled: nameField.text.length > 0 && enabledCheck.checked
                    onClicked: {
                        bridge.createNode(nameField.text, modeCombo.currentText)
                        root.status = "created " + nameField.text
                    }
                }

                Button {
                    objectName: "optionsButton"
                    text: "Options..."
                    onClicked: optionsPopup.open()
                }

                Label {
                    objectName: "statusLabel"
                    text: root.status
                    color: "#9cdcfe"
                }
                Item { Layout.fillHeight: true }
            }

            // ---- page 2: a model-driven list with drag and drop
            RowLayout {
                spacing: 8

                ListView {
                    id: nodeList
                    objectName: "nodeList"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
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
                        Label { anchors.centerIn: parent; text: modelData; color: "white" }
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
                    Layout.preferredWidth: 140
                    Layout.fillHeight: true
                    color: dropArea.containsDrag ? "#264f78" : "#1e1e1e"
                    border.color: "#888"
                    Label { anchors.top: parent.top; text: "Drop here"; color: "white" }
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
                    Label {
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
                id: logList
                objectName: "logList"
                clip: true
                model: 80
                delegate: Label {
                    objectName: "log_" + index
                    height: 24
                    text: "log line " + index
                    color: "white"
                }
            }
        }
    }

    Popup {
        id: optionsPopup
        objectName: "optionsPopup"
        anchors.centerIn: Overlay.overlay
        modal: true
        width: 240; height: 120
        ColumnLayout {
            anchors.fill: parent
            CheckBox { id: verboseCheck; objectName: "verboseCheck"; text: "Verbose" }
            Button { objectName: "closeOptions"; text: "Close"; onClicked: optionsPopup.close() }
        }
    }
}
