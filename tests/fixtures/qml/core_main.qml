import QtQuick 2.15
import QtQuick.Controls 2.15

Item {
    id: root
    width: 480
    height: 720
    objectName: "root"
    property string status: "idle"

    component Card: Rectangle {
        id: card
        property string title: "untitled"
        property int clicks: 0
        signal activated(string what)
        width: 160
        height: 40
        color: "#dde"
        objectName: "card"

        function bump(n) {
            clicks += n
            activated(title)
            return clicks
        }

        Text {
            objectName: "cardTitle"
            anchors.centerIn: parent
            text: card.title
        }
        MouseArea {
            objectName: "cardArea"
            anchors.fill: parent
            onClicked: card.bump(1)
        }
    }

    Column {
        id: column
        objectName: "column"
        x: 10
        y: 10
        spacing: 8

        TextField {
            id: nameField
            objectName: "nameField"
            width: 200
            placeholderText: "Your name"
        }
        Button {
            id: saveButton
            objectName: "saveButton"
            text: "Save"
            onClicked: root.status = "saved:" + nameField.text
        }
        Button {
            objectName: "openPopup"
            text: "Open dialog"
            onClicked: confirmPopup.open()
        }
        Text {
            objectName: "statusLabel"
            text: "Status: " + root.status
        }

        Repeater {
            id: cards
            model: ["Alpha", "Beta", "Gamma"]
            delegate: Card {
                objectName: "card_" + index
                title: modelData
            }
        }

        Loader {
            id: loader
            objectName: "loader"
            sourceComponent: Component {
                Rectangle {
                    objectName: "loadedRect"
                    width: 120
                    height: 24
                    color: "orange"
                    Text { objectName: "loadedText"; text: "Loaded content" }
                }
            }
        }

        ListView {
            id: list
            objectName: "list"
            width: 200
            height: 120
            clip: true
            model: ListModel {
                ListElement { name: "one" }
                ListElement { name: "two" }
                ListElement { name: "three" }
                ListElement { name: "four" }
            }
            delegate: Rectangle {
                objectName: "row_" + index
                width: list.width
                height: 30
                color: index % 2 ? "#eee" : "#ccc"
                Text { objectName: "rowText_" + index; text: name }
            }
        }
    }

    Popup {
        id: confirmPopup
        objectName: "confirmPopup"
        x: 220
        y: 40
        width: 200
        height: 100
        modal: false
        Column {
            Label { objectName: "popupLabel"; text: "Really save?" }
            Button { objectName: "popupOk"; text: "OK"; onClicked: confirmPopup.close() }
        }
    }
}
