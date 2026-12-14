import QtQuick 2.15
import QtQuick.Controls 2.15

// Plain Item root so it fits a QQuickView and a QQuickWidget as well as a window.
Item {
    id: root
    objectName: "bgRoot"
    width: 320
    height: 260
    property int clicks: 0
    property string status: "idle"
    property real ticker: 0

    Column {
        spacing: 6
        anchors.fill: parent
        anchors.margins: 8
        Button {
            objectName: "button"
            text: "Click me"
            onClicked: { root.clicks += 1; root.status = "clicked" }
        }
        TextField { objectName: "field"; width: 200 }
        Rectangle {
            objectName: "area"; width: 120; height: 40; color: "tan"
            MouseArea {
                objectName: "mouseArea"; anchors.fill: parent; hoverEnabled: true
                onEntered: root.status = "hover"
                onDoubleClicked: root.status = "double"
            }
        }
        Rectangle {
            id: mover; objectName: "mover"; width: 10; height: 10; color: "red"
            NumberAnimation on x { from: 0; to: 100; duration: 600; loops: Animation.Infinite; running: true }
        }
    }
    Timer { interval: 50; running: true; repeat: true; onTriggered: root.ticker += 1 }
}
