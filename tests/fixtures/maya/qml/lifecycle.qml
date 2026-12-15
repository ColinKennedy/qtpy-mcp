import QtQuick 2.15

Rectangle {
    id: root
    objectName: "lcQmlRoot"
    width: 280
    height: 160
    color: "#2060a0"
    property int clicks: 0

    Text {
        id: label
        objectName: "lcQmlLabel"
        anchors.centerIn: parent
        color: "white"
        text: "clicks " + root.clicks
    }

    MouseArea {
        objectName: "lcQmlArea"
        anchors.fill: parent
        onClicked: root.clicks += 1
    }

    // Keeps the scene graph busy while the host opens and closes it.
    Rectangle {
        objectName: "lcQmlSpinner"
        width: 20
        height: 20
        color: "orange"
        y: 10
        NumberAnimation on x { from: 0; to: 240; duration: 600; loops: Animation.Infinite }
    }
}
