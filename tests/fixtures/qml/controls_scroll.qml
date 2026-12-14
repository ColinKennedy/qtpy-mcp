import QtQuick
import QtQuick.Controls

ApplicationWindow {
    width: 420
    height: 640
    visible: true
    title: "ControlsScroll"

    Column {
        spacing: 6

        PathView {
            id: path
            objectName: "path"
            width: 300; height: 60
            model: 8
            clip: true
            pathItemCount: 3
            preferredHighlightBegin: 0.5
            preferredHighlightEnd: 0.5
            highlightRangeMode: PathView.StrictlyEnforceRange
            path: Path {
                startX: 0; startY: 30
                PathLine { x: 300; y: 30 }
            }
            delegate: Label { text: "P" + index; width: 60; height: 30 }
        }

        SwipeView {
            objectName: "swipe"
            width: 300; height: 40
            Label { text: "alpha" }
            Label { text: "beta" }
            Label { text: "gamma" }
        }

        Tumbler {
            objectName: "tumbler"
            width: 100; height: 100
            model: 10
            wrap: false
        }

        Tumbler {
            objectName: "wrapTumbler"
            width: 100; height: 100
            model: 5
            wrap: true
        }

        ListView {
            objectName: "listWithBar"
            width: 200; height: 60; clip: true
            model: 100
            delegate: ItemDelegate { width: ListView.view.width; height: 20; text: "Row " + index }
            ScrollBar.vertical: ScrollBar { objectName: "attachedBar" }
        }

        ScrollBar {
            id: bar
            objectName: "bar"
            orientation: Qt.Vertical
            height: 100
            size: 0.2
            position: 0
            active: true
        }
    }
}
