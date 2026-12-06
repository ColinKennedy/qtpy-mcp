import QtQuick 2.15
import QtQuick.Controls 2.15

// A small scene for a QQuickWidget in a window that is never the active window (as in a DCC
// host): text input, a slider, a draggable row with a drop zone, and a modal popup.
Item {
    id: root
    width: 400
    height: 400
    property string dropped: ""

    TextField { objectName: "field"; x: 10; y: 10; width: 200 }

    Slider {
        objectName: "slider"
        x: 10; y: 60; width: 200
        from: 0; to: 100; stepSize: 1; value: 10
    }

    Rectangle {
        id: row
        objectName: "row"
        x: 10; y: 120; width: 80; height: 30
        color: "#c0392b"
        property string nodeName: "row"
        Drag.active: rowMouse.drag.active
        Drag.source: row
        MouseArea {
            id: rowMouse
            anchors.fill: parent
            drag.target: row
            onReleased: row.Drag.drop()
        }
    }

    Rectangle {
        objectName: "zone"
        x: 200; y: 120; width: 150; height: 150
        color: "#2980b9"
        DropArea {
            anchors.fill: parent
            onDropped: function(drop) { root.dropped = drop.source.nodeName }
        }
    }

    Button {
        objectName: "openButton"
        x: 10; y: 300
        text: "open"
        onClicked: pop.open()
    }

    Popup {
        id: pop
        objectName: "pop"
        x: 50; y: 200; width: 200; height: 100
        modal: true
        CheckBox { objectName: "verboseCheck"; text: "Verbose" }
    }
}
