// A scene whose size the test chooses, for the performance-scaling tests: ``flatCount`` small
// Rectangles in a grid (a wide scene) and ``chainDepth`` items nested inside each other (a deep
// scene). Both are set from the test after load so one fixture serves every size.
import QtQuick 2.15

Rectangle {
    id: root
    objectName: "bigRoot"
    width: 600
    height: 400
    color: "#223"

    property int flatCount: 0
    property int chainDepth: 0
    // Shifts every cell right so most of them stick out of the window (many layout issues).
    property int spill: 0
    // One column of cells, one per row, instead of the grid (many reading-order rows).
    property bool column: false
    onChainDepthChanged: buildChain(chainDepth)

    function buildChain(levels) {
        var comp = Qt.createComponent("data:text/plain,import QtQuick 2.15\nItem { width: 40; height: 40 }")
        var parentItem = chainHost
        for (var i = 0; i < levels; i++)
            parentItem = comp.createObject(parentItem, { objectName: "chain" + i })
        return levels
    }

    Item { id: chainHost; objectName: "chainHost"; x: 500; y: 300; width: 40; height: 40 }

    Repeater {
        model: root.flatCount
        Rectangle {
            objectName: "cell" + index
            x: root.column ? 0 : (index % 60) * 10 + root.spill
            y: root.column ? index * 10 : Math.floor(index / 60) % 40 * 10
            width: 8
            height: 8
            color: index % 2 ? "tomato" : "steelblue"
        }
    }
}
