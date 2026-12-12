// A scene for the "hostile QML" tests: a chain of nested items deeper than Python's recursion
// limit, items with no visible area, and an item a Loader destroys on demand.
import QtQuick 2.15

Rectangle {
    id: root
    objectName: "deepRoot"
    width: 400
    height: 300
    color: "#223"

    // Set from the test: how many nested items to build (a method call needs no Q_ARG that way).
    property int deepLevels: 0
    onDeepLevelsChanged: buildDeep(deepLevels)

    function buildDeep(levels) {
        var comp = Qt.createComponent("data:text/plain,import QtQuick 2.15\nItem { width: 50; height: 50 }")
        var parentItem = deepHost
        for (var i = 0; i < levels; i++)
            parentItem = comp.createObject(parentItem, { objectName: "deep" + i })
        return levels
    }
    function dropLoaded() { loader.sourceComponent = null }

    Item { id: deepHost; objectName: "deepHost"; width: 50; height: 50 }
    Item { objectName: "zeroSize"; x: 10; y: 10; width: 0; height: 0 }
    Rectangle { objectName: "offWindow"; x: -5000; y: -5000; width: 40; height: 40; color: "green" }
    Rectangle { objectName: "visibleBox"; x: 100; y: 100; width: 60; height: 40; color: "orange" }
    Loader {
        id: loader
        objectName: "loader"
        sourceComponent: Rectangle { objectName: "loaded"; width: 30; height: 30; color: "pink" }
    }
}
