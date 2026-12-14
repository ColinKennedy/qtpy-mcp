import QtQuick 2.15

Rectangle {
    id: root
    objectName: "root"
    width: 200
    height: 200
    color: "white"

    Loader {
        id: loader
        objectName: "loader"
        active: true
        sourceComponent: Rectangle {
            objectName: "victim"
            width: 100
            height: 100
            color: "orange"
            enabled: false
        }
    }
}
