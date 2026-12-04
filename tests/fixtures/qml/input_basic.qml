import QtQuick 2.15
import QtQuick.Controls 2.15

ApplicationWindow {
    id: win
    width: 480
    height: 640
    visible: true
    title: "QmlInput"

    property int clicks: 0
    property int doubleClicks: 0
    property string lastKey: ""
    property string hovered: "none"
    property string status: "idle"

    Column {
        spacing: 6
        anchors.fill: parent
        anchors.margins: 8

        Button {
            id: btn
            objectName: "button"
            text: "Click me"
            onClicked: { win.clicks += 1; win.status = "clicked" }
        }

        Rectangle {
            objectName: "area"
            width: 120; height: 40; color: "tan"
            MouseArea {
                id: ma
                objectName: "mouseArea"
                anchors.fill: parent
                hoverEnabled: true
                acceptedButtons: Qt.LeftButton | Qt.RightButton
                onDoubleClicked: win.doubleClicks += 1
                onEntered: win.hovered = "in"
                onExited: win.hovered = "out"
            }
        }

        TextField {
            id: field
            objectName: "field"
            width: 200
            Keys.onPressed: (e) => { if (e.key === Qt.Key_F5) win.lastKey = "F5" }
        }

        CheckBox { objectName: "check"; text: "Check" }
        Switch { objectName: "switch"; text: "Switch" }
        Slider { objectName: "slider"; from: 0; to: 100; value: 10; width: 200 }
        SpinBox { objectName: "spin"; from: 0; to: 10; value: 2 }
        ComboBox { objectName: "combo"; model: ["Red", "Green", "Blue"] }
        TabBar {
            objectName: "tabs"
            width: 240
            TabButton { text: "One" }
            TabButton { text: "Two" }
        }

        Rectangle {
            objectName: "menuArea"
            width: 80; height: 30; color: "lightgray"
            Menu {
                id: ctx
                MenuItem { text: "Copy"; onTriggered: win.status = "copied" }
                MenuItem { text: "Paste" }
            }
            MouseArea {
                anchors.fill: parent
                acceptedButtons: Qt.RightButton
                onClicked: ctx.popup()
            }
        }
        Rectangle {
            id: spinner
            objectName: "spinner"
            width: 10; height: 10
            NumberAnimation on x { objectName: "anim"; from: 0; to: 100; duration: 100000; running: true }
        }
        Item {
            width: 100; height: 30
            Rectangle {
                id: coveredRect
                objectName: "covered"
                anchors.fill: parent; color: "red"
                MouseArea { anchors.fill: parent; onClicked: win.status = "covered-hit" }
            }
            Rectangle {
                objectName: "cover"; anchors.fill: parent; color: "blue"
                MouseArea { anchors.fill: parent }
            }
        }
        Rectangle {
            objectName: "invisible"; width: 50; height: 20; visible: false
            MouseArea { anchors.fill: parent }
        }

        ListView {
            id: list
            objectName: "list"
            width: 300; height: 150; clip: true
            model: 40
            delegate: ItemDelegate {
                required property int index
                objectName: "row" + index
                width: ListView.view.width
                text: "Row " + index
                onClicked: win.status = "row" + index
            }
        }
    }

    Button {
        objectName: "openDialog"
        x: 300; y: 8
        text: "Dialog"
        onClicked: dlg.open()
    }
    Dialog {
        id: dlg
        objectName: "dialog"
        title: "Hello"
        modal: true
        anchors.centerIn: parent
        standardButtons: Dialog.Ok | Dialog.Cancel
        contentItem: Label { text: "Sure?" }
        onAccepted: win.status = "accepted"
    }
}
