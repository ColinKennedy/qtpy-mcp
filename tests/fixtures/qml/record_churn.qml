import QtQuick 2.15
import QtQuick.Controls 2.15

Item {
    id: root
    width: 300
    height: 200
    property int tick: 0

    function destroyDoomed() { doomed.destroy() }

    Rectangle { anchors.fill: parent; color: "#ffffff" }
    Rectangle { id: doomed; objectName: "doomed"; x: 10; y: 10; width: 60; height: 60; color: "#ff0000" }
    Loader {
        x: 100; y: 10; width: 80; height: 80
        sourceComponent: root.tick % 2 === 0 ? green : blue
    }
    Component { id: green; Rectangle { color: "#00ff00" } }
    Component { id: blue; Rectangle { color: "#0000ff" } }
    ListView {
        x: 200; y: 10; width: 80; height: 160
        model: churn
        delegate: Rectangle { width: 80; height: 20; color: index % 2 ? "#ff00ff" : "#00ffff" }
    }
    ListModel { id: churn }
    Timer {
        interval: 30; running: true; repeat: true
        onTriggered: { root.tick++; churn.append({}); if (churn.count > 6) churn.remove(0) }
    }
    Popup {
        id: pop
        x: 20; y: 120; width: 100; height: 50
        background: Rectangle { color: "#000000" }
    }
    Timer { interval: 100; running: true; repeat: true; onTriggered: pop.opened ? pop.close() : pop.open() }
}
