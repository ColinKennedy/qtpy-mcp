import QtQuick 2.15
import QtQuick.Controls 2.15

Rectangle {
    id: root
    objectName: "animatedRoot"
    width: 360
    height: 280
    color: "#202830"
    property int tick: 0
    property int destroyedCount: 0
    Timer {
        interval: 20; running: true; repeat: true
        onTriggered: { root.tick++; canvas.requestPaint() }
    }
    Rectangle {
        objectName: "spinner"
        x: 40; y: 30; width: 45; height: 45; color: "orange"
        layer.enabled: true
        NumberAnimation on rotation { from: 0; to: 360; duration: 700; loops: Animation.Infinite }
        states: State { when: root.tick % 2 === 0; PropertyChanges { target: spinnerLabel; opacity: 0.4 } }
        transitions: Transition { NumberAnimation { property: "opacity"; duration: 40 } }
        Text { id: spinnerLabel; text: "spin"; anchors.centerIn: parent }
    }
    Canvas {
        id: canvas
        objectName: "paintedCanvas"
        x: 120; y: 10; width: 100; height: 70
        onPaint: {
            var context = getContext("2d")
            context.fillStyle = root.tick % 2 ? "red" : "blue"
            context.fillRect(0, 0, width, height)
        }
    }
    Loader {
        asynchronous: true
        active: root.tick % 3 !== 0
        x: 240; y: 10
        sourceComponent: Rectangle {
            width: 40; height: 40; color: "lime"
            Component.onDestruction: root.destroyedCount++
        }
    }
    ListView {
        objectName: "virtualList"
        x: 10; y: 100; width: 180; height: 160
        clip: true
        model: 1000
        contentY: root.tick % 20 * 20
        Behavior on contentY { NumberAnimation { duration: 15 } }
        delegate: Rectangle {
            width: 180; height: 20
            color: index % 2 ? "white" : "gray"
            Text { text: "row " + index }
        }
    }
    Repeater {
        model: root.tick % 5
        Rectangle { x: 210 + index * 22; y: 120; width: 20; height: 20; color: "cyan" }
    }
    Rectangle {
        objectName: "landmark"
        x: 240; y: 200; width: 50; height: 50; color: "#ed127a"
    }
}
