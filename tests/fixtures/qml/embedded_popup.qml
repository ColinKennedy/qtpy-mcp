// A scene with a Popup, for a QQuickView embedded with QWidget.createWindowContainer.
// Opening and closing a popup in such a view, then QQuickWindow.grabWindow(), crashed Nuke 17.
import QtQuick 2.15
import QtQuick.Controls 2.15

Item {
    id: root
    objectName: "embeddedRoot"
    width: 300
    height: 200

    Rectangle {
        objectName: "embeddedBox"
        anchors.fill: parent
        color: "#3366cc"
    }

    Popup {
        id: popup
        objectName: "embeddedPopup"
        x: 40
        y: 40
        width: 120
        height: 80
        enter: Transition { NumberAnimation { property: "opacity"; from: 0; to: 1; duration: 100 } }
        exit: Transition { NumberAnimation { property: "opacity"; to: 0; duration: 100 } }
        Rectangle { anchors.fill: parent; color: "#cc3333" }
    }
}
