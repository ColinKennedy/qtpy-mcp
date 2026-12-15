// A 1000-row ListView and a running animation: for screenshots and GIFs under load.
import QtQuick
import QtQuick.Controls

Rectangle {
    id: root
    objectName: "demoRoot"
    color: "#202020"
    implicitWidth: 420
    implicitHeight: 560

    // present only so the host script can find a "nameField" like the other demos
    TextField { objectName: "nameField"; visible: false }

    Rectangle {
        id: spinner
        objectName: "spinner"
        x: 8; y: 8; width: 40; height: 40; color: "orange"
        RotationAnimation on rotation { from: 0; to: 360; duration: 800; loops: Animation.Infinite; running: true }
        NumberAnimation on x { from: 8; to: 300; duration: 1500; loops: Animation.Infinite; running: true }
    }

    ListView {
        id: list
        objectName: "bigList"
        anchors { left: parent.left; right: parent.right; top: parent.top; bottom: parent.bottom; topMargin: 60 }
        clip: true
        model: 1000
        delegate: Rectangle {
            objectName: "big_" + index
            width: list.width
            height: 28
            color: index % 2 ? "#303030" : "#383838"
            Label { anchors.verticalCenter: parent.verticalCenter; x: 8; text: "row " + index; color: "white" }
        }
    }
}
