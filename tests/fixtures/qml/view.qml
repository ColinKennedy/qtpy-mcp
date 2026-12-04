import QtQuick 2.15

Item {
    id: root
    width: 240
    height: 120
    property string label: "default"
    Component.onCompleted: console.log("label=" + label)

    Text {
        objectName: "viewLabel"
        anchors.centerIn: parent
        text: root.label
    }
}
