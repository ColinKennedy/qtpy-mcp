import QtQuick 2.15

// Items that QML destroys on a timer while a probe wait loop is polling them (QTMCP wait
// stress): a Loader whose content disappears and a Repeater whose delegates are removed.
Item {
    id: root
    width: 320
    height: 240
    property bool alive: true

    Timer {
        interval: 120; running: true
        onTriggered: root.alive = false
    }

    Loader {
        objectName: "loader"
        anchors.fill: parent
        active: root.alive
        sourceComponent: Rectangle {
            objectName: "doomed"
            property int value: 0
            color: "lightgreen"
            Text { objectName: "doomed_text"; text: "doomed" }
            NumberAnimation on x {
                objectName: "doomed_anim"
                from: 0; to: 10; duration: 5000; running: true
            }
        }
    }

    Repeater {
        objectName: "rep"
        model: root.alive ? 3 : 0
        delegate: Rectangle {
            objectName: "rep_item"
            property int value: 0
            x: 100 + index * 30; y: 10; width: 20; height: 20
            color: "orange"
        }
    }
}
