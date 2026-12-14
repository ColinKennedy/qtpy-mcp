import QtQuick 2.15

Item {
    width: 200
    height: 20

    // One-pixel black and white vertical stripes: any honest half-size downscale is grey.
    Repeater {
        model: 100
        Rectangle {
            x: index * 2
            width: 1
            height: 20
            color: "#000000"
        }
    }
    Rectangle { z: -1; anchors.fill: parent; color: "#ffffff" }
}
