import QtQuick

Rectangle {
    id: root
    objectName: "root"
    width: 240
    height: 160
    color: "#336699"

    Rectangle {
        id: box
        objectName: "box"
        x: 20
        y: 20
        width: 80
        height: 40
        color: "orange"
    }

    Text {
        objectName: "label"
        x: 20
        y: 80
        text: "Hello QML"
    }
}
