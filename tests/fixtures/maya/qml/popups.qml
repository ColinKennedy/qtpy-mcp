// Popups of every kind inside a Maya-hosted window: ComboBox, Menu (opened by a right click),
// ToolTip and a modal Dialog. State is exposed through properties and objectNames.
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Rectangle {
    id: root
    objectName: "demoRoot"
    color: "#2b2b2b"
    implicitWidth: 420
    implicitHeight: 560

    property string status: "idle"

    function closeAllPopups() { ctx.close(); dlg.close(); combo.popup.close() }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 8
        spacing: 8

        // present only so the host script can find a "nameField" like the other demos
        TextField { objectName: "nameField"; placeholderText: "unused"; Layout.fillWidth: true }

        ComboBox {
            id: combo
            objectName: "colorCombo"
            model: ["Red", "Green", "Blue"]
            Layout.fillWidth: true
            onActivated: root.status = "picked " + currentText
        }

        Rectangle {
            objectName: "menuArea"
            Layout.preferredWidth: 140
            Layout.preferredHeight: 40
            color: "#444"
            Label { anchors.centerIn: parent; text: "Right click"; color: "white" }
            MouseArea {
                anchors.fill: parent
                acceptedButtons: Qt.RightButton
                onClicked: ctx.popup()
            }
            Menu {
                id: ctx
                objectName: "contextMenu"
                MenuItem { objectName: "copyItem"; text: "Copy"; onTriggered: root.status = "copied" }
                MenuItem { objectName: "pasteItem"; text: "Paste"; onTriggered: root.status = "pasted" }
                Menu {
                    title: "More"
                    MenuItem { objectName: "deepItem"; text: "Deep"; onTriggered: root.status = "deep" }
                }
            }
        }

        Button {
            id: tipButton
            objectName: "tipButton"
            text: "Hover me"
            hoverEnabled: true
            ToolTip.visible: hovered
            ToolTip.text: "a tip"
        }

        Button { objectName: "dialogButton"; text: "Dialog"; onClicked: dlg.open() }

        Label { objectName: "statusLabel"; text: root.status; color: "#9cdcfe" }
        Item { Layout.fillHeight: true }
    }

    Dialog {
        id: dlg
        objectName: "confirmDialog"
        title: "Sure?"
        modal: true
        anchors.centerIn: Overlay.overlay
        standardButtons: Dialog.Ok | Dialog.Cancel
        contentItem: Label { text: "Really?" }
        onAccepted: root.status = "accepted"
        onRejected: root.status = "rejected"
    }
}
