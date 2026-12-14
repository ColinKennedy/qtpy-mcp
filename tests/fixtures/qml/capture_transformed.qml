import QtQuick 2.15

Item {
    width: 400
    height: 300

    Rectangle { anchors.fill: parent; color: "#ffffff" }
    // Draws as 100x100 at (125, 75): scale grows around the centre.
    Rectangle {
        objectName: "scaledBox"
        x: 150; y: 100; width: 50; height: 50
        color: "#ff0000"
        scale: 2
    }
    // Rotated 90 degrees about the top-left corner: draws as 20x100 at (0, 20).
    Rectangle {
        objectName: "rotatedBox"
        x: 20; y: 20; width: 100; height: 20
        color: "#00ff00"
        rotation: 90
        transformOrigin: Item.TopLeft
    }
}
