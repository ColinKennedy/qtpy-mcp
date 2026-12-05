import QtQuick 2.15
import QtQuick.Controls 2.15

ApplicationWindow {
    id: win
    width: 400
    height: 300
    visible: true
    title: "QmlParity"

    property string status: "idle"

    menuBar: MenuBar {
        objectName: "bar"
        Menu {
            objectName: "fileMenu"
            title: "&File"
            MenuItem { objectName: "openItem"; text: "Open"; onTriggered: win.status = "open" }
            MenuSeparator {}
            Menu {
                objectName: "exportMenu"
                title: "Export"
                MenuItem { objectName: "pngItem"; text: "PNG"; onTriggered: win.status = "png" }
            }
            MenuItem { objectName: "offItem"; text: "Disabled"; enabled: false }
        }
    }

    Action {
        id: saveAction
        objectName: "saveAction"
        text: "Save"
        onTriggered: win.status = "saved"
    }

    Column {
        spacing: 8
        Button {
            objectName: "hinted"
            text: "Hover me"
            ToolTip.text: "Does a thing"
            ToolTip.visible: hovered
        }
        Button { objectName: "saveButton"; action: saveAction }
        Slider { objectName: "slider"; from: 0; to: 100; value: 10; width: 200 }
        SpinBox { objectName: "spin"; from: 0; to: 10; value: 2 }
        ComboBox { objectName: "combo"; model: ["Red", "Green", "Blue"] }
        Label {
            objectName: "narrow"
            width: 40
            elide: Text.ElideRight
            text: "This label is far too long for forty pixels"
        }
    }
}
