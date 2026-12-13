import QtQuick 2.15
import Soak.Graph 1.0

Rectangle {
    id: viewport
    objectName: "graphViewport"
    width: 320
    height: 220
    color: "#222836"
    clip: true
    property real panX: 0
    property real panY: 0
    property real zoom: 1
    property int selectedPort: -1
    property int connections: 0

    PaintedGraph {
        objectName: "paintedGraph"
        x: viewport.panX
        y: viewport.panY
        width: 144
        height: 96
        transformOrigin: Item.TopLeft
        scale: viewport.zoom
        onPortSelected: port => viewport.selectedPort = port
        onPortsConnected: {
            edgeVisible = true
            viewport.connections++
        }
    }
}
