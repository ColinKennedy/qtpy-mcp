import QtQuick 2.15
import QtQuick.Controls 2.15

ApplicationWindow {
    id: win
    width: 200
    height: 120
    visible: true
    property string status: "idle"

    Rectangle {
        objectName: "under"
        x: 10; y: 10; width: 100; height: 40; color: "red"
        MouseArea { anchors.fill: parent; onClicked: win.status = "under-hit" }
    }
    Rectangle {
        objectName: "over"
        x: 10; y: 10; width: 100; height: 40; color: "blue"
        TapHandler { onTapped: win.status = "over-tapped" }
    }
}
