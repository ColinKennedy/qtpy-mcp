import QtQuick 2.15
import QtQuick.Controls 2.15

ApplicationWindow {
    id: win
    width: 300
    height: 200
    visible: true
    property int clicks: 0

    Rectangle {
        id: doomed
        objectName: "doomed"
        x: 10; y: 10; width: 60; height: 40
        MouseArea {
            objectName: "doomedArea"
            anchors.fill: parent
            onPressed: doomed.destroy()
            onClicked: win.clicks += 1
        }
    }

    FocusScope {
        objectName: "scope"
        x: 10; y: 80; width: 200; height: 40
        TextField { objectName: "first"; width: 90; focus: true }
        TextField { objectName: "second"; x: 100; width: 90 }
    }

    TextField { objectName: "locked"; x: 10; y: 140; width: 90; enabled: false }
    Item { objectName: "other"; x: 200; y: 10; width: 20; height: 20; focus: true }
}
