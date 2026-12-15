import QtQuick 2.15
import QtQuick.Controls 2.15

Rectangle {
    id: scene
    width: 240
    height: 180
    color: "#1d2329"
    property int pressCount: 0
    property alias popupOpen: popup.opened
    function dismissPopup() { popup.close() }
    Rectangle {
        objectName: "tapTarget"
        x: 24
        y: 30
        width: 60
        height: 40
        color: "#2b70d8"
        Rectangle {
            anchors.right: parent.right
            width: parent.width / 2
            height: parent.height
            color: "#22aa77"
        }
        MouseArea {
            anchors.fill: parent
            onClicked: {
                scene.pressCount += 1
                popup.open()
            }
        }
    }
    Popup {
        id: popup
        x: 120
        y: 80
        width: 90
        height: 60
        modal: false
        enter: Transition {}
        exit: Transition {}
        background: Rectangle { color: "#cc4455" }
    }
}
