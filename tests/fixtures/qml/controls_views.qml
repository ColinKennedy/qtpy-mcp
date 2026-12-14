import QtQuick
import QtQuick.Controls
import QtQml.Models

ApplicationWindow {
    width: 420
    height: 760
    visible: true
    title: "ControlsViews"

    Column {
        spacing: 4
        SwipeView {
            objectName: "swipe"
            width: 300; height: 40
            Label { objectName: "firstPage"; text: "alpha" }
            Label { text: "beta" }
            Label { text: "gamma" }
        }
        StackView {
            objectName: "stack"
            width: 300; height: 30
            initialItem: Label { objectName: "stackRoot"; text: "root" }
        }
        ScrollView {
            objectName: "scroll"
            width: 300; height: 60
            Column {
                Repeater {
                    model: 30
                    Label { text: "item " + index }
                }
            }
        }
        ListView {
            objectName: "big"
            width: 300; height: 100; clip: true
            model: 50000
            delegate: ItemDelegate { width: ListView.view.width; text: "Row " + index }
        }
        TableView {
            objectName: "table"
            width: 300; height: 100; clip: true
            columnSpacing: 1; rowSpacing: 1
            model: ListModel {
                ListElement { name: "apple" }
                ListElement { name: "pear" }
                ListElement { name: "plum" }
            }
            selectionModel: ItemSelectionModel {}
            delegate: Rectangle {
                required property bool selected
                implicitWidth: 80; implicitHeight: 24
                color: selected ? "lightblue" : "white"
                Text { text: model.name }
            }
        }
    }
}
