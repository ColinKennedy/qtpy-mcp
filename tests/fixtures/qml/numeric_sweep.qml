import QtQuick 2.15
import QtQuick.Controls 2.15

ApplicationWindow {
    id: win
    width: 480
    height: 520
    visible: true
    title: "NumericSweep"

    Column {
        spacing: 6
        anchors.fill: parent
        anchors.margins: 8

        Button { objectName: "sweepButton"; text: "Go" }
        Slider { objectName: "sweepSlider"; from: 0; to: 100; value: 10; width: 200 }
        SpinBox { objectName: "sweepSpin"; from: 0; to: 100; value: 5 }
        TextField { objectName: "sweepField"; width: 200 }
        Rectangle {
            objectName: "sweepArea"
            width: 120; height: 40; color: "tan"
            MouseArea { anchors.fill: parent; acceptedButtons: Qt.LeftButton | Qt.RightButton }
        }
        Flickable {
            objectName: "sweepFlick"
            width: 200; height: 100
            contentWidth: 800; contentHeight: 800
            clip: true
            Rectangle { width: 800; height: 800; color: "lightblue" }
        }
        ListView {
            objectName: "sweepList"
            width: 200; height: 100
            model: 50
            delegate: Text { text: "row " + index }
        }
    }
}
