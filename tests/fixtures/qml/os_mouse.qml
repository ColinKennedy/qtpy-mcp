import QtQuick 2.15

Rectangle {
    id: root
    objectName: "root"
    width: 300
    height: 200
    color: "#204060"
    property int clicks: 0
    property string lastButton: ""

    MouseArea {
        objectName: "target"
        x: 20
        y: 20
        width: 120
        height: 60
        acceptedButtons: Qt.AllButtons
        onClicked: function (mouse) {
            root.clicks += 1
            root.lastButton = mouse.button === Qt.RightButton ? "right" : "left"
        }

        Rectangle {
            anchors.fill: parent
            color: "#e0a030"
        }
    }
}
