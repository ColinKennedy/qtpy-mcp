import QtQuick 2.15

Item {
    id: root
    objectName: "lifetimeRoot"
    width: 180
    height: 100
    property int generation: 1
    property int destroyedCount: 0
    property int lastActivated: 0
    function changeRowKey(key) { rows.setProperty(0, "stableKey", key) }

    ListModel {
        id: rows
        ListElement { stableKey: 11 }
    }
    ListView {
        objectName: "identityList"
        x: 90
        width: 80
        height: 80
        model: rows
        delegate: Rectangle {
            objectName: "identityDelegate"
            width: 80
            height: 40
            property int modelKey: stableKey
            function activate() { root.lastActivated = modelKey }
        }
    }

    Loader {
        active: root.generation > 0
        sourceComponent: Component {
            Rectangle {
                objectName: "loadedChild"
                width: 80
                height: 40
                readonly property int modelKey: root.generation
                function activate() { root.lastActivated = modelKey }
                Component.onDestruction: root.destroyedCount++
            }
        }
    }
}
