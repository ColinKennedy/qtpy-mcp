import QtQuick 2.15
import QtQuick.Controls 2.15

Item {
    id: root
    width: 320
    height: 400
    property int taps: 0
    property string picked: ""

    Rectangle {
        id: pad
        objectName: "pad"
        x: 10; y: 10; width: 100; height: 50; color: "lightblue"
        MouseArea { anchors.fill: parent; onClicked: root.taps += 1 }
    }
    TextInput {
        objectName: "input"
        x: 10; y: 70; width: 200; height: 24
    }
    Row {
        x: 10; y: 100; spacing: 4
        Repeater {
            id: rep
            objectName: "rep"
            model: ["a", "b", "c"]
            delegate: Rectangle {
                required property string modelData
                objectName: "rep_" + modelData
                width: 30; height: 30; color: "orange"
                MouseArea { anchors.fill: parent; onClicked: root.picked = parent.modelData }
            }
        }
    }
    TableView {
        id: table
        objectName: "table"
        x: 10; y: 140; width: 240; height: 120; clip: true
        columnSpacing: 2; rowSpacing: 2
        // ListModel keeps the fixture on core QtQml (Qt.labs.qmlmodels is not in every wheel).
        model: ListModel {
            ListElement { name: "apple" }
            ListElement { name: "pear" }
            ListElement { name: "plum" }
            ListElement { name: "fig" }
            ListElement { name: "kiwi" }
            ListElement { name: "lime" }
        }
        delegate: Rectangle {
            required property string name
            required property int row
            implicitWidth: 100; implicitHeight: 30
            color: "white"
            Text { text: parent.name; anchors.centerIn: parent }
            MouseArea { anchors.fill: parent; onClicked: root.picked = parent.name }
        }
    }
}
