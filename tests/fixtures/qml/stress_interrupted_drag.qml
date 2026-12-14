import QtQuick 2.15

Item {
    id: root
    width: 300
    height: 200
    property int clicks: 0
    property bool pointerDown: area.pressed
    signal gestureBegan()
    Rectangle { anchors.fill: parent; color: "#3366cc" }
    MouseArea {
        id: area
        anchors.fill: parent
        onPressed: root.gestureBegan()
        onClicked: root.clicks++
    }
}
