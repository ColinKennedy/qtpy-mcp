import QtQuick 2.15
import QtQuick.Controls 2.15

ApplicationWindow {
    id: win
    width: 320
    height: 240
    visible: true
    color: "#ffffff"

    Rectangle {
        objectName: "redBox"
        x: 10; y: 10; width: 100; height: 80
        color: "#ff0000"
    }
    Rectangle {
        objectName: "blueBox"
        x: 150; y: 10; width: 100; height: 80
        color: "#0000ff"
        Text { objectName: "blueLabel"; text: "Blue"; color: "white"; anchors.centerIn: parent }
    }
    Button {
        objectName: "okButton"
        text: "OK"
        x: 10; y: 120; width: 120; height: 40
    }
    Rectangle {
        objectName: "animBox"
        x: 150; y: 120; width: 60; height: 60
        color: "#00aa00"
        NumberAnimation on x { from: 150; to: 250; duration: 400; loops: Animation.Infinite }
    }
}
