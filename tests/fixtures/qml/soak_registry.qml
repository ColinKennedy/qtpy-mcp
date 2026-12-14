import QtQuick 2.15

Item {
    id: root
    objectName: "soakRoot"
    width: 320
    height: 200
    property int births: 0
    property int deaths: 0

    Rectangle {
        objectName: "permanentSentinel"
        width: 12
        height: 12
        color: "lime"
    }

    Loader {
        objectName: "editorLoader"
        active: false
        sourceComponent: Item {
            objectName: "editor"
            width: 200
            height: 100

            Repeater {
                model: 100
                delegate: Rectangle {
                    objectName: "transientField"
                    x: (index % 20) * 10
                    y: Math.floor(index / 20) * 10
                    width: 8
                    height: 8
                    color: "steelblue"
                    Component.onCompleted: root.births++
                    Component.onDestruction: root.deaths++
                }
            }
        }
    }
}
