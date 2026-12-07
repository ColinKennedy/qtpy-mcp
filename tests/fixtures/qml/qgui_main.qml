import QtQuick 2.15
import QtQuick.Window 2.15
Window {
    width: 640
    height: 320
    visible: true
    title: "QGuiApplication fixture"

    TextInput {
        id: entry
        objectName: "entry"
        x: 32
        y: 40
        width: 500
        height: 40
        text: "Ready"
    }

    Rectangle {
        x: 32
        y: 100
        width: 180
        height: 60
        color: "#408060"
        Text { anchors.centerIn: parent; text: "Click" }
        MouseArea {
            objectName: "button"
            anchors.fill: parent
            onClicked: entry.text = "Clicked"
        }
    }
}
