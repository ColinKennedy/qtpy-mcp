import QtQuick 2.15

Item {
    id: panel
    width: 320
    height: 180
    property int requested: 0
    property int statusCode: editor.status
    property string loadedKeys: ""

    Loader {
        id: editor
        asynchronous: true
        anchors.fill: parent
        onLoaded: panel.loadedKeys += item.modelKey + ";"
    }

    function loadEditor(key: string, fail: bool) {
        editor.source = ""
        requested++
        editor.setSource(fail ? "soak_missing_editor.qml" : "soak_async_editor.qml",
                         {"modelKey": key, "birth": requested})
    }

    function unloadEditor() {
        editor.source = ""
    }
}
