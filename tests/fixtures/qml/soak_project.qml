import QtQuick 2.15
import QtQuick.Controls 2.15

Item {
    id: panel
    objectName: project.documentId
    width: 340
    height: 200
    property int nextBirth: 0
    property int currentBirth: editor.item ? editor.item.birth : 0
    property bool popupOpen: editor.item ? editor.item.confirmationOpen : false

    Rectangle {
        anchors.fill: parent
        color: "#26344d"
    }

    Loader {
        id: editor
        asynchronous: true
        anchors.fill: parent
        sourceComponent: Item {
            id: form
            property int birth: 0
            Component.onCompleted: birth = ++panel.nextBirth
            property bool confirmationOpen: confirmation.opened

            TextField {
                id: draft
                objectName: "recordDraft"
                x: 12
                y: 12
                width: 215
                Component.onCompleted: text = project.value
            }

            Rectangle {
                x: 280; y: 140; width: 36; height: 36
                color: project.documentId === "projectA" ? "#59b6df" : "#d68b56"
            }

            Popup {
                id: confirmation
                objectName: "confirmSave"
                x: 80; y: 75; width: 150; height: 52
                modal: false
                contentItem: Label { text: "Confirm record"; color: "black" }
            }

            function beginSave() {
                confirmation.open()
            }

            function finishSave(accept: bool) {
                project.decide(draft.text, form.birth, accept)
                confirmation.close()
            }
        }
    }

    function setEditorVisible(visible: bool) {
        editor.visible = visible
    }

    function replaceEditor() {
        editor.active = false
        editor.active = true
    }

    function beginSave() {
        editor.item.beginSave()
    }

    function finishSave(accept: bool) {
        editor.item.finishSave(accept)
    }
}
