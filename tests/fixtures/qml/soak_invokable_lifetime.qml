import QtQuick 2.15

Item {
    id: root
    width: 240
    height: 140
    property bool showEditor: false
    property int destroyedEditors: 0

    Loader {
        active: root.showEditor
        sourceComponent: Item {
            objectName: "slotEditor"
            property int lastValue: -1
            function assign(value: int): int {
                lastValue = value
                return lastValue
            }
            function addFour(a: int, b: int, c: int, d: int): int {
                return a + b + c + d
            }
            function inspectVariant(value): int {
                return value.saved[0]
            }
            Component.onDestruction: root.destroyedEditors++
        }
    }
}
