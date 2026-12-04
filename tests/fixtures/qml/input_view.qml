import QtQuick
import QtQuick.Controls
import Qt.labs.qmlmodels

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
        model: TableModel {
            TableModelColumn { display: "name" }
            TableModelColumn { display: "qty" }
            rows: [
                { name: "apple", qty: "3" }, { name: "pear", qty: "5" },
                { name: "plum", qty: "7" }, { name: "fig", qty: "9" },
                { name: "kiwi", qty: "11" }, { name: "lime", qty: "13" }
            ]
        }
        delegate: Rectangle {
            required property string display
            required property int row
            implicitWidth: 100; implicitHeight: 30
            color: "white"
            Text { text: parent.display; anchors.centerIn: parent }
            MouseArea { anchors.fill: parent; onClicked: root.picked = parent.display }
        }
    }
}
