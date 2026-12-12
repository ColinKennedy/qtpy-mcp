import QtQuick 2.15
import QtQuick.Controls 2.15

// Stock-only churn: Loader, Repeater and ListView delegates are created and destroyed on
// timers while snapshot and click run against it (QTMCP-010 stress).
Item {
    id: root
    width: 480
    height: 400
    property int taps: 0
    property int buttonTaps: 0
    property int destroyedChildren: 0
    property int tick: 0

    Timer {
        interval: 7; running: true; repeat: true
        onTriggered: root.tick += 1
    }

    Loader {
        id: loader
        objectName: "loader"
        x: 0; y: 0; width: 240; height: 120
        active: root.tick % 3 !== 0
        sourceComponent: Rectangle {
            Component.onDestruction: root.destroyedChildren += 1
            color: "lightgreen"
            TextArea { objectName: "loaded_area"; anchors.fill: parent; text: "loaded" }
            TapHandler { onTapped: root.taps += 1 }
        }
    }

    Row {
        x: 250; y: 0
        Repeater {
            objectName: "rep"
            model: 1 + root.tick % 6
            delegate: Rectangle {
                width: 30; height: 30; color: "orange"
                MouseArea { anchors.fill: parent; onClicked: root.taps += 1 }
            }
        }
    }

    ListView {
        objectName: "list"
        x: 0; y: 130; width: 240; height: 200
        clip: true
        model: 2 + root.tick % 12
        delegate: Rectangle {
            width: ListView.view.width; height: 24
            color: index % 2 ? "white" : "lightgray"
            Text { text: "row " + index }
            TapHandler { onTapped: root.taps += 1 }
        }
    }

    Button {
        objectName: "tap"
        x: 260; y: 60; width: 100; height: 40
        text: "Tap"
        onClicked: root.buttonTaps += 1
    }
}
