import QtQuick 2.15

Item {
    id: root
    objectName: "lifetimeRoot"
    width: 180
    height: 100
    property int generation: 1
    property int destroyedCount: 0
    property int lastActivated: 0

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
