import QtQuick 2.15
import QtQuick.Controls 2.15

ApplicationWindow {
    id: win
    width: 300
    height: 200
    visible: true
    title: "QmlDrop"

    property string dropped: ""
    property int dropCount: 0

    Rectangle {
        objectName: "zone"
        x: 20; y: 20; width: 160; height: 100
        color: area.containsDrag ? "lightgreen" : "lightgray"
        DropArea {
            id: area
            objectName: "dropArea"
            anchors.fill: parent
            onDropped: (drop) => {
                win.dropCount += 1
                win.dropped = drop.hasUrls ? drop.urls.join(",") : drop.text
                drop.acceptProposedAction()
            }
        }
    }
    Rectangle { objectName: "plain"; x: 200; y: 20; width: 80; height: 80; color: "tan" }
}
