import QtQuick 2.15
import QtQuick.Controls 2.15

// Legal QML whose geometry is not a normal finite rectangle. Every inspection tool must
// still walk the whole scene: one odd item must not fail a snapshot or a layout check.
Item {
    id: root
    objectName: "root"
    width: 400
    height: 300

    Rectangle {
        objectName: "infiniteHeight"
        x: 10; y: 10
        width: 50
        height: Infinity
        color: "red"
    }
    Rectangle {
        objectName: "nanWidth"
        x: 0 / 0; y: 20
        width: 0 / 0
        height: 20
        color: "green"
    }
    Rectangle {
        objectName: "negativeInfinity"
        x: -Infinity; y: -Infinity
        width: 10; height: 10
        color: "blue"
    }
    Rectangle {
        objectName: "huge"
        x: 1e10; y: -1e10
        width: 1e9; height: 1e9
        color: "yellow"
    }
    Rectangle {
        objectName: "scaledToNothing"
        width: 40; height: 40
        scale: 0
        rotation: 1e9
        TapHandler { onTapped: root.objectName = "tapped" }
    }
    Button {
        objectName: "okButton"
        x: 100; y: 100
        text: "OK"
    }
}
