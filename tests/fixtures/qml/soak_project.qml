import QtQuick 2.15
import QtQuick.Controls 2.15
import Soak.Graph 1.0

Item {
    id: panel
    objectName: project.documentId
    width: 340
    height: 200
    property int nextBirth: 0
    property int currentBirth: editor.item ? editor.item.birth : 0
    property bool draftEdge: editor.item ? editor.item.draftEdge : false
    property int edgeGestures: editor.item ? editor.item.edgeGestures : 0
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
            property bool draftEdge: false
            property bool previousEdge: false
            property bool nextEdge: false
            property int edgeGestures: 0
            Component.onCompleted: {
                birth = ++panel.nextBirth
                draftEdge = project.connected
            }

            PaintedGraph {
                x: 20
                y: 72
                width: 144
                height: 96
                edgeVisible: form.draftEdge
                onPortsConnected: {
                    form.previousEdge = form.draftEdge
                    form.nextEdge = !form.draftEdge
                    form.draftEdge = form.nextEdge
                    form.edgeGestures++
                }
            }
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
                project.decide(draft.text, form.birth, accept, form.draftEdge)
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

    function undoEdge() {
        editor.item.draftEdge = editor.item.previousEdge
    }

    function redoEdge() {
        editor.item.draftEdge = editor.item.nextEdge
    }

    function beginSave() {
        editor.item.beginSave()
    }

    function finishSave(accept: bool) {
        editor.item.finishSave(accept)
    }
}
